"""Zyro Dynamics HR Help Desk - Streamlit Application Entry Point."""

from __future__ import annotations

import streamlit as st

from backend.auth import AuthorizationError, is_admin_user
from backend.config import get_settings
from backend.ingestion import index_needs_sync
from backend.models import Conversation, User
from backend.repositories import ConversationRepository
from backend.schemas import Citation
from backend.services import HRHelpDeskService
from ui.components import (
    ICON_PATH,
    LOGO_PATH,
    get_assistant_avatar,
    render_citations,
    render_response_footer,
    render_sidebar_brand,
    render_top_header,
    render_welcome_empty_state,
)
from ui.styles import inject_corporate_styles

st.set_page_config(
    page_title="Zyro Dynamics HR Help Desk",
    page_icon=str(ICON_PATH) if ICON_PATH.exists() else "📘",
    layout="wide",
    initial_sidebar_state="auto",
)


@st.cache_resource
def get_service() -> HRHelpDeskService:
    """Initialize and cache the HRHelpDeskService across Streamlit reruns."""
    settings = get_settings()
    return HRHelpDeskService(settings=settings)


def _init_session_state(service: HRHelpDeskService) -> None:
    if "active_conversation_id" not in st.session_state:
        st.session_state["active_conversation_id"] = None
    if "active_page" not in st.session_state:
        st.session_state["active_page"] = "chat"
    if "pending_question" not in st.session_state:
        st.session_state["pending_question"] = None
    if "is_processing" not in st.session_state:
        st.session_state["is_processing"] = False
    if "current_user" not in st.session_state:
        if not service.settings.auth_enabled:
            st.session_state["current_user"] = service.get_default_demo_user()
        else:
            st.session_state["current_user"] = None


def _deduplicate_recent_conversations(
    conversations: list[Conversation],
    active_conversation_id: str | None,
    limit: int = 12,
) -> list[Conversation]:
    """Keep the newest unique session per normalized title while preserving active selection."""
    seen_titles: set[str] = set()
    unique: list[Conversation] = []

    if active_conversation_id:
        for convo in conversations:
            if convo.id == active_conversation_id:
                seen_titles.add(convo.title.strip().lower())
                unique.append(convo)
                break

    for convo in conversations:
        key = convo.title.strip().lower()
        if convo.id == active_conversation_id or key in seen_titles:
            continue
        seen_titles.add(key)
        unique.append(convo)
        if len(unique) >= limit:
            break

    return sorted(unique, key=lambda c: c.updated_at, reverse=True)


def _render_sign_in_view(service: HRHelpDeskService) -> None:
    _, center_col, _ = st.columns([1, 2, 1])
    with center_col:
        if LOGO_PATH.exists():
            st.image(str(LOGO_PATH), width=260)
        st.markdown(
            """
            <div class="zyro-welcome-card">
                <div class="zyro-welcome-copy">
                    <div class="zyro-welcome-title">Zyro Dynamics HR Help Desk</div>
                    <p class="zyro-welcome-text">
                        Sign in with your company account to ask questions about approved Zyro Dynamics HR policies.
                    </p>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        with st.form("sign_in_form"):
            email = st.text_input("Company Email")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Sign in", use_container_width=True)
            if submitted:
                user = service.sign_in(email=email, password=password)
                if user is None:
                    st.error("Invalid email or password, or account is inactive.")
                else:
                    st.session_state["current_user"] = user
                    st.session_state["active_conversation_id"] = None
                    st.rerun()


def _render_sidebar(service: HRHelpDeskService, user: User, kb_summary: dict) -> None:
    with st.sidebar:
        # 1. Brand logo header
        render_sidebar_brand()

        # 2. Primary action
        if st.button("+ New chat", use_container_width=True, key="sidebar_new_chat"):
            st.session_state["active_conversation_id"] = None
            st.session_state["active_page"] = "chat"
            st.rerun()

        st.divider()

        # 3. Recent conversations (deduplicated by title)
        st.markdown("### Recent conversations")
        raw_recent = service.list_conversations(user, limit=40)
        recent = _deduplicate_recent_conversations(
            raw_recent,
            active_conversation_id=st.session_state.get("active_conversation_id"),
            limit=12,
        )
        if not recent:
            st.caption("No conversations yet.")
        else:
            for convo in recent:
                col_title, col_del = st.columns([4.2, 1.1])
                with col_title:
                    if st.button(
                        convo.title,
                        key=f"convo_select_{convo.id}",
                        use_container_width=True,
                    ):
                        st.session_state["active_conversation_id"] = convo.id
                        st.session_state["active_page"] = "chat"
                        st.rerun()
                with col_del:
                    if st.button(
                        "🗑️",
                        key=f"convo_del_{convo.id}",
                        help="Delete conversation",
                        use_container_width=True,
                    ):
                        service.delete_conversation(user, convo.id)
                        if st.session_state.get("active_conversation_id") == convo.id:
                            st.session_state["active_conversation_id"] = None
                        st.rerun()

        st.divider()

        # 4. Indexed policies summary
        st.markdown("### Indexed policies")
        if kb_summary["has_active_index"]:
            st.caption(
                f"{kb_summary['document_count']} documents | "
                f"{kb_summary['page_count']} pages | "
                f"{kb_summary['chunk_count']} chunks"
            )
            with st.expander(f"View {len(kb_summary['available_pdf_names'])} approved PDFs", expanded=False):
                for name in kb_summary["available_pdf_names"]:
                    st.caption(f"• {name}")
        else:
            st.caption("No policy index active yet.")

        st.divider()

        # 5. Role controls
        if is_admin_user(user):
            nav_label = (
                "← Back to Chat"
                if st.session_state["active_page"] == "admin"
                else "HR Admin Dashboard"
            )
            if st.button(nav_label, use_container_width=True, key="nav_admin_toggle"):
                st.session_state["active_page"] = (
                    "chat" if st.session_state["active_page"] == "admin" else "admin"
                )
                st.rerun()
        elif not service.settings.auth_enabled and service.settings.app_mode == "local_demo":
            with st.expander("HR Admin Operator"):
                op_password = ""
                if service.settings.admin_password_hash:
                    op_password = st.text_input("Operator password", type="password", key="op_pw")
                if st.button("Switch to HR Admin mode", key="switch_demo_admin", use_container_width=True):
                    if service.verify_admin_operator_password(op_password):
                        st.session_state["current_user"] = service.get_demo_admin_user()
                        st.session_state["active_conversation_id"] = None
                        st.session_state["active_page"] = "admin"
                        st.rerun()
                    else:
                        st.error("Invalid operator password.")

        if service.settings.auth_enabled:
            if st.button("Sign out", use_container_width=True, key="sidebar_sign_out"):
                st.session_state["current_user"] = None
                st.session_state["active_conversation_id"] = None
                st.session_state["active_page"] = "chat"
                st.rerun()
        elif is_admin_user(user):
            if st.button("Return to Employee view", use_container_width=True, key="return_demo_emp"):
                st.session_state["current_user"] = service.get_default_demo_user()
                st.session_state["active_conversation_id"] = None
                st.session_state["active_page"] = "chat"
                st.rerun()

        st.divider()

        # 6. Help / About & local storage notice
        with st.expander("Help / About"):
            st.caption(
                "Answers are grounded strictly in approved Zyro Dynamics HR policy PDFs. "
                "Conversations and feedback are stored in the configured database for quality and history support."
            )


def _render_admin_view(service: HRHelpDeskService, user: User, kb_summary: dict) -> None:
    if not is_admin_user(user):
        st.error("Administrator permissions are required to view this page.")
        return

    st.subheader("HR Policy Knowledge Base & Operational Metrics")

    metrics = service.get_admin_metrics(user)
    avg_lat = f"{metrics['avg_latency_ms']} ms" if metrics["avg_latency_ms"] is not None else "—"
    fb_summary = f"{metrics['helpful_count']} 👍 / {metrics['not_helpful_count']} 👎"

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Indexed Docs / Chunks", f"{kb_summary['document_count']} / {kb_summary['chunk_count']}")
    k2.metric("Questions (Refusals)", f"{metrics['total_questions']} ({metrics['refusal_count']})")
    k3.metric("Avg Response Latency", avg_lat)
    k4.metric("Feedback Summary", fb_summary)

    st.markdown("#### Upload & Auto-Index Policy PDF")
    st.caption(
        "Any PDF uploaded here (or added directly to `data/policies/`) is automatically indexed so users can ask questions about it immediately."
    )
    uploaded_file = st.file_uploader(
        "Select an approved Zyro Dynamics policy or reference PDF",
        type=["pdf"],
        accept_multiple_files=False,
    )
    if uploaded_file is not None:
        if st.button("Upload & Index PDF", type="primary", key="save_uploaded_pdf_btn"):
            with st.spinner(f"Saving and indexing '{uploaded_file.name}'..."):
                try:
                    saved_path = service.save_uploaded_policy_pdf(
                        admin_user=user,
                        filename=uploaded_file.name,
                        content_bytes=uploaded_file.getvalue(),
                    )
                    manifest = service.rebuild_index(admin_user=user)
                    st.success(
                        f"Saved '{saved_path.name}' and activated index '{manifest.index_version}' "
                        f"({manifest.document_count} documents, {manifest.page_count} pages, {manifest.chunk_count} chunks)."
                    )
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Upload / indexing failed: {exc}")

    st.markdown("#### Index Rebuild")
    st.caption(
        "Rebuilding creates a new versioned FAISS index and validates counts before replacing the active index."
    )
    if st.button("Rebuild Policy Index", type="primary", key="rebuild_index_btn"):
        with st.spinner("Validating PDFs, generating embeddings, and building FAISS index..."):
            try:
                manifest = service.rebuild_index(admin_user=user)
                st.success(
                    f"Index '{manifest.index_version}' activated: "
                    f"{manifest.document_count} documents, {manifest.page_count} pages, {manifest.chunk_count} chunks."
                )
                st.rerun()
            except Exception as exc:  # noqa: BLE001
                st.error(f"Index rebuild failed: {exc}")

    st.markdown("#### Policy Document Inventory")
    docs = service.list_admin_policies(user)
    if not docs:
        st.info("No policy documents recorded in the database yet.")
    else:
        rows = [
            {
                "File Name": doc.source_file,
                "Code": doc.document_code or "-",
                "Version": doc.document_version or "-",
                "Effective Date": doc.effective_date or "-",
                "Pages": doc.page_count,
                "Chunks": doc.chunk_count,
                "Status": doc.status,
                "Indexed At": doc.indexed_at.strftime("%Y-%m-%d %H:%M UTC") if doc.indexed_at else "-",
            }
            for doc in docs
        ]
        st.dataframe(rows, use_container_width=True, hide_index=True)

    col_builds, col_fb = st.columns(2)
    with col_builds:
        st.markdown("#### Recent Index Builds")
        builds = service.list_admin_builds(user, limit=10)
        if builds:
            build_rows = [
                {
                    "Version": b.index_version,
                    "Status": b.status,
                    "Docs": b.document_count,
                    "Chunks": b.chunk_count,
                    "Completed": b.completed_at.strftime("%Y-%m-%d %H:%M UTC") if b.completed_at else "-",
                }
                for b in builds
            ]
            st.dataframe(build_rows, use_container_width=True, hide_index=True)
        else:
            st.caption("No index build records yet.")

    with col_fb:
        st.markdown("#### Recent User Feedback")
        feedback_items = service.list_admin_feedback(user, limit=15)
        if feedback_items:
            fb_rows = [
                {
                    "Rating": "Helpful" if fb.rating == 1 else "Not helpful",
                    "Comment": fb.comment or "-",
                    "Submitted": fb.created_at.strftime("%Y-%m-%d %H:%M UTC"),
                }
                for fb in feedback_items
            ]
            st.dataframe(fb_rows, use_container_width=True, hide_index=True)
        else:
            st.caption("No feedback submitted yet.")


def _handle_question_submission(
    service: HRHelpDeskService,
    user: User,
    question: str,
) -> None:
    convo_id = st.session_state.get("active_conversation_id")
    st.session_state["is_processing"] = True
    try:
        with st.chat_message("user"):
            st.markdown(question)

        with st.chat_message("assistant", avatar=get_assistant_avatar()):
            with st.spinner("Searching approved policy documents..."):
                result = service.ask_question(
                    user=user,
                    question=question,
                    conversation_id=convo_id,
                )

            if not result.ok:
                st.error(result.error_message or "Unable to process your question right now.")
                return

            if result.conversation_id:
                st.session_state["active_conversation_id"] = result.conversation_id

            if result.is_refusal:
                st.markdown(
                    f'<div class="zyro-refusal-note">{result.answer}</div>',
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(result.answer)
                render_citations(result.citations)
                st.caption(f"Response time: {result.latency_ms} ms")
    finally:
        st.session_state["is_processing"] = False


def _render_chat_view(service: HRHelpDeskService, user: User, kb_summary: dict) -> None:
    convo_id = st.session_state.get("active_conversation_id")
    conversation = service.get_conversation(user, convo_id) if convo_id else None

    if conversation is None or not conversation.messages:
        def _queue_sample(prompt_text: str) -> None:
            st.session_state["pending_question"] = prompt_text

        render_welcome_empty_state(
            has_active_index=kb_summary["has_active_index"],
            on_sample_click=_queue_sample,
        )
    else:
        for msg in conversation.messages:
            avatar = get_assistant_avatar() if msg.role == "assistant" else None
            with st.chat_message(msg.role, avatar=avatar):
                if msg.role == "assistant" and msg.is_refusal:
                    st.markdown(
                        f'<div class="zyro-refusal-note">{msg.content}</div>',
                        unsafe_allow_html=True,
                    )
                else:
                    st.markdown(msg.content)

                if msg.role == "assistant":
                    if msg.citations and not msg.is_refusal:
                        cit_items = [
                            Citation(
                                source_file=c.source_file,
                                page_number=c.page_number,
                                snippet=c.snippet,
                                document_code=c.document_code,
                                document_version=c.document_version,
                            )
                            for c in msg.citations
                        ]
                        render_citations(cit_items)

                    with service.session_factory() as session:
                        fb = ConversationRepository.get_feedback_for_message(
                            session, message_id=msg.id, user_id=user.id
                        )
                        current_rating = fb.rating if fb else None

                    render_response_footer(
                        message_id=msg.id,
                        latency_ms=msg.latency_ms,
                        current_rating=current_rating,
                        on_submit=lambda mid, r, c: service.submit_feedback(user, mid, r, c),
                    )

    pending = st.session_state.pop("pending_question", None)
    user_input = st.chat_input(
        "Ask your HR policy question...",
        disabled=st.session_state.get("is_processing", False),
    )
    question_to_run = pending or user_input
    if question_to_run:
        _handle_question_submission(service, user, question_to_run)
        if not st.session_state.get("is_processing"):
            st.rerun()


def main() -> None:
    inject_corporate_styles()
    service = get_service()
    _init_session_state(service)

    user: User | None = st.session_state.get("current_user")
    if user is None:
        _render_sign_in_view(service)
        return

    if index_needs_sync(service.settings):
        with st.spinner("New or updated policy PDF detected. Updating knowledge base..."):
            try:
                service.sync_policies_if_changed()
            except Exception as exc:  # noqa: BLE001
                st.warning(f"Could not auto-index updated PDFs: {exc}")

    kb_summary = service.get_knowledge_base_summary()
    render_top_header(user_display=user.display_name, role_label=user.role)
    _render_sidebar(service, user, kb_summary)

    if st.session_state.get("active_page") == "admin":
        _render_admin_view(service, user, kb_summary)
    else:
        _render_chat_view(service, user, kb_summary)


if __name__ == "__main__":
    main()
