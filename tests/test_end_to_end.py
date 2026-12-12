"""End-to-end integration tests across service, RAG engine, FAISS index, and SQLite DB."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.auth import AuthorizationError
from backend.config import FIXED_REFUSAL_MESSAGE, Settings
from backend.rag_engine import RAGEngine
from backend.services import HRHelpDeskService
from tests.conftest import DeterministicHashEmbeddings, FakeGroundedLLM, write_synthetic_pdf


def test_end_to_end_admin_rebuild_chat_and_feedback(
    test_settings: Settings,
    populated_policies_dir: Path,
) -> None:
    embedder = DeterministicHashEmbeddings()
    llm = FakeGroundedLLM()
    rag = RAGEngine(settings=test_settings, embeddings=embedder, llm=llm)
    service = HRHelpDeskService(settings=test_settings, rag_engine=rag)

    employee = service.get_default_demo_user()
    admin = service.get_demo_admin_user()

    # Non-admin employee cannot rebuild index or list admin policies
    with pytest.raises(AuthorizationError):
        service.rebuild_index(employee)
    with pytest.raises(AuthorizationError):
        service.list_admin_policies(employee)

    # Admin rebuilds index and syncs metadata into DB
    manifest = service.rebuild_index(admin)
    assert manifest.document_count == 2
    assert len(service.list_admin_policies(admin)) == 2
    assert len(service.list_admin_builds(admin)) == 1

    # Employee asks an in-scope question -> persisted with citations
    res1 = service.ask_question(
        user=employee,
        question="What is the work-from-home policy?",
    )
    assert res1.ok
    assert not res1.is_refusal
    assert "2 days" in res1.answer
    assert res1.conversation_id is not None
    assert res1.message_id is not None
    assert any(c.source_file == "WFH_Policy.pdf" for c in res1.citations)

    # Employee submits helpful feedback
    assert service.submit_feedback(employee, res1.message_id, rating=1)

    # Employee asks out-of-scope question in same conversation -> persisted as fixed refusal
    res2 = service.ask_question(
        user=employee,
        question="Write a Python script to sort a list.",
        conversation_id=res1.conversation_id,
    )
    assert res2.ok
    assert res2.is_refusal
    assert res2.answer == FIXED_REFUSAL_MESSAGE
    assert res2.citations == []

    # Verify full conversation history in DB
    convo = service.get_conversation(employee, res1.conversation_id)
    assert convo is not None
    assert len(convo.messages) == 4
    assert convo.messages[1].is_refusal is False
    assert convo.messages[3].is_refusal is True

    # Verify admin operational metrics & RBAC
    with pytest.raises(AuthorizationError):
        service.get_admin_metrics(employee)

    metrics = service.get_admin_metrics(admin)
    assert metrics["total_conversations"] == 1
    assert metrics["total_questions"] == 2
    assert metrics["refusal_count"] == 1
    assert metrics["helpful_count"] == 1
    assert metrics["not_helpful_count"] == 0
    assert len(service.list_admin_feedback(admin)) == 1


def test_newly_added_pdf_is_auto_indexed_and_answered(
    test_settings: Settings,
    populated_policies_dir: Path,
) -> None:
    embedder = DeterministicHashEmbeddings()
    llm = FakeGroundedLLM()
    rag = RAGEngine(settings=test_settings, embeddings=embedder, llm=llm)
    service = HRHelpDeskService(settings=test_settings, rag_engine=rag)

    employee = service.get_default_demo_user()
    admin = service.get_demo_admin_user()
    initial_manifest = service.rebuild_index(admin)
    assert initial_manifest.document_count == 2

    # Drop a brand-new 3rd PDF into policies_dir without manually calling rebuild_index
    write_synthetic_pdf(
        populated_policies_dir / "11_Remote_Equipment_Policy.pdf",
        [
            (
                "ZDL-HR-011 Version 1.0 Effective Date: 2026-01-01\n"
                "Remote Equipment Stipend Policy.\n"
                "Remote employees receive a one-time home-office equipment stipend of $500 "
                "for an ergonomic chair, monitor, or desk."
            ),
        ],
    )

    res = service.ask_question(
        user=employee,
        question="What is the remote equipment stipend?",
    )
    assert res.ok
    assert not res.is_refusal
    assert "$500" in res.answer
    assert any(c.source_file == "11_Remote_Equipment_Policy.pdf" for c in res.citations)
    assert service.get_knowledge_base_summary()["document_count"] == 3

    # Admin activity log and clear all history + delete PDF work cleanly
    assert len(service.list_admin_recent_activity(admin)) >= 1
    deleted_count = service.clear_all_conversations(employee)
    assert deleted_count == 1
    assert service.list_conversations(employee) == []

    updated_manifest = service.delete_policy_pdf(admin, "11_Remote_Equipment_Policy.pdf")
    assert updated_manifest.document_count == 2
