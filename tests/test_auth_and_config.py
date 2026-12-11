"""Tests for configuration validation, authentication, and upload/index safety."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.auth import AuthorizationError
from backend.config import Settings
from backend.ingestion import IngestionError, load_active_index
from backend.rag_engine import RAGEngine
from backend.services import HRHelpDeskService
from tests.conftest import DeterministicHashEmbeddings, FakeGroundedLLM


def test_settings_validation_rejects_invalid_chunk_overlap(test_settings: Settings) -> None:
    bad = Settings(**{**test_settings.__dict__, "chunk_overlap": 800})
    with pytest.raises(ValueError, match="CHUNK_OVERLAP"):
        bad.validate()


def test_user_sign_in_and_role_enforcement(test_settings: Settings) -> None:
    rag = RAGEngine(
        settings=test_settings,
        embeddings=DeterministicHashEmbeddings(),
        llm=FakeGroundedLLM(),
    )
    service = HRHelpDeskService(settings=test_settings, rag_engine=rag)

    emp = service.create_user_account("emp@zyro.local", "Emp One", "Password123!", role="employee")
    admin = service.create_user_account("admin@zyro.local", "HR Admin", "AdminPass123!", role="hr_admin")

    assert service.sign_in("emp@zyro.local", "Password123!") is not None
    assert service.sign_in("emp@zyro.local", "WrongPass") is None
    assert emp.role == "employee"
    assert admin.role == "hr_admin"

    with pytest.raises(AuthorizationError):
        service.save_uploaded_policy_pdf(emp, "test.pdf", b"%PDF-1.4 valid")


def test_upload_validation_and_atomic_index_preservation(
    test_settings: Settings,
    populated_policies_dir: Path,
) -> None:
    embedder = DeterministicHashEmbeddings()
    rag = RAGEngine(settings=test_settings, embeddings=embedder, llm=FakeGroundedLLM())
    service = HRHelpDeskService(settings=test_settings, rag_engine=rag)
    admin = service.get_demo_admin_user()

    # Reject non-PDF and fake PDF header
    with pytest.raises(ValueError, match="only .pdf"):
        service.save_uploaded_policy_pdf(admin, "policy.txt", b"hello")
    with pytest.raises(ValueError, match="not a valid PDF"):
        service.save_uploaded_policy_pdf(admin, "fake.pdf", b"not actually a pdf")

    # Build a valid initial index
    initial_manifest = service.rebuild_index(admin)

    # Attempt rebuild with non-existent approved_files filter -> fails safely, keeps active index intact
    with pytest.raises(IngestionError):
        service.rebuild_index(admin, approved_files=["DoesNotExist.pdf"])

    _, current_manifest = load_active_index(test_settings, embeddings=embedder)
    assert current_manifest.index_version == initial_manifest.index_version
