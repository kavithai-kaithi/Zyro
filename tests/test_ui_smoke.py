"""Headless Streamlit AppTest smoke tests for the Zyro Dynamics HR Help Desk UI."""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

from ui.components import format_chat_for_export


def test_format_chat_for_export_includes_roles_and_citations() -> None:
    exported = format_chat_for_export(
        [
            {"role": "user", "content": "How many leave days?"},
            {
                "role": "assistant",
                "content": "18 days of annual leave.",
                "citations": [{"source_file": "02_Leave_Policy.pdf", "page_number": 1}],
            },
        ]
    )
    assert "USER:" in exported
    assert "ASSISTANT:" in exported
    assert "02_Leave_Policy.pdf (Page 1)" in exported


def test_streamlit_app_renders_welcome_and_sidebar_without_errors(
    monkeypatch,
    tmp_path,
) -> None:
    policies_dir = tmp_path / "policies"
    index_dir = tmp_path / "index"
    db_path = tmp_path / "ui_smoke.db"
    policies_dir.mkdir()
    index_dir.mkdir()

    monkeypatch.setenv("POLICIES_DIR", str(policies_dir))
    monkeypatch.setenv("FAISS_INDEX_DIR", str(index_dir))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("AUTH_ENABLED", "false")
    monkeypatch.setenv("APP_MODE", "local_demo")

    app_path = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=20)
    at.run()

    assert not at.exception
    assert any("No policy knowledge base is currently indexed" in w.value for w in at.warning)
    assert any(b.label == "+ New chat" for b in at.sidebar.button)
    assert not any("HR Admin" in b.label for b in at.sidebar.button)
