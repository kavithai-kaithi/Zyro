"""Repository layer for users, conversations, messages, citations, feedback, and policy metadata."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, selectinload

from backend.models import (
    CitationRecord,
    Conversation,
    Feedback,
    IndexBuild,
    Message,
    PolicyDocument,
    User,
)
from backend.schemas import Citation, IndexManifest


class UserRepository:
    """Data access helpers for application users."""

    @staticmethod
    def get_by_id(session: Session, user_id: str) -> User | None:
        return session.get(User, user_id)

    @staticmethod
    def get_by_email(session: Session, email: str) -> User | None:
        stmt = select(User).where(User.email == email.strip().lower())
        return session.scalar(stmt)

    @staticmethod
    def get_or_create_user(
        session: Session,
        email: str,
        display_name: str,
        role: str = "employee",
        password_hash: str | None = None,
    ) -> User:
        normalized_email = email.strip().lower()
        existing = UserRepository.get_by_email(session, normalized_email)
        if existing is not None:
            return existing
        user = User(
            email=normalized_email,
            display_name=display_name,
            role=role,
            password_hash=password_hash,
            is_active=True,
        )
        session.add(user)
        session.flush()
        return user


class ConversationRepository:
    """Data access helpers for user-isolated conversations, messages, citations, and feedback."""

    @staticmethod
    def create_conversation(session: Session, user_id: str, title: str = "New chat") -> Conversation:
        convo = Conversation(user_id=user_id, title=title[:200])
        session.add(convo)
        session.flush()
        return convo

    @staticmethod
    def get_user_conversation(
        session: Session,
        conversation_id: str,
        user_id: str,
    ) -> Conversation | None:
        stmt = (
            select(Conversation)
            .where(Conversation.id == conversation_id, Conversation.user_id == user_id)
            .options(selectinload(Conversation.messages).selectinload(Message.citations))
        )
        return session.scalar(stmt)

    @staticmethod
    def list_user_conversations(
        session: Session,
        user_id: str,
        limit: int = 20,
    ) -> list[Conversation]:
        stmt = (
            select(Conversation)
            .where(Conversation.user_id == user_id)
            .order_by(desc(Conversation.updated_at))
            .limit(limit)
        )
        return list(session.scalars(stmt).all())

    @staticmethod
    def delete_user_conversation(
        session: Session,
        conversation_id: str,
        user_id: str,
    ) -> bool:
        convo = session.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
            )
        )
        if convo is None:
            return False
        session.delete(convo)
        session.flush()
        return True

    @staticmethod
    def delete_all_user_conversations(session: Session, user_id: str) -> int:
        convos = list(
            session.scalars(select(Conversation).where(Conversation.user_id == user_id)).all()
        )
        for convo in convos:
            session.delete(convo)
        session.flush()
        return len(convos)

    @staticmethod
    def add_message(
        session: Session,
        conversation: Conversation,
        role: str,
        content: str,
        is_refusal: bool = False,
        latency_ms: int | None = None,
        citations: Iterable[Citation] = (),
    ) -> Message:
        now = datetime.now(timezone.utc)
        msg = Message(
            conversation_id=conversation.id,
            role=role,
            content=content,
            is_refusal=is_refusal,
            latency_ms=latency_ms,
            created_at=now,
        )
        session.add(msg)
        session.flush()

        for cit in citations:
            session.add(
                CitationRecord(
                    message_id=msg.id,
                    source_file=cit.source_file,
                    page_number=cit.page_number,
                    snippet=cit.snippet,
                    document_code=cit.document_code,
                    document_version=cit.document_version,
                )
            )

        conversation.updated_at = now
        if role == "user" and conversation.title == "New chat":
            cleaned_title = " ".join(content.strip().split())
            if cleaned_title:
                conversation.title = cleaned_title[:75] + ("..." if len(cleaned_title) > 75 else "")

        session.flush()
        return msg

    @staticmethod
    def upsert_feedback(
        session: Session,
        message_id: str,
        user_id: str,
        rating: int,
        comment: str | None = None,
    ) -> Feedback | None:
        """Save feedback only if the message belongs to a conversation owned by user_id."""
        stmt = (
            select(Message)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(Message.id == message_id, Conversation.user_id == user_id)
        )
        owned_msg = session.scalar(stmt)
        if owned_msg is None:
            return None

        existing = session.scalar(
            select(Feedback).where(Feedback.message_id == message_id, Feedback.user_id == user_id)
        )
        if existing is not None:
            existing.rating = int(rating)
            existing.comment = comment
            session.flush()
            return existing

        fb = Feedback(
            message_id=message_id,
            user_id=user_id,
            rating=int(rating),
            comment=comment,
        )
        session.add(fb)
        session.flush()
        return fb

    @staticmethod
    def get_feedback_for_message(
        session: Session,
        message_id: str,
        user_id: str,
    ) -> Feedback | None:
        return session.scalar(
            select(Feedback).where(Feedback.message_id == message_id, Feedback.user_id == user_id)
        )


class PolicyRepository:
    """Data access helpers for policy document inventory and index build history."""

    @staticmethod
    def sync_manifest(session: Session, manifest: IndexManifest) -> IndexBuild:
        now = datetime.now(timezone.utc)

        active_filenames = {doc.source_file for doc in manifest.documents}
        existing_docs = {
            row.source_file: row
            for row in session.scalars(select(PolicyDocument)).all()
        }

        for filename, row in existing_docs.items():
            if filename not in active_filenames and row.status == "active":
                row.status = "inactive"

        for doc_status in manifest.documents:
            row = existing_docs.get(doc_status.source_file)
            if row is None:
                row = PolicyDocument(
                    source_file=doc_status.source_file,
                    document_code=doc_status.document_code,
                    document_version=doc_status.document_version,
                    effective_date=doc_status.effective_date,
                    file_hash=doc_status.file_hash,
                    page_count=doc_status.page_count,
                    chunk_count=doc_status.chunk_count,
                    status=doc_status.status,
                    uploaded_at=now,
                    indexed_at=now if doc_status.status == "active" else None,
                )
                session.add(row)
            else:
                row.document_code = doc_status.document_code
                row.document_version = doc_status.document_version
                row.effective_date = doc_status.effective_date
                row.file_hash = doc_status.file_hash
                row.page_count = doc_status.page_count
                row.chunk_count = doc_status.chunk_count
                row.status = doc_status.status
                row.indexed_at = now if doc_status.status == "active" else None

        build = IndexBuild(
            index_version=manifest.index_version,
            status="completed",
            document_count=manifest.document_count,
            page_count=manifest.page_count,
            chunk_count=manifest.chunk_count,
            started_at=now,
            completed_at=now,
            error_message=None,
        )
        session.add(build)
        session.flush()
        return build

    @staticmethod
    def record_failed_build(
        session: Session,
        index_version: str,
        error_message: str,
    ) -> IndexBuild:
        now = datetime.now(timezone.utc)
        build = IndexBuild(
            index_version=index_version,
            status="failed",
            document_count=0,
            page_count=0,
            chunk_count=0,
            started_at=now,
            completed_at=now,
            error_message=error_message[:1000],
        )
        session.add(build)
        session.flush()
        return build

    @staticmethod
    def list_policy_documents(session: Session) -> list[PolicyDocument]:
        stmt = select(PolicyDocument).order_by(PolicyDocument.source_file)
        return list(session.scalars(stmt).all())

    @staticmethod
    def list_recent_builds(session: Session, limit: int = 10) -> list[IndexBuild]:
        stmt = select(IndexBuild).order_by(desc(IndexBuild.started_at)).limit(limit)
        return list(session.scalars(stmt).all())

    @staticmethod
    def list_recent_feedback(session: Session, limit: int = 25) -> list[Feedback]:
        stmt = select(Feedback).order_by(desc(Feedback.created_at)).limit(limit)
        return list(session.scalars(stmt).all())

    @staticmethod
    def get_operational_metrics(session: Session) -> dict[str, int | float | None]:
        total_conversations = session.scalar(select(func.count(Conversation.id))) or 0
        total_questions = session.scalar(
            select(func.count(Message.id)).where(Message.role == "assistant")
        ) or 0
        refusal_count = session.scalar(
            select(func.count(Message.id)).where(
                Message.role == "assistant", Message.is_refusal.is_(True)
            )
        ) or 0
        avg_latency = session.scalar(
            select(func.avg(Message.latency_ms)).where(
                Message.role == "assistant", Message.latency_ms.is_not(None)
            )
        )
        helpful_count = session.scalar(
            select(func.count(Feedback.id)).where(Feedback.rating == 1)
        ) or 0
        not_helpful_count = session.scalar(
            select(func.count(Feedback.id)).where(Feedback.rating == 0)
        ) or 0

        return {
            "total_conversations": int(total_conversations),
            "total_questions": int(total_questions),
            "refusal_count": int(refusal_count),
            "avg_latency_ms": round(float(avg_latency)) if avg_latency is not None else None,
            "helpful_count": int(helpful_count),
            "not_helpful_count": int(not_helpful_count),
        }

    @staticmethod
    def list_recent_assistant_activity(
        session: Session, limit: int = 15
    ) -> list[dict[str, object]]:
        stmt = (
            select(Message)
            .where(Message.role == "assistant")
            .order_by(desc(Message.created_at))
            .limit(limit)
        )
        rows = list(session.scalars(stmt).all())
        return [
            {
                "Status": "Refused" if m.is_refusal else "Answered",
                "Answer Preview": (m.content[:90] + "...") if len(m.content) > 90 else m.content,
                "Latency (ms)": m.latency_ms if m.latency_ms is not None else "-",
                "Time": m.created_at.strftime("%Y-%m-%d %H:%M UTC"),
            }
            for m in rows
        ]
