"""Corporate theme and CSS helpers for the Zyro Dynamics HR Help Desk UI."""

from __future__ import annotations

import streamlit as st

CORPORATE_CSS = """
<style>
    /* Force crisp corporate light palette across app and toolbar */
    .stApp {
        background-color: #F5F7FA;
        color: #162336;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    }

    header[data-testid="stHeader"] {
        background-color: #F5F7FA;
        color: #0F2744;
    }

    /* Hide top-right Deploy button, Streamlit toolbar, three-dots menu (Print / Record screen), status widget, and footer */
    [data-testid="stToolbar"],
    [data-testid="stToolbarActions"],
    [data-testid="stAppDeployButton"],
    [data-testid="stMainMenu"],
    #MainMenu,
    footer,
    [data-testid="stStatusWidget"] {
        visibility: hidden !important;
        display: none !important;
    }

    .block-container {
        padding-top: 2.0rem;
        padding-bottom: 2rem;
        max-width: 980px;
    }

    /* Sidebar styling (deep navy with crisp light text) */
    section[data-testid="stSidebar"] {
        background-color: #0F2744;
        color: #F0F4F8;
        border-right: 1px solid #1C3B63;
    }
    section[data-testid="stSidebar"] hr {
        border-color: rgba(255, 255, 255, 0.14);
        margin: 0.75rem 0;
    }
    section[data-testid="stSidebar"] h1,
    section[data-testid="stSidebar"] h2,
    section[data-testid="stSidebar"] h3,
    section[data-testid="stSidebar"] p,
    section[data-testid="stSidebar"] span,
    section[data-testid="stSidebar"] label,
    section[data-testid="stSidebar"] div {
        color: #F0F4F8;
    }
    .zyro-sidebar-logo-card {
        background-color: #FFFFFF;
        border-radius: 12px;
        padding: 10px 14px;
        margin-bottom: 12px;
        text-align: center;
        box-shadow: 0 3px 10px rgba(0, 0, 0, 0.18);
    }
    .zyro-sidebar-logo-card img {
        max-width: 100%;
        height: auto;
        max-height: 92px;
        object-fit: contain;
        display: block;
        margin: 0 auto;
    }
    section[data-testid="stSidebar"] .stButton > button,
    section[data-testid="stSidebar"] .stDownloadButton > button {
        background-color: #1A3A63 !important;
        color: #FFFFFF !important;
        border: 1px solid #2D5588 !important;
        border-radius: 8px;
        text-align: left;
        min-height: 40px;
        transition: background-color 0.15s ease, border-color 0.15s ease;
    }
    section[data-testid="stSidebar"] .stButton > button:hover,
    section[data-testid="stSidebar"] .stDownloadButton > button:hover {
        background-color: #244D82 !important;
        border-color: #4A7BB8 !important;
        color: #FFFFFF !important;
    }

    /* High-visibility trash / delete action in sidebar */
    section[data-testid="stSidebar"] [class*="st-key-convo_del_"] button,
    [data-testid="stSidebar"] button[title*="Delete"],
    [data-testid="stSidebar"] button[aria-label*="Delete"] {
        background-color: rgba(239, 68, 68, 0.14) !important;
        border: 1px solid rgba(252, 165, 165, 0.4) !important;
        color: #fca5a5 !important;
        font-weight: 600;
        text-align: center !important;
        justify-content: center !important;
        padding: 0.25rem 0.4rem !important;
    }
    section[data-testid="stSidebar"] [class*="st-key-convo_del_"] button p {
        color: #fca5a5 !important;
    }
    section[data-testid="stSidebar"] [class*="st-key-convo_del_"] button:hover,
    [data-testid="stSidebar"] button[title*="Delete"]:hover,
    [data-testid="stSidebar"] button[aria-label*="Delete"]:hover {
        color: #ffffff !important;
        background-color: rgba(239, 68, 68, 0.32) !important;
        border-color: #f87171 !important;
    }

    /* Main area buttons (starter prompts, feedback, admin actions) */
    .stMain .stButton > button,
    div[data-testid="stAppViewContainer"] .stMainBlockContainer .stButton > button {
        background-color: #FFFFFF !important;
        color: #0F2744 !important;
        border: 1px solid #CBD5E1 !important;
        border-radius: 10px;
        font-weight: 500;
        min-height: 44px;
        padding: 0.5rem 0.9rem;
        transition: background-color 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease;
    }
    .stMain .stButton > button p,
    div[data-testid="stAppViewContainer"] .stMainBlockContainer .stButton > button p {
        color: #0F2744 !important;
    }
    .stMain .stButton > button:hover,
    div[data-testid="stAppViewContainer"] .stMainBlockContainer .stButton > button:hover {
        background-color: #EBF3FC !important;
        border-color: #1D5B9B !important;
        color: #0F2744 !important;
        box-shadow: 0 2px 6px rgba(29, 91, 155, 0.12);
    }
    .stMain .stButton > button[kind="primary"],
    div[data-testid="stAppViewContainer"] .stMainBlockContainer .stButton > button[kind="primary"] {
        background-color: #1D5B9B !important;
        color: #FFFFFF !important;
        border-color: #1D5B9B !important;
    }
    .stMain .stButton > button[kind="primary"] p,
    div[data-testid="stAppViewContainer"] .stMainBlockContainer .stButton > button[kind="primary"] p {
        color: #FFFFFF !important;
    }
    .stButton > button:focus-visible {
        outline: 2px solid #1D5B9B;
        outline-offset: 2px;
    }

    /* Compact top header strip */
    .zyro-header {
        background-color: #FFFFFF;
        border: 1px solid #DCE3EC;
        border-radius: 12px;
        padding: 10px 18px;
        margin-bottom: 14px;
        display: flex;
        align-items: center;
        justify-content: space-between;
        flex-wrap: wrap;
        gap: 10px;
        box-shadow: 0 1px 4px rgba(15, 39, 68, 0.04);
    }
    .zyro-header-left {
        display: flex;
        align-items: center;
        gap: 10px;
        flex-wrap: wrap;
    }
    .zyro-header-icon {
        width: 34px;
        height: 34px;
        border-radius: 50%;
        object-fit: cover;
        flex-shrink: 0;
    }
    .zyro-brand {
        font-size: 1.05rem;
        font-weight: 700;
        color: #0F2744;
        letter-spacing: 0.02em;
    }
    .zyro-pill {
        display: inline-block;
        font-size: 0.78rem;
        font-weight: 600;
        color: #1D5B9B;
        background-color: #EBF3FC;
        border: 1px solid #C5DDF7;
        border-radius: 999px;
        padding: 2px 10px;
    }
    .zyro-role-badge {
        font-size: 0.82rem;
        color: #3D4F65;
        background-color: #F1F5F9;
        border: 1px solid #DCE3EC;
        border-radius: 999px;
        padding: 3px 11px;
    }

    /* Hero welcome card with logo */
    .zyro-welcome-card {
        background: linear-gradient(135deg, #FFFFFF 0%, #F0F6FF 100%);
        border: 1px solid #D5E2F2;
        border-left: 5px solid #1D5B9B;
        border-radius: 14px;
        padding: 20px 24px;
        margin-bottom: 16px;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 24px;
        box-shadow: 0 3px 12px rgba(15, 39, 68, 0.05);
    }
    .zyro-welcome-copy {
        flex: 1;
        min-width: 240px;
    }
    .zyro-welcome-logo {
        flex-shrink: 0;
        background: transparent !important;
        border: none;
        box-shadow: none;
        padding: 0;
        display: flex;
        align-items: center;
        justify-content: center;
    }
    .zyro-welcome-logo img {
        max-width: 140px;
        width: 100%;
        height: auto;
        background: transparent !important;
        border-radius: 12px;
        object-fit: contain;
        display: block;
    }
    .zyro-welcome-title {
        font-size: 1.3rem;
        font-weight: 700;
        color: #0F2744;
        margin-bottom: 6px;
    }
    .zyro-welcome-text {
        font-size: 0.94rem;
        color: #3D4F65;
        margin: 0;
        line-height: 1.5;
    }

    /* Chat message cards and bottom chat input */
    div[data-testid="stChatMessage"] {
        background-color: #FFFFFF;
        border: 1px solid #DCE3EC;
        border-radius: 12px;
        padding: 14px 18px;
        color: #162336;
        margin-bottom: 10px;
        box-shadow: 0 1px 3px rgba(15, 39, 68, 0.03);
    }
    div[data-testid="stChatMessage"] p,
    div[data-testid="stChatMessage"] li,
    div[data-testid="stChatMessage"] span {
        color: #162336;
    }

    div[data-testid="stBottom"],
    div[data-testid="stBottom"] > div {
        background-color: #F5F7FA !important;
    }
    div[data-testid="stChatInput"] textarea {
        background-color: #FFFFFF !important;
        color: #162336 !important;
        border: 1px solid #CBD5E1 !important;
        border-radius: 10px !important;
    }

    /* Citation metadata badges and snippet preview */
    .zyro-citation-meta {
        font-size: 0.8rem;
        color: #4A5B70;
        margin-bottom: 6px;
    }
    .zyro-citation-snippet {
        font-size: 0.88rem;
        color: #2A3B4F;
        background-color: #F8FAFC;
        border-left: 3px solid #1D5B9B;
        padding: 10px 12px;
        border-radius: 6px;
        line-height: 1.5;
    }

    /* Subtle response footer */
    .zyro-footer-latency {
        font-size: 0.8rem;
        color: #5C6F84;
        padding-top: 6px;
    }

    /* Calm refusal callout */
    .zyro-refusal-note {
        background-color: #F1F5F9;
        border: 1px solid #CBD5E1;
        border-left: 4px solid #64748B;
        border-radius: 8px;
        padding: 10px 14px;
        font-size: 0.92rem;
        color: #334155;
        margin-top: 4px;
    }

    @media (max-width: 1024px) {
        .block-container {
            padding-left: 1.25rem !important;
            padding-right: 1.25rem !important;
        }
        .zyro-welcome-logo img {
            max-width: 120px;
        }
    }

    @media (max-width: 768px) {
        .block-container {
            padding-top: 1.25rem !important;
            padding-left: 0.85rem !important;
            padding-right: 0.85rem !important;
        }
        .zyro-header {
            padding: 10px 12px;
            gap: 8px;
        }
        .zyro-brand {
            font-size: 0.95rem;
        }
        .zyro-welcome-card {
            flex-direction: column-reverse;
            text-align: center;
            padding: 16px;
            gap: 12px;
        }
        .zyro-welcome-copy {
            min-width: 0;
        }
        .zyro-welcome-logo img {
            max-width: 96px;
        }
        div[data-testid="stChatMessage"] {
            padding: 12px 14px;
        }
    }
</style>
"""


def inject_corporate_styles() -> None:
    """Inject Zyro Dynamics corporate CSS into the Streamlit page."""
    st.markdown(CORPORATE_CSS, unsafe_allow_html=True)
