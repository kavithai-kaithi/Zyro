"""Application service layer orchestrating RAG, database persistence, and admin actions."""

from __future__ import annotations

import gc
import logging
import re
import threading
from pathlib import Path
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from backend.auth import (
    AuthorizationError,
    authenticate_user,
    get_or_create_demo_admin,
    get_or_create_demo_employee,
    hash_password,
    require_admin,
    verify_password,
)
from backend.config import Settings
from backend.db import create_db_engine, create_session_factory, init_db, session_scope
from backend.ingestion import (
    IngestionError,
    build_vector_index,
    discover_pdfs,
    get_active_manifest,
    index_needs_sync,
    seed_prebuilt_index_if_needed,
)
from backend.models import Conversation, Feedback, IndexBuild, PolicyDocument, User
from backend.rag_engine import RAGEngine
from backend.repositories import ConversationRepository, PolicyRepository, UserRepository
from backend.schemas import AnswerResult, IndexManifest

logger = logging.getLogger(__name__)

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
MAX_UPLOAD_BYTES = 50 * 1024 * 1024


class HRHelpDeskService:
    """High-level application coordinator for UI and automated tests."""

    def __init__(
        self,
        settings: Settings,
        rag_engine: RAGEngine | None = None,
        session_factory: sessionmaker[Session] | None = None,
    ) -> None:
        self.settings = settings
        self.rag_engine = rag_engine or RAGEngine(settings=settings)
        self._sync_lock = threading.Lock()
        if session_factory is None:
            engine = create_db_engine(settings.database_url)
            init_db(engine)
            self.session_factory = create_session_factory(engine)
        else:
            self.session_factory = session_factory

        # Seed prebuilt baseline index if available and matching current PDFs
        seed_prebuilt_index_if_needed(self.settings)

        # If index was pre-built during container build (--no-db), register manifest on boot
        active_manifest = get_active_manifest(self.settings)
        if active_manifest is not None:
            with session_scope(self.session_factory) as session:
                if not PolicyRepository.list_policy_documents(session):
                    PolicyRepository.sync_manifest(session, active_manifest)

    def get_default_demo_user(self) -> User:
        """Return default local-demo user when login is disabled."""
        with session_scope(self.session_factory) as session:
            return get_or_create_demo_employee(session)

    def get_demo_admin_user(self) -> User:
        """Return local operator admin user for local_demo mode."""
        with session_scope(self.session_factory) as session:
            return get_or_create_demo_admin(session)

    def sign_in(self, email: str, password: str) -> User | None:
        """Authenticate an employee or HR admin."""
        with session_scope(self.session_factory) as session:
            return authenticate_user(session, email=email, password=password)

    def create_user_account(
        self,
        email: str,
        display_name: str,
        password: str,
        role: str = "employee",
    ) -> User:
        """Create a new user account with salted password hash."""
        pw_hash = hash_password(password)
        with session_scope(self.session_factory) as session:
            return UserRepository.get_or_create_user(
                session,
                email=email,
                display_name=display_name,
                role=role,
                password_hash=pw_hash,
            )

    def verify_admin_operator_password(self, password: str) -> bool:
        """Verify optional ADMIN_PASSWORD_HASH in local_demo mode."""
        if not self.settings.admin_password_hash:
            return self.settings.app_mode == "local_demo"
        return verify_password(password, self.settings.admin_password_hash)

    def create_conversation(self, user: User, title: str = "New chat") -> Conversation:
        """Create a new conversation owned by user."""
        with session_scope(self.session_factory) as session:
            return ConversationRepository.create_conversation(
                session, user_id=user.id, title=title
            )

    def list_conversations(self, user: User, limit: int = 20) -> list[Conversation]:
        """List recent conversations belonging strictly to user."""
        with session_scope(self.session_factory) as session:
            return ConversationRepository.list_user_conversations(
                session, user_id=user.id, limit=limit
            )

    def get_conversation(self, user: User, conversation_id: str) -> Conversation | None:
        """Fetch a conversation with messages and citations, enforcing user ownership."""
        with session_scope(self.session_factory) as session:
            return ConversationRepository.get_user_conversation(
                session, conversation_id=conversation_id, user_id=user.id
            )

    def delete_conversation(self, user: User, conversation_id: str) -> bool:
        """Delete a conversation only if owned by user."""
        with session_scope(self.session_factory) as session:
            return ConversationRepository.delete_user_conversation(
                session, conversation_id=conversation_id, user_id=user.id
            )

    def clear_all_conversations(self, user: User) -> int:
        """Delete all conversations belonging to user."""
        with session_scope(self.session_factory) as session:
            return ConversationRepository.delete_all_user_conversations(
                session, user_id=user.id
            )

    def sync_policies_if_changed(self) -> IndexManifest | None:
        """Detect newly added, updated, or removed PDFs in policies_dir and rebuild index automatically."""
        if not index_needs_sync(self.settings):
            return None

        with self._sync_lock:
            if not index_needs_sync(self.settings):
                return None

            # Free old index before allocating a new one (important on 512MB RAM hosts)
            self.rag_engine._vector_store = None
            self.rag_engine._manifest = None
            gc.collect()

            embedder = self.rag_engine._get_embeddings()
            manifest = build_vector_index(self.settings, embeddings=embedder)
            with session_scope(self.session_factory) as session:
                PolicyRepository.sync_manifest(session, manifest)

            return manifest

    def ask_question(
        self,
        user: User,
        question: str,
        conversation_id: str | None = None,
    ) -> AnswerResult:
        """Sync any new policy PDFs, run RAG pipeline, and persist Q&A turns + citations."""
        try:
            self.sync_policies_if_changed()
        except IngestionError:
            logger.warning("Automatic policy index sync failed; falling back to existing index if present.")

        result = self.rag_engine.ask(question)

        # Do not persist invalid inputs or technical errors as HR answers
        if not result.ok:
            return result

        try:
            with session_scope(self.session_factory) as session:
                convo: Conversation | None = None
                if conversation_id:
                    convo = ConversationRepository.get_user_conversation(
                        session, conversation_id=conversation_id, user_id=user.id
                    )
                    if convo is None:
                        raise AuthorizationError("Conversation not found for current user.")
                else:
                    convo = ConversationRepository.create_conversation(
                        session, user_id=user.id
                    )

                ConversationRepository.add_message(
                    session,
                    conversation=convo,
                    role="user",
                    content=question.strip(),
                    is_refusal=False,
                )
                assistant_msg = ConversationRepository.add_message(
                    session,
                    conversation=convo,
                    role="assistant",
                    content=result.answer,
                    is_refusal=result.is_refusal,
                    latency_ms=result.latency_ms,
                    citations=result.citations,
                )
                result.conversation_id = convo.id
                result.message_id = assistant_msg.id
        except AuthorizationError:
            raise
        except SQLAlchemyError:
            logger.exception("Database error while saving conversation turn")
            return AnswerResult(
                answer="",
                is_refusal=False,
                citations=[],
                latency_ms=result.latency_ms,
                error_code="DATABASE_ERROR",
                error_message="Database is temporarily unavailable; your message could not be saved.",
            )

        return result

    def submit_feedback(
        self,
        user: User,
        message_id: str,
        rating: int,
        comment: str | None = None,
    ) -> bool:
        """Record helpful (1) or not helpful (0) feedback on an owned assistant message."""
        if rating not in (0, 1):
            raise ValueError("Feedback rating must be 0 or 1.")
        clean_comment = comment.strip()[:500] if comment and comment.strip() else None
        with session_scope(self.session_factory) as session:
            saved = ConversationRepository.upsert_feedback(
                session,
                message_id=message_id,
                user_id=user.id,
                rating=rating,
                comment=clean_comment,
            )
            return saved is not None

    def get_knowledge_base_summary(self) -> dict[str, Any]:
        """Return non-sensitive policy inventory summary safe for display."""
        manifest = get_active_manifest(self.settings)
        pdf_files = discover_pdfs(self.settings.policies_dir)
        return {
            "has_active_index": manifest is not None,
            "index_version": manifest.index_version if manifest else None,
            "document_count": manifest.document_count if manifest else 0,
            "page_count": manifest.page_count if manifest else 0,
            "chunk_count": manifest.chunk_count if manifest else 0,
            "available_pdf_count": len(pdf_files),
            "available_pdf_names": [p.name for p in pdf_files],
        }

    def save_uploaded_policy_pdf(
        self,
        admin_user: User,
        filename: str,
        content_bytes: bytes,
    ) -> Path:
        """Validate and store an uploaded policy PDF (admin only)."""
        require_admin(admin_user)

        base_name = Path(filename).name
        if not base_name.lower().endswith(".pdf"):
            raise ValueError("Invalid file upload: only .pdf files are permitted.")
        if not content_bytes:
            raise ValueError("Invalid file upload: file is empty.")
        if len(content_bytes) > MAX_UPLOAD_BYTES:
            raise ValueError("Invalid file upload: file exceeds 50 MB limit.")
        if not content_bytes.startswith(b"%PDF"):
            raise ValueError("Invalid file upload: file header is not a valid PDF.")

        safe_name = _SAFE_FILENAME_RE.sub("_", base_name)
        self.settings.policies_dir.mkdir(parents=True, exist_ok=True)
        target_path = self.settings.policies_dir / safe_name
        target_path.write_bytes(content_bytes)
        return target_path

    def rebuild_index(
        self,
        admin_user: User,
        approved_files: list[str] | None = None,
    ) -> IndexManifest:
        """Rebuild and activate the FAISS index (admin only)."""
        require_admin(admin_user)

        # Free active store before building a new index to reduce peak memory
        self.rag_engine._vector_store = None
        self.rag_engine._manifest = None
        gc.collect()

        try:
            embedder = self.rag_engine._get_embeddings()
            manifest = build_vector_index(
                self.settings,
                embeddings=embedder,
                approved_files=approved_files,
            )
        except IngestionError as exc:
            with session_scope(self.session_factory) as session:
                PolicyRepository.record_failed_build(session, "failed_admin_rebuild", str(exc))
            raise

        with session_scope(self.session_factory) as session:
            PolicyRepository.sync_manifest(session, manifest)

        return manifest

    def delete_policy_pdf(self, admin_user: User, filename: str) -> IndexManifest:
        """Remove a policy PDF from policies_dir and rebuild the active index (admin only)."""
        require_admin(admin_user)
        safe_name = Path(filename).name
        target = self.settings.policies_dir / safe_name
        if not target.exists() or not target.is_file():
            raise FileNotFoundError(f"Policy file '{safe_name}' not found.")
        target.unlink()
        return self.rebuild_index(admin_user=admin_user)

    def list_admin_policies(self, admin_user: User) -> list[PolicyDocument]:
        """List policy document records (admin only)."""
        require_admin(admin_user)
        with session_scope(self.session_factory) as session:
            return PolicyRepository.list_policy_documents(session)

    def list_admin_builds(self, admin_user: User, limit: int = 10) -> list[IndexBuild]:
        """List recent index build records (admin only)."""
        require_admin(admin_user)
        with session_scope(self.session_factory) as session:
            return PolicyRepository.list_recent_builds(session, limit=limit)

    def get_admin_metrics(self, admin_user: User) -> dict[str, int | float | None]:
        """Return operational query, latency, and feedback metrics (admin only)."""
        require_admin(admin_user)
        with session_scope(self.session_factory) as session:
            return PolicyRepository.get_operational_metrics(session)

    def list_admin_feedback(self, admin_user: User, limit: int = 20) -> list[Feedback]:
        """Return recent user feedback records (admin only)."""
        require_admin(admin_user)
        with session_scope(self.session_factory) as session:
            return PolicyRepository.list_recent_feedback(session, limit=limit)

    def list_admin_recent_activity(
        self, admin_user: User, limit: int = 15
    ) -> list[dict[str, object]]:
        """Return recent assistant Q&A activity summaries (admin only)."""
        require_admin(admin_user)
        with session_scope(self.session_factory) as session:
            return PolicyRepository.list_recent_assistant_activity(session, limit=limit)
