"""Typed data structures shared across backend services and UI."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class Citation:
    """Source citation extracted directly from a retrieved policy chunk."""

    source_file: str
    page_number: int
    snippet: str
    document_code: str | None = None
    document_version: str | None = None
    effective_date: str | None = None
    relevance_score: float | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize citation, omitting unverified optional fields when None."""
        data: dict[str, Any] = {
            "source_file": self.source_file,
            "page_number": self.page_number,
            "snippet": self.snippet,
        }
        if self.document_code:
            data["document_code"] = self.document_code
        if self.document_version:
            data["document_version"] = self.document_version
        if self.effective_date:
            data["effective_date"] = self.effective_date
        if self.relevance_score is not None:
            data["relevance_score"] = round(self.relevance_score, 4)
        return data


@dataclass
class IngestionFileStatus:
    """Per-PDF validation and ingestion metrics."""

    source_file: str
    file_hash: str
    page_count: int
    chunk_count: int
    status: str  # "active", "failed", "skipped"
    empty_pages: list[int] = field(default_factory=list)
    suspected_scanned_pages: list[int] = field(default_factory=list)
    document_code: str | None = None
    document_version: str | None = None
    effective_date: str | None = None
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to JSON-serializable dictionary."""
        return asdict(self)


@dataclass
class IndexManifest:
    """Metadata describing a versioned FAISS index build."""

    index_version: str
    created_at: str
    embedding_model: str
    chunk_size: int
    chunk_overlap: int
    document_count: int
    page_count: int
    chunk_count: int
    documents: list[IngestionFileStatus] = field(default_factory=list)
    index_dir: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Convert manifest to JSON-serializable dictionary."""
        return {
            "index_version": self.index_version,
            "created_at": self.created_at,
            "embedding_model": self.embedding_model,
            "chunk_size": self.chunk_size,
            "chunk_overlap": self.chunk_overlap,
            "document_count": self.document_count,
            "page_count": self.page_count,
            "chunk_count": self.chunk_count,
            "index_dir": self.index_dir,
            "documents": [doc.to_dict() for doc in self.documents],
        }


@dataclass
class AnswerResult:
    """Structured result returned by the RAG engine and application service."""

    answer: str
    is_refusal: bool
    citations: list[Citation] = field(default_factory=list)
    latency_ms: int = 0
    retrieved_count: int = 0
    error_code: str | None = None
    error_message: str | None = None
    conversation_id: str | None = None
    message_id: str | None = None

    @property
    def ok(self) -> bool:
        """Return True when no technical error occurred."""
        return self.error_code is None
