"""Zyro Dynamics HR Help Desk - Streamlit Application Entry Point."""

from __future__ import annotations

import os

import streamlit as st

from backend.auth import AuthorizationError, is_admin_user
from backend.config import get_settings
from backend.ingestion import discover_pdfs, index_needs_sync
from backend.models import Conversation, User
from backend.repositories import ConversationRepository
from backend.schemas import Citation
from backend.services import HRHelpDeskService
from ui.components import (
    ICON_PATH,
    LOGO_PATH,
    format_chat_for_export,
    get_assistant_avatar,
    render_citations,
    render_response_footer,
    render_sidebar_brand,
    render_sidebar_hr_contacts,
    render_top_header,
    render_welcome_empty_state,
)
from ui.styles import inject_corporate_styles

ADMIN_COMMAND = "//nirvaagi"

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
    if "confirm_clear_history" not in st.session_state:
        st.session_state["confirm_clear_history"] = False
    if "prompt_admin_password" not in st.session_state:
        st.session_state["prompt_admin_password"] = False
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


def _activate_nirvaagi_admin(service: HRHelpDeskService, user: User) -> None:
    """Handle //nirvaagi admin activation without exposing admin controls to regular users."""
    if is_admin_user(user):
        st.session_state["active_page"] = "admin"
        st.rerun()
        return

    if service.settings.auth_enabled:
        st.warning("Administrator permissions are required. Please sign in with an HR Admin account.")
        return

    if service.settings.admin_password_hash:
        st.session_state["prompt_admin_password"] = True
        st.rerun()
        return

    if service.settings.app_mode == "local_demo":
        st.session_state["current_user"] = service.get_demo_admin_user()
        st.session_state["active_conversation_id"] = None
        st.session_state["active_page"] = "admin"
        st.rerun()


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
            st.session_state["confirm_clear_history"] = False
            st.rerun()

        # 3. Export active conversation (.txt)
        active_convo_id = st.session_state.get("active_conversation_id")
        if active_convo_id:
            active_convo = service.get_conversation(user, active_convo_id)
            if active_convo and active_convo.messages:
                export_payload = [
                    {
                        "role": m.role,
                        "content": m.content,
                        "citations": [
                            {"source_file": c.source_file, "page_number": c.page_number}
                            for c in m.citations
                        ],
                    }
                    for m in active_convo.messages
                ]
                st.download_button(
                    label="Download Chat (.txt)",
                    data=format_chat_for_export(export_payload),
                    file_name="zyro_hr_chat.txt",
                    mime="text/plain",
                    use_container_width=True,
                    key="sidebar_download_chat",
                )

        st.divider()

        # 4. Recent conversations (deduplicated by title) + Clear All History
        st.markdown("### Recent conversations")
        raw_recent = service.list_conversations(user, limit=40)
        recent = _deduplicate_recent_conversations(
            raw_recent,
            active_conversation_id=active_convo_id,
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

            if not st.session_state.get("confirm_clear_history"):
                if st.button("Clear All History", key="clear_history_btn", use_container_width=True):
                    st.session_state["confirm_clear_history"] = True
                    st.rerun()
            else:
                c_yes, c_no = st.columns(2)
                with c_yes:
                    if st.button("Confirm Clear", key="confirm_clear_yes", use_container_width=True):
                        service.clear_all_conversations(user)
                        st.session_state["active_conversation_id"] = None
                        st.session_state["confirm_clear_history"] = False
                        st.rerun()
                with c_no:
                    if st.button("Cancel", key="confirm_clear_no", use_container_width=True):
                        st.session_state["confirm_clear_history"] = False
                        st.rerun()

        st.divider()

        # 5. Indexed policies + Downloadable Company PDFs for employees
        st.markdown("### Company Policy PDFs")
        pdf_paths = discover_pdfs(service.settings.policies_dir)
        if kb_summary["has_active_index"]:
            st.caption(
                f"{kb_summary['document_count']} documents | "
                f"{kb_summary['page_count']} pages | "
                f"{kb_summary['chunk_count']} chunks"
            )
        else:
            st.caption("No policy index active yet.")

        if pdf_paths:
            with st.expander(f"Download Policy PDFs ({len(pdf_paths)})", expanded=False):
                for pdf_path in pdf_paths:
                    try:
                        pdf_bytes = pdf_path.read_bytes()
                    except OSError:
                        continue
                    st.download_button(
                        label=f"📄 {pdf_path.name}",
                        data=pdf_bytes,
                        file_name=pdf_path.name,
                        mime="application/pdf",
                        use_container_width=True,
                        key=f"dl_pdf_{pdf_path.name}",
                    )

        st.divider()

        # 6. Admin navigation ONLY shown once authenticated/unlocked as admin (via //nirvaagi)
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

            if not service.settings.auth_enabled:
                if st.button("Return to Employee view", use_container_width=True, key="return_demo_emp"):
                    st.session_state["current_user"] = service.get_default_demo_user()
                    st.session_state["active_conversation_id"] = None
                    st.session_state["active_page"] = "chat"
                    st.rerun()
            st.divider()

        if service.settings.auth_enabled:
            if st.button("Sign out", use_container_width=True, key="sidebar_sign_out"):
                st.session_state["current_user"] = None
                st.session_state["active_conversation_id"] = None
                st.session_state["active_page"] = "chat"
                st.rerun()

        # 7. HR Contact & Escalation + Help / About
        render_sidebar_hr_contacts()
        with st.expander("Help / About"):
            st.caption(
                "Answers are grounded strictly in approved Zyro Dynamics policy PDFs. "
                "Conversations and feedback are stored in the configured database for history and quality tracking."
            )


def _render_admin_view(service: HRHelpDeskService, user: User, kb_summary: dict) -> None:
    if not is_admin_user(user):
        st.error("Administrator permissions are required to view this page.")
        return

    col_title, col_exit = st.columns([4, 1.3])
    with col_title:
        st.subheader("HR Knowledge Base & Admin Dashboard")
    with col_exit:
        if st.button("← Exit Admin Mode", key="admin_top_exit", use_container_width=True):
            if not service.settings.auth_enabled:
                st.session_state["current_user"] = service.get_default_demo_user()
                st.session_state["active_conversation_id"] = None
            st.session_state["active_page"] = "chat"
            st.rerun()

    metrics = service.get_admin_metrics(user)
    total_q = metrics["total_questions"] or 0
    refusals = metrics["refusal_count"] or 0
    answered = max(0, total_q - refusals)
    refusal_rate = f"{round((refusals / total_q) * 100)}%" if total_q else "0%"
    avg_lat = f"{metrics['avg_latency_ms']} ms" if metrics["avg_latency_ms"] is not None else "—"
    helpful = metrics["helpful_count"] or 0
    not_helpful = metrics["not_helpful_count"] or 0
    fb_total = helpful + not_helpful
    fb_rate = f" ({round((helpful / fb_total) * 100)}%)" if fb_total else ""

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Docs / Pages / Chunks", f"{kb_summary['document_count']} / {kb_summary['page_count']} / {kb_summary['chunk_count']}")
    k2.metric("Conversations", str(metrics["total_conversations"]))
    k3.metric("Answered / Refused", f"{answered} / {refusals} ({refusal_rate})")
    k4.metric("Avg Latency", avg_lat)
    k5.metric("Feedback (👍 / 👎)", f"{helpful} / {not_helpful}{fb_rate}")

    with st.expander("System & RAG Configuration Details", expanded=False):
        db_dialect = service.session_factory.kw["bind"].dialect.name
        embed_backend = os.getenv("EMBEDDING_BACKEND", "auto")
        c1, c2 = st.columns(2)
        with c1:
            st.markdown(f"- **Active Index Version:** `{kb_summary['index_version'] or 'None'}`")
            st.markdown(f"- **Policies Directory:** `{service.settings.policies_dir}`")
            st.markdown(f"- **Database Engine:** `{db_dialect}`")
            st.markdown(f"- **Auth Enabled:** `{service.settings.auth_enabled}` (`{service.settings.app_mode}`)")
        with c2:
            st.markdown(f"- **LLM Model:** `{service.settings.llm_model}` (temp `{service.settings.llm_temperature}`)")
            st.markdown(f"- **Embedding Model:** `{service.settings.embedding_model}` (`{embed_backend}`)")
            st.markdown(f"- **Chunk Size / Overlap:** `{service.settings.chunk_size} / {service.settings.chunk_overlap}`")
            st.markdown(f"- **MMR Retrieval:** `k={service.settings.retrieval_k}`, `fetch_k={service.settings.retrieval_fetch_k}`, `min_score={service.settings.min_relevance_score}`")

    st.markdown("#### Upload & Auto-Index New Policy PDF(s)")
    st.caption(
        "Upload one or more approved PDFs below. Files are validated, saved to the knowledge base folder, "
        "and indexed automatically so employees can ask questions about them right away."
    )
    uploaded_files = st.file_uploader(
        "Select approved policy or reference PDF file(s)",
        type=["pdf"],
        accept_multiple_files=True,
    )
    if uploaded_files:
        if st.button("Upload & Index PDF(s)", type="primary", key="save_uploaded_pdf_btn"):
            with st.spinner(f"Validating and indexing {len(uploaded_files)} PDF(s)..."):
                try:
                    saved_names: list[str] = []
                    for uf in uploaded_files:
                        saved_path = service.save_uploaded_policy_pdf(
                            admin_user=user,
                            filename=uf.name,
                            content_bytes=uf.getvalue(),
                        )
                        saved_names.append(saved_path.name)

                    manifest = service.rebuild_index(admin_user=user)
                    failed_uploads = [
                        d for d in manifest.documents
                        if d.source_file in saved_names and d.status != "active"
                    ]
                    if failed_uploads:
                        for bad in failed_uploads:
                            st.warning(
                                f"'{bad.source_file}' could not be indexed ({bad.error_message})."
                            )
                    else:
                        st.success(
                            f"Uploaded & indexed {', '.join(saved_names)}! Active index '{manifest.index_version}' "
                            f"now has {manifest.document_count} documents, {manifest.page_count} pages, and {manifest.chunk_count} chunks."
                        )
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Upload / indexing failed: {exc}")

    col_rebuild, col_remove = st.columns(2)
    with col_rebuild:
        st.markdown("#### Manual Index Rebuild")
        if st.button("Rebuild Policy Index", key="rebuild_index_btn", use_container_width=True):
            with st.spinner("Validating PDFs and rebuilding FAISS index..."):
                try:
                    manifest = service.rebuild_index(admin_user=user)
                    st.success(
                        f"Index '{manifest.index_version}' activated: "
                        f"{manifest.document_count} documents, {manifest.page_count} pages, {manifest.chunk_count} chunks."
                    )
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Index rebuild failed: {exc}")

    with col_remove:
        st.markdown("#### Remove a Policy PDF")
        available_names = kb_summary["available_pdf_names"]
        if len(available_names) > 1:
            selected_to_delete = st.selectbox(
                "Select PDF to remove",
                options=available_names,
                key="admin_delete_pdf_select",
                label_visibility="collapsed",
            )
            if st.button("Remove & Re-index", key="admin_delete_pdf_btn", use_container_width=True):
                with st.spinner(f"Removing '{selected_to_delete}' and rebuilding index..."):
                    try:
                        manifest = service.delete_policy_pdf(admin_user=user, filename=selected_to_delete)
                        st.success(
                            f"Removed '{selected_to_delete}'. Active index now has {manifest.document_count} documents."
                        )
                        st.rerun()
                    except Exception as exc:  # noqa: BLE001
                        st.error(f"Could not remove PDF: {exc}")
        else:
            st.caption("At least one active PDF is required in the knowledge base.")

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

    st.markdown("#### Recent Assistant Q&A Activity")
    activity_rows = service.list_admin_recent_activity(user, limit=15)
    if activity_rows:
        st.dataframe(activity_rows, use_container_width=True, hide_index=True)
    else:
        st.caption("No Q&A activity recorded yet.")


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
    if st.session_state.get("prompt_admin_password"):
        with st.form("nirvaagi_pw_form"):
            pw = st.text_input("Enter HR Admin operator password", type="password")
            c_sub, c_cancel = st.columns(2)
            with c_sub:
                submitted = st.form_submit_button("Unlock Admin Panel", use_container_width=True)
            with c_cancel:
                cancelled = st.form_submit_button("Cancel", use_container_width=True)

            if cancelled:
                st.session_state["prompt_admin_password"] = False
                st.rerun()
            if submitted:
                if service.verify_admin_operator_password(pw):
                    st.session_state["prompt_admin_password"] = False
                    st.session_state["current_user"] = service.get_demo_admin_user()
                    st.session_state["active_conversation_id"] = None
                    st.session_state["active_page"] = "admin"
                    st.rerun()
                else:
                    st.error("Invalid operator password.")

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
        if question_to_run.strip().lower() == ADMIN_COMMAND:
            _activate_nirvaagi_admin(service, user)
            return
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

    # Support optional URL parameter (?nirvaagi or ?admin=nirvaagi) in addition to //nirvaagi chat command
    if "nirvaagi" in st.query_params or str(st.query_params.get("admin", "")).lower() == "nirvaagi":
        st.query_params.clear()
        _activate_nirvaagi_admin(service, user)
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
