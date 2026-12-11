"""Tests for SQLAlchemy persistence, citation links, feedback, and user isolation."""

from __future__ import annotations

from backend.auth import hash_password, verify_password
from backend.config import Settings
from backend.db import (
    create_db_engine,
    create_session_factory,
    init_db,
    normalize_database_url,
    session_scope,
)


def test_normalize_database_url_for_render_postgres() -> None:
    assert (
        normalize_database_url("postgres://user:pass@host:5432/db")
        == "postgresql+psycopg://user:pass@host:5432/db"
    )
    assert (
        normalize_database_url("postgresql://user:pass@host:5432/db")
        == "postgresql+psycopg://user:pass@host:5432/db"
    )
    assert normalize_database_url("sqlite:///./data/hr.db") == "sqlite:///./data/hr.db"
from backend.repositories import ConversationRepository, UserRepository
from backend.schemas import Citation


def test_password_hashing_and_verification() -> None:
    pw_hash = hash_password("SecurePass123!")
    assert pw_hash.startswith("pbkdf2_sha256$")
    assert verify_password("SecurePass123!", pw_hash)
    assert not verify_password("WrongPass", pw_hash)


def test_conversation_citations_feedback_and_user_isolation(test_settings: Settings) -> None:
    engine = create_db_engine(test_settings.database_url)
    init_db(engine)
    session_factory = create_session_factory(engine)

    with session_scope(session_factory) as session:
        alice = UserRepository.get_or_create_user(session, "alice@zyro.local", "Alice")
        bob = UserRepository.get_or_create_user(session, "bob@zyro.local", "Bob")

        convo = ConversationRepository.create_conversation(session, user_id=alice.id)
        ConversationRepository.add_message(
            session,
            conversation=convo,
            role="user",
            content="How many annual leave days are given?",
        )
        assistant_msg = ConversationRepository.add_message(
            session,
            conversation=convo,
            role="assistant",
            content="18 days of annual earned leave.",
            is_refusal=False,
            latency_ms=42,
            citations=[
                Citation(
                    source_file="Leave_Policy.pdf",
                    page_number=1,
                    snippet="Full-time employees accrue 18 days...",
                    document_code="ZDL-HR-001",
                )
            ],
        )

        # User isolation: Bob cannot read or delete Alice's conversation or submit feedback on it
        assert ConversationRepository.get_user_conversation(session, convo.id, bob.id) is None
        assert ConversationRepository.list_user_conversations(session, bob.id) == []
        assert not ConversationRepository.delete_user_conversation(session, convo.id, bob.id)
        assert (
            ConversationRepository.upsert_feedback(session, assistant_msg.id, bob.id, rating=0)
            is None
        )

        # Alice can read her conversation with linked citations and submit feedback
        alice_convo = ConversationRepository.get_user_conversation(session, convo.id, alice.id)
        assert alice_convo is not None
        assert len(alice_convo.messages) == 2
        assert len(alice_convo.messages[1].citations) == 1
        assert alice_convo.messages[1].citations[0].source_file == "Leave_Policy.pdf"

        fb = ConversationRepository.upsert_feedback(
            session, assistant_msg.id, alice.id, rating=1, comment="Very clear"
        )
        assert fb is not None
        assert fb.rating == 1
