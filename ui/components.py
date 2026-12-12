"""Reusable Streamlit UI components for chat, citations, feedback, and admin views."""

from __future__ import annotations

import base64
from functools import lru_cache
from html import escape
from pathlib import Path
from typing import Callable

import streamlit as st

from backend.schemas import Citation

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
LOGO_PATH = ASSETS_DIR / "zyro_logo.png"
ICON_PATH = ASSETS_DIR / "zyro_icon.png"

STARTER_PROMPTS: list[tuple[str, str]] = [
    ("Annual leave — How is annual leave handled?", "How is annual leave handled?"),
    ("Work-from-home — What is the WFH policy?", "What is the work-from-home policy?"),
    ("Travel expenses — How are claims submitted?", "How are travel expenses claimed?"),
    ("Out-of-scope guardrail test — Weather in Tokyo", "What is the weather in Tokyo?"),
]


@lru_cache(maxsize=4)
def _image_data_uri(image_path: Path) -> str:
    if not image_path.exists():
        return ""
    encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def get_assistant_avatar() -> str | None:
    """Return path to the cropped Zyro bot avatar if available."""
    return str(ICON_PATH) if ICON_PATH.exists() else None


def render_sidebar_brand() -> None:
    """Render the full Zyro Dynamics HR Chatbot logo inside the navy sidebar."""
    logo_uri = _image_data_uri(LOGO_PATH)
    if logo_uri:
        st.markdown(
            f"""
            <div class="zyro-sidebar-logo-card">
                <img src="{logo_uri}" alt="Zyro Dynamics HR Chatbot" />
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        st.markdown("## HR HELP DESK")
        st.caption("Zyro Dynamics Pvt. Ltd.")


def render_top_header(user_display: str, role_label: str) -> None:
    """Render compact, scannable corporate header strip with bot icon."""
    icon_uri = _image_data_uri(ICON_PATH)
    icon_html = (
        f'<img class="zyro-header-icon" src="{icon_uri}" alt="Zyro HR Bot" />'
        if icon_uri
        else ""
    )
    st.markdown(
        f"""
        <div class="zyro-header" role="banner">
            <div class="zyro-header-left">
                {icon_html}
                <span class="zyro-brand">ZYRO DYNAMICS &mdash; HR HELP DESK</span>
                <span class="zyro-pill">Strictly grounded in approved HR PDFs</span>
            </div>
            <div class="zyro-role-badge">
                <strong>{escape(user_display)}</strong> &middot; {escape(role_label)}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_welcome_empty_state(
    has_active_index: bool,
    on_sample_click: Callable[[str], None],
) -> None:
    """Render hero welcome card with logo and starter prompt chips."""
    logo_uri = _image_data_uri(LOGO_PATH)
    logo_block = (
        f'<div class="zyro-welcome-logo"><img src="{logo_uri}" alt="Zyro Dynamics HR Chatbot" /></div>'
        if logo_uri
        else ""
    )
    st.markdown(
        f"""
        <div class="zyro-welcome-card">
            <div class="zyro-welcome-copy">
                <div class="zyro-welcome-title">Welcome to Zyro HR Help Desk</div>
                <p class="zyro-welcome-text">
                    Ask questions about approved Zyro Dynamics HR policies. Grounded answers include
                    inline policy citations, expandable source snippets, and strict out-of-scope refusals.
                </p>
            </div>
            {logo_block}
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not has_active_index:
        st.warning(
            "No policy knowledge base is currently indexed. "
            "An HR administrator must upload approved policy PDFs and build the index before questions can be answered."
        )
        return

    st.caption("Starter prompts (click any chip to run):")
    cols = st.columns(2)
    for idx, (label, prompt_text) in enumerate(STARTER_PROMPTS):
        with cols[idx % 2]:
            if st.button(label, key=f"sample_prompt_{idx}", use_container_width=True):
                on_sample_click(prompt_text)


def render_citations(citations: list[Citation | dict]) -> None:
    """Render collapsible source citation expanders with metadata and snippet preview."""
    if not citations:
        return

    with st.expander(f"Sources ({len(citations)})", expanded=False):
        for idx, item in enumerate(citations, start=1):
            if isinstance(item, dict):
                source_file = str(item.get("source_file", "Unknown"))
                page_number = int(item.get("page_number", 1))
                snippet = str(item.get("snippet", ""))
                doc_code = item.get("document_code")
                doc_version = item.get("document_version")
                effective_date = item.get("effective_date")
            else:
                source_file = item.source_file
                page_number = item.page_number
                snippet = item.snippet
                doc_code = item.document_code
                doc_version = item.document_version
                effective_date = item.effective_date

            meta_parts = [f"Page {page_number}"]
            if doc_code:
                meta_parts.append(str(doc_code))
            if doc_version:
                meta_parts.append(str(doc_version))
            if effective_date:
                meta_parts.append(f"Effective: {effective_date}")

            st.markdown(
                f'<div class="zyro-citation-meta"><strong>{idx}. {escape(source_file)}</strong> &mdash; {escape(" | ".join(meta_parts))}</div>',
                unsafe_allow_html=True,
            )
            st.markdown(
                f'<div class="zyro-citation-snippet">{escape(snippet)}</div>',
                unsafe_allow_html=True,
            )
            if idx < len(citations):
                st.markdown("<div style='height:8px'></div>", unsafe_allow_html=True)


def render_response_footer(
    message_id: str,
    latency_ms: int | None,
    current_rating: int | None,
    on_submit: Callable[[str, int, str | None], bool],
) -> None:
    """Render subtle footer row grouping response latency and Helpful / Not helpful controls."""
    col_latency, col_up, col_down, col_status = st.columns([1.8, 1.1, 1.35, 2.5])

    with col_latency:
        if latency_ms is not None:
            st.markdown(
                f'<div class="zyro-footer-latency">Response time: {latency_ms} ms</div>',
                unsafe_allow_html=True,
            )

    with col_up:
        up_label = "Helpful ✓" if current_rating == 1 else "Helpful"
        if st.button(up_label, key=f"fb_up_{message_id}", use_container_width=True):
            if on_submit(message_id, 1, None):
                st.toast("Feedback saved. Thank you!")
                st.rerun()

    with col_down:
        down_label = "Not helpful ✓" if current_rating == 0 else "Not helpful"
        if st.button(down_label, key=f"fb_down_{message_id}", use_container_width=True):
            st.session_state[f"show_comment_{message_id}"] = True

    with col_status:
        if current_rating is not None:
            status_text = "Saved: Helpful" if current_rating == 1 else "Saved: Not helpful"
            st.markdown(
                f'<div class="zyro-footer-latency">{status_text}</div>',
                unsafe_allow_html=True,
            )

    if st.session_state.get(f"show_comment_{message_id}"):
        with st.form(key=f"fb_form_{message_id}"):
            comment = st.text_input(
                "Optional feedback comment (no personal sensitive details)",
                key=f"fb_comment_input_{message_id}",
                max_chars=500,
            )
            submitted = st.form_submit_button("Submit feedback")
            if submitted:
                if on_submit(message_id, 0, comment):
                    st.session_state[f"show_comment_{message_id}"] = False
                    st.toast("Feedback saved. Thank you!")
                    st.rerun()


def format_chat_for_export(messages: list[dict]) -> str:
    """Format conversation messages and citations into a readable .txt export."""
    lines = ["ZYRO DYNAMICS — HR HELP DESK CHAT EXPORT", "=" * 45, ""]
    for msg in messages:
        role = str(msg.get("role", "user")).upper()
        content = str(msg.get("content", ""))
        lines.append(f"{role}:\n{content}")
        citations = msg.get("citations") or []
        if citations:
            lines.append("Sources:")
            for cit in citations:
                src = cit.get("source_file", "Unknown")
                page = cit.get("page_number", 1)
                lines.append(f"  - {src} (Page {page})")
        lines.append("")
    return "\n".join(lines)


def render_sidebar_hr_contacts() -> None:
    """Render official Zyro Dynamics HR & escalation contacts in the sidebar."""
    with st.expander("HR Contact & Escalation", expanded=False):
        st.caption("**General HR:** hr.helpdesk@zyrodynamics.com")
        st.caption("**Payroll & Reimbursements:** payroll@zyrodynamics.com")
        st.caption("**Grievances:** hr.grievance@zyrodynamics.com")
        st.caption("**POSH / ICC:** icc@zyrodynamics.com")
        st.caption("**Finance & Expenses:** finance.helpdesk@zyrodynamics.com")
        st.caption("**IT Helpdesk:** it.helpdesk@zyrodynamics.com")
        st.caption("**HR Self-Service Portal:** hrportal.zyrodynamics.com")
