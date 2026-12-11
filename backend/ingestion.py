"""PDF validation, loading, chunking, and versioned FAISS index management."""

from __future__ import annotations

import gc
import hashlib
import importlib.util
import json
import os
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import faiss  # noqa: F401 - Load FAISS DLLs early on Windows before other native extensions
import numpy as np
from langchain_community.document_loaders import PyPDFLoader
from langchain_community.vectorstores import FAISS
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

from backend.config import Settings
from backend.schemas import IndexManifest, IngestionFileStatus

_DOC_CODE_RE = re.compile(r"\b((?:ZDL|ADL)[-_ ][A-Z]{2,8}[-_ ]\d{2,4})\b", re.IGNORECASE)
_DOC_VERSION_RE = re.compile(
    r"\b(?:Version|Ver\.?|V)\s*[:.]?\s*(\d+(?:\.\d+)?)\b", re.IGNORECASE
)
_EFFECTIVE_DATE_RE = re.compile(
    r"Effective\s+Date\s*[:\-]\s*([A-Za-z0-9,/\- ]{4,30})", re.IGNORECASE
)


class IngestionError(Exception):
    """Raised when policy PDF ingestion fails."""


class IndexNotFoundError(Exception):
    """Raised when no active validated FAISS index is available."""


def discover_pdfs(policies_dir: Path, approved_files: list[str] | None = None) -> list[Path]:
    """Return sorted list of approved PDF paths inside policies_dir."""
    if not policies_dir.exists() or not policies_dir.is_dir():
        return []

    pdfs = sorted(
        (p for p in policies_dir.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"),
        key=lambda p: p.name.lower(),
    )
    if approved_files is not None:
        allowed = {name.lower() for name in approved_files}
        pdfs = [p for p in pdfs if p.name.lower() in allowed]
    return pdfs


def compute_file_hash(file_path: Path) -> str:
    """Compute SHA-256 hex digest for a file."""
    hasher = hashlib.sha256()
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def extract_document_metadata(pages: list[Document]) -> dict[str, str | None]:
    """Extract document code, version, and effective date only if explicitly present."""
    sample_text = "\n".join((p.page_content or "") for p in pages[:2])

    code_match = _DOC_CODE_RE.search(sample_text)
    version_match = _DOC_VERSION_RE.search(sample_text)
    date_match = _EFFECTIVE_DATE_RE.search(sample_text)

    doc_code = code_match.group(1).upper().replace(" ", "-").replace("_", "-") if code_match else None
    doc_version = f"V.{version_match.group(1)}" if version_match else None
    effective_date = date_match.group(1).strip() if date_match else None

    return {
        "document_code": doc_code,
        "document_version": doc_version,
        "effective_date": effective_date,
    }


def load_and_validate_pdf(
    pdf_path: Path,
    max_size_mb: int = 50,
) -> tuple[list[Document], IngestionFileStatus]:
    """Validate and load a single policy PDF into page-level Documents."""
    if not pdf_path.exists() or not pdf_path.is_file():
        return [], IngestionFileStatus(
            source_file=pdf_path.name,
            file_hash="",
            page_count=0,
            chunk_count=0,
            status="failed",
            error_message="Policy PDF file was not found.",
        )

    if pdf_path.suffix.lower() != ".pdf":
        return [], IngestionFileStatus(
            source_file=pdf_path.name,
            file_hash="",
            page_count=0,
            chunk_count=0,
            status="failed",
            error_message="Invalid file type; only .pdf files are supported.",
        )

    size_bytes = pdf_path.stat().st_size
    if size_bytes == 0:
        return [], IngestionFileStatus(
            source_file=pdf_path.name,
            file_hash="",
            page_count=0,
            chunk_count=0,
            status="failed",
            error_message="PDF file is empty (0 bytes).",
        )

    if size_bytes > max_size_mb * 1024 * 1024:
        return [], IngestionFileStatus(
            source_file=pdf_path.name,
            file_hash="",
            page_count=0,
            chunk_count=0,
            status="failed",
            error_message=f"PDF exceeds maximum allowed size ({max_size_mb} MB).",
        )

    file_hash = compute_file_hash(pdf_path)

    try:
        loader = PyPDFLoader(str(pdf_path))
        raw_pages = loader.load()
    except Exception as exc:  # noqa: BLE001
        return [], IngestionFileStatus(
            source_file=pdf_path.name,
            file_hash=file_hash,
            page_count=0,
            chunk_count=0,
            status="failed",
            error_message=f"Failed to parse PDF: {type(exc).__name__}",
        )

    if not raw_pages:
        return [], IngestionFileStatus(
            source_file=pdf_path.name,
            file_hash=file_hash,
            page_count=0,
            chunk_count=0,
            status="failed",
            error_message="PDF contains no readable pages.",
        )

    extracted_meta = extract_document_metadata(raw_pages)
    empty_pages: list[int] = []
    suspected_scanned_pages: list[int] = []
    valid_pages: list[Document] = []

    for idx, page_doc in enumerate(raw_pages):
        zero_based = int(page_doc.metadata.get("page", idx))
        page_number = zero_based + 1
        text = (page_doc.page_content or "").strip()

        if not text:
            empty_pages.append(page_number)
            suspected_scanned_pages.append(page_number)
            continue

        if len(text) < 25:
            suspected_scanned_pages.append(page_number)

        enriched_meta: dict[str, Any] = {
            "source_file": pdf_path.name,
            "page": zero_based,
            "page_number": page_number,
            "file_hash": file_hash,
        }
        if extracted_meta["document_code"]:
            enriched_meta["document_code"] = extracted_meta["document_code"]
        if extracted_meta["document_version"]:
            enriched_meta["document_version"] = extracted_meta["document_version"]
        if extracted_meta["effective_date"]:
            enriched_meta["effective_date"] = extracted_meta["effective_date"]

        valid_pages.append(Document(page_content=page_doc.page_content, metadata=enriched_meta))

    if not valid_pages:
        return [], IngestionFileStatus(
            source_file=pdf_path.name,
            file_hash=file_hash,
            page_count=len(raw_pages),
            chunk_count=0,
            status="failed",
            empty_pages=empty_pages,
            suspected_scanned_pages=suspected_scanned_pages,
            document_code=extracted_meta["document_code"],
            document_version=extracted_meta["document_version"],
            effective_date=extracted_meta["effective_date"],
            error_message="No extractable text found (PDF may be image-only/scanned).",
        )

    status = IngestionFileStatus(
        source_file=pdf_path.name,
        file_hash=file_hash,
        page_count=len(raw_pages),
        chunk_count=0,
        status="active",
        empty_pages=empty_pages,
        suspected_scanned_pages=suspected_scanned_pages,
        document_code=extracted_meta["document_code"],
        document_version=extracted_meta["document_version"],
        effective_date=extracted_meta["effective_date"],
    )
    return valid_pages, status


def split_documents(
    pages: list[Document],
    chunk_size: int,
    chunk_overlap: int,
) -> list[Document]:
    """Split page-level Documents into chunks while preserving page metadata."""
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    raw_chunks = splitter.split_documents(pages)
    chunks: list[Document] = []
    for idx, chunk in enumerate(raw_chunks):
        if not (chunk.page_content or "").strip():
            continue
        meta = dict(chunk.metadata or {})
        meta["chunk_index"] = idx
        chunks.append(Document(page_content=chunk.page_content, metadata=meta))
    return chunks


class FastEmbedAdapter(Embeddings):
    """Lightweight ONNX-backed LangChain Embeddings adapter using fastembed."""

    def __init__(
        self,
        model_name: str,
        cache_dir: Path | None = None,
        threads: int = 1,
    ) -> None:
        from fastembed import TextEmbedding

        resolved_cache = cache_dir or (
            Path(__file__).resolve().parent.parent / "data" / "model_cache"
        )
        resolved_cache.mkdir(parents=True, exist_ok=True)
        self.model_name = model_name
        try:
            self._model = TextEmbedding(
                model_name=model_name,
                cache_dir=str(resolved_cache),
                threads=threads,
                local_files_only=True,
            )
        except Exception:  # noqa: BLE001
            self._model = TextEmbedding(
                model_name=model_name,
                cache_dir=str(resolved_cache),
                threads=threads,
            )

    @staticmethod
    def _normalize(vec: Any) -> list[float]:
        arr = np.asarray(vec, dtype=np.float32)
        norm = float(np.linalg.norm(arr))
        if norm > 0.0:
            arr = arr / norm
        return arr.tolist()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return [self._normalize(v) for v in self._model.embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        vectors = list(self._model.embed([text]))
        if not vectors:
            return []
        return self._normalize(vectors[0])


def create_embeddings(model_name: str) -> Embeddings:
    """Instantiate lightweight ONNX embeddings when configured or when PyTorch is absent."""
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

    backend_choice = os.getenv("EMBEDDING_BACKEND", "auto").strip().lower()
    has_hf = (
        importlib.util.find_spec("langchain_huggingface") is not None
        and importlib.util.find_spec("sentence_transformers") is not None
    )
    has_fastembed = importlib.util.find_spec("fastembed") is not None

    if backend_choice == "fastembed" or (
        backend_choice == "auto" and has_fastembed and not has_hf
    ):
        return FastEmbedAdapter(model_name=model_name)

    from langchain_huggingface import HuggingFaceEmbeddings

    try:
        return HuggingFaceEmbeddings(
            model_name=model_name,
            model_kwargs={"local_files_only": True},
            encode_kwargs={"normalize_embeddings": True},
        )
    except Exception:  # noqa: BLE001
        return HuggingFaceEmbeddings(
            model_name=model_name,
            encode_kwargs={"normalize_embeddings": True},
        )


def _atomic_write_json(target_path: Path, payload: dict[str, Any]) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp_path, target_path)


def build_vector_index(
    settings: Settings,
    embeddings: Embeddings | None = None,
    approved_files: list[str] | None = None,
) -> IndexManifest:
    """Ingest approved PDFs, validate counts, build FAISS index, and activate atomically."""
    pdf_paths = discover_pdfs(settings.policies_dir, approved_files=approved_files)
    if not pdf_paths:
        raise IngestionError(
            f"No approved policy PDFs found in '{settings.policies_dir}'."
        )

    embedder = embeddings or create_embeddings(settings.embedding_model)
    all_chunks: list[Document] = []
    file_statuses: list[IngestionFileStatus] = []
    total_pages = 0

    for pdf_path in pdf_paths:
        pages, file_status = load_and_validate_pdf(pdf_path)
        if file_status.status == "active" and pages:
            doc_chunks = split_documents(
                pages,
                chunk_size=settings.chunk_size,
                chunk_overlap=settings.chunk_overlap,
            )
            file_status.chunk_count = len(doc_chunks)
            if not doc_chunks:
                file_status.status = "failed"
                file_status.error_message = "PDF produced 0 non-empty text chunks."
            else:
                all_chunks.extend(doc_chunks)
                total_pages += file_status.page_count
        file_statuses.append(file_status)

    if not all_chunks:
        raise IngestionError("No valid text chunks were produced from the policy PDFs.")

    active_doc_count = sum(1 for item in file_statuses if item.status == "active")
    timestamp = datetime.now(timezone.utc)
    index_version = f"{timestamp.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
    build_dir = settings.faiss_index_dir / "builds" / index_version
    build_dir.mkdir(parents=True, exist_ok=True)

    vector_store = FAISS.from_documents(all_chunks, embedder)
    vector_store.save_local(str(build_dir))
    del vector_store
    gc.collect()

    # Validate reload before marking this version active
    reloaded = FAISS.load_local(
        str(build_dir),
        embedder,
        allow_dangerous_deserialization=True,
    )
    reloaded_count = getattr(reloaded.index, "ntotal", 0)
    if reloaded_count != len(all_chunks):
        raise IngestionError(
            f"Index validation failed: expected {len(all_chunks)} vectors, got {reloaded_count}."
        )

    manifest = IndexManifest(
        index_version=index_version,
        created_at=timestamp.isoformat(),
        embedding_model=settings.embedding_model,
        chunk_size=settings.chunk_size,
        chunk_overlap=settings.chunk_overlap,
        document_count=active_doc_count,
        page_count=total_pages,
        chunk_count=len(all_chunks),
        documents=file_statuses,
        index_dir=str(build_dir),
    )
    _atomic_write_json(build_dir / "manifest.json", manifest.to_dict())
    _atomic_write_json(
        settings.faiss_index_dir / "active.json",
        {
            "index_version": index_version,
            "activated_at": timestamp.isoformat(),
        },
    )
    return manifest


def _manifest_from_dict(data: dict[str, Any]) -> IndexManifest:
    docs = [IngestionFileStatus(**item) for item in data.get("documents", [])]
    return IndexManifest(
        index_version=data["index_version"],
        created_at=data["created_at"],
        embedding_model=data["embedding_model"],
        chunk_size=int(data["chunk_size"]),
        chunk_overlap=int(data["chunk_overlap"]),
        document_count=int(data["document_count"]),
        page_count=int(data["page_count"]),
        chunk_count=int(data["chunk_count"]),
        documents=docs,
        index_dir=data.get("index_dir", ""),
    )


def get_active_manifest(settings: Settings) -> IndexManifest | None:
    """Read the currently active index manifest if present."""
    active_pointer = settings.faiss_index_dir / "active.json"
    if not active_pointer.exists():
        return None
    pointer_data = json.loads(active_pointer.read_text(encoding="utf-8"))
    version = pointer_data.get("index_version")
    if not version:
        return None
    manifest_path = settings.faiss_index_dir / "builds" / version / "manifest.json"
    if not manifest_path.exists():
        return None
    manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
    return _manifest_from_dict(manifest_data)


def index_needs_sync(settings: Settings) -> bool:
    """Return True when PDFs in policies_dir differ from the active index manifest."""
    pdfs = discover_pdfs(settings.policies_dir)
    if not pdfs:
        return False

    manifest = get_active_manifest(settings)
    if manifest is None:
        return True

    if (
        manifest.embedding_model != settings.embedding_model
        or manifest.chunk_size != settings.chunk_size
        or manifest.chunk_overlap != settings.chunk_overlap
    ):
        return True

    indexed_hashes = {doc.source_file: doc.file_hash for doc in manifest.documents}
    current_hashes = {pdf.name: compute_file_hash(pdf) for pdf in pdfs}
    return indexed_hashes != current_hashes


def seed_prebuilt_index_if_needed(
    settings: Settings,
    prebuilt_dir: Path | None = None,
) -> bool:
    """Seed active index from committed data/prebuilt_index when policies match and no index exists."""
    if get_active_manifest(settings) is not None:
        return False

    pdfs = discover_pdfs(settings.policies_dir)
    if not pdfs:
        return False

    source_dir = prebuilt_dir or (Path(__file__).resolve().parent.parent / "data" / "prebuilt_index")
    active_file = source_dir / "active.json"
    if not active_file.exists():
        return False

    pointer = json.loads(active_file.read_text(encoding="utf-8"))
    version = pointer.get("index_version")
    if not version:
        return False

    src_build = source_dir / "builds" / version
    src_manifest = src_build / "manifest.json"
    if not (src_build / "index.faiss").exists() or not src_manifest.exists():
        return False

    manifest_data = json.loads(src_manifest.read_text(encoding="utf-8"))
    prebuilt_hashes = {d["source_file"]: d["file_hash"] for d in manifest_data.get("documents", [])}
    current_hashes = {pdf.name: compute_file_hash(pdf) for pdf in pdfs}
    if prebuilt_hashes != current_hashes:
        return False

    dst_build = settings.faiss_index_dir / "builds" / version
    dst_build.mkdir(parents=True, exist_ok=True)
    for fname in ("index.faiss", "index.pkl", "manifest.json"):
        shutil.copy2(src_build / fname, dst_build / fname)
    settings.faiss_index_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(active_file, settings.faiss_index_dir / "active.json")
    return True


def load_active_index(
    settings: Settings,
    embeddings: Embeddings | None = None,
) -> tuple[FAISS, IndexManifest]:
    """Load the active validated FAISS index and its manifest."""
    manifest = get_active_manifest(settings)
    if manifest is None:
        raise IndexNotFoundError(
            "No active policy index was found. Run scripts/build_index.py or rebuild from Admin."
        )

    build_dir = settings.faiss_index_dir / "builds" / manifest.index_version
    if not (build_dir / "index.faiss").exists():
        raise IndexNotFoundError(
            f"Active index files missing for version '{manifest.index_version}'."
        )

    embedder = embeddings or create_embeddings(settings.embedding_model)
    vector_store = FAISS.load_local(
        str(build_dir),
        embedder,
        allow_dangerous_deserialization=True,
    )
    return vector_store, manifest
