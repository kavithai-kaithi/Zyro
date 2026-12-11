"""Tests for PDF discovery, validation, chunking, and versioned FAISS index persistence."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.ingestion import (
    FastEmbedAdapter,
    IngestionError,
    build_vector_index,
    discover_pdfs,
    load_active_index,
    load_and_validate_pdf,
    seed_prebuilt_index_if_needed,
    split_documents,
)
from tests.conftest import DeterministicHashEmbeddings, write_synthetic_pdf


def test_discover_pdfs_filters_and_sorts(populated_policies_dir: Path) -> None:
    (populated_policies_dir / "notes.txt").write_text("ignore me", encoding="utf-8")
    pdfs = discover_pdfs(populated_policies_dir)
    assert [p.name for p in pdfs] == ["Leave_Policy.pdf", "WFH_Policy.pdf"]


def test_load_and_validate_pdf_preserves_one_based_pages_and_metadata(
    populated_policies_dir: Path,
) -> None:
    pages, status = load_and_validate_pdf(populated_policies_dir / "Leave_Policy.pdf")
    assert status.status == "active"
    assert status.page_count == 2
    assert status.document_code == "ZDL-HR-001"
    assert status.document_version == "V.1.2"
    assert status.effective_date == "2025-01-01"
    assert [p.metadata["page_number"] for p in pages] == [1, 2]
    assert all(p.metadata["source_file"] == "Leave_Policy.pdf" for p in pages)


def test_load_and_validate_pdf_rejects_empty_and_corrupt_files(tmp_path: Path) -> None:
    empty_pdf = tmp_path / "empty.pdf"
    empty_pdf.write_bytes(b"")
    pages, status = load_and_validate_pdf(empty_pdf)
    assert pages == []
    assert status.status == "failed"
    assert "empty" in (status.error_message or "").lower()

    corrupt_pdf = tmp_path / "corrupt.pdf"
    corrupt_pdf.write_bytes(b"not a valid pdf")
    pages2, status2 = load_and_validate_pdf(corrupt_pdf)
    assert pages2 == []
    assert status2.status == "failed"


def test_split_documents_preserves_metadata(populated_policies_dir: Path) -> None:
    pages, _ = load_and_validate_pdf(populated_policies_dir / "Leave_Policy.pdf")
    chunks = split_documents(pages, chunk_size=800, chunk_overlap=150)
    assert len(chunks) >= 2
    assert all("source_file" in c.metadata and "page_number" in c.metadata for c in chunks)


def test_build_and_reload_vector_index_persists_manifest(
    test_settings,
    populated_policies_dir: Path,
) -> None:
    embedder = DeterministicHashEmbeddings()
    manifest = build_vector_index(test_settings, embeddings=embedder)

    assert manifest.document_count == 2
    assert manifest.page_count == 3
    assert manifest.chunk_count >= 3

    reloaded_store, reloaded_manifest = load_active_index(test_settings, embeddings=embedder)
    assert reloaded_manifest.index_version == manifest.index_version
    assert reloaded_store.index.ntotal == manifest.chunk_count


def test_build_vector_index_raises_when_no_pdfs(test_settings) -> None:
    with pytest.raises(IngestionError):
        build_vector_index(test_settings, embeddings=DeterministicHashEmbeddings())


def test_fastembed_adapter_normalizes_vectors() -> None:
    normed = FastEmbedAdapter._normalize([3.0, 4.0])
    assert pytest.approx(normed[0], rel=1e-5) == 0.6
    assert pytest.approx(normed[1], rel=1e-5) == 0.8


def test_seed_prebuilt_index_skips_when_empty_and_seeds_when_matching(
    test_settings,
    tmp_path: Path,
) -> None:
    # Empty policies_dir -> should not seed
    assert not seed_prebuilt_index_if_needed(test_settings)

    # Point policies_dir to repo root (11 matching PDFs) -> seeds from data/prebuilt_index
    root_settings = type(test_settings)(**{**test_settings.__dict__, "policies_dir": Path(__file__).resolve().parent.parent})
    assert seed_prebuilt_index_if_needed(root_settings)
    _, manifest = load_active_index(root_settings, embeddings=DeterministicHashEmbeddings())
    assert manifest.document_count == 11
