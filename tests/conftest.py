"""Shared pytest fixtures, synthetic PDF builder, and deterministic test doubles."""

from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path
from typing import Iterable

import pytest
from langchain_core.embeddings import Embeddings
from langchain_core.messages import AIMessage

from backend.config import FIXED_REFUSAL_MESSAGE, Settings


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_synthetic_pdf(target_path: Path, pages_text: list[str]) -> Path:
    """Create a valid multi-page PDF file readable by PyPDFLoader."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    objects: list[bytes] = []

    num_pages = len(pages_text)
    # 1: Catalog, 2: Pages, 3: Font, then for each page: Page obj + Content obj
    page_obj_ids = [4 + i * 2 for i in range(num_pages)]
    kids_refs = " ".join(f"{pid} 0 R" for pid in page_obj_ids)

    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids_refs}] /Count {num_pages} >>".encode("ascii"))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    for i, page_text in enumerate(pages_text):
        page_id = 4 + i * 2
        content_id = page_id + 1
        lines = [line.strip() for line in page_text.splitlines() if line.strip()]
        stream_ops = ["BT", "/F1 11 Tf", "50 750 Td", "14 TL"]
        for idx, line in enumerate(lines):
            escaped = _pdf_escape(line)
            if idx == 0:
                stream_ops.append(f"({escaped}) Tj")
            else:
                stream_ops.append(f"T* ({escaped}) Tj")
        stream_ops.append("ET")
        stream_bytes = "\n".join(stream_ops).encode("latin-1", errors="replace")

        page_dict = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode("ascii")
        content_dict = (
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream"
        )
        objects.append(page_dict)
        objects.append(content_dict)

    buf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for obj_num, obj_bytes in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{obj_num} 0 obj\n".encode("ascii"))
        buf.extend(obj_bytes)
        buf.extend(b"\nendobj\n")

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for offset in offsets:
        buf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))

    buf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    target_path.write_bytes(bytes(buf))
    return target_path


class DeterministicHashEmbeddings(Embeddings):
    """Lightweight unit-normalized bag-of-words embeddings for fast deterministic tests."""

    DIM = 128
    _TOKEN_RE = re.compile(r"[a-z0-9]{2,}")

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.DIM
        tokens = self._TOKEN_RE.findall(text.lower())
        if not tokens:
            vec[0] = 1.0
            return vec

        for tok in tokens:
            digest = hashlib.sha256(tok.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:2], "big") % self.DIM
            sign = 1.0 if digest[2] % 2 == 0 else -1.0
            vec[idx] += sign

        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0.0:
            vec[0] = 1.0
            return vec
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


class FakeGroundedLLM:
    """Deterministic test LLM that echoes grounded facts or simulates failures."""

    def __init__(self, response_text: str | None = None, raise_exc: Exception | None = None) -> None:
        self.response_text = response_text
        self.raise_exc = raise_exc
        self.calls: list[list] = []

    def invoke(self, messages: list) -> AIMessage:
        self.calls.append(messages)
        if self.raise_exc is not None:
            raise self.raise_exc
        if self.response_text is not None:
            return AIMessage(content=self.response_text)

        human_msg = messages[-1].content
        if "Employee Question:" in human_msg:
            question_part = human_msg.split("Employee Question:", 1)[1].lower()
        else:
            question_part = human_msg.lower()

        if "leave" in question_part:
            return AIMessage(
                content="Full-time employees receive 18 days of annual earned leave per calendar year (Leave_Policy.pdf, Page 1)."
            )
        if "work-from-home" in question_part or "wfh" in question_part:
            return AIMessage(
                content="Eligible employees may work from home up to 2 days per week with manager approval (WFH_Policy.pdf, Page 1)."
            )
        if "stipend" in question_part or "equipment" in question_part:
            return AIMessage(
                content="Remote employees receive a one-time home-office equipment stipend of $500 (11_Remote_Equipment_Policy.pdf, Page 1)."
            )
        return AIMessage(content=FIXED_REFUSAL_MESSAGE)


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    """Provide isolated Settings pointing to temporary directories and SQLite DB."""
    policies_dir = tmp_path / "data" / "policies"
    index_dir = tmp_path / "data" / "index"
    db_path = tmp_path / "data" / "test_hr.db"
    policies_dir.mkdir(parents=True, exist_ok=True)
    index_dir.mkdir(parents=True, exist_ok=True)

    return Settings(
        project_root=tmp_path,
        groq_api_key="test-key-not-real",
        langchain_tracing_v2=False,
        langchain_api_key="",
        langchain_project="zyro-hr-test",
        database_url=f"sqlite:///{db_path}",
        policies_dir=policies_dir,
        faiss_index_dir=index_dir,
        embedding_model="sentence-transformers/all-MiniLM-L6-v2",
        llm_model="openai/gpt-oss-120b",
        llm_temperature=0.0,
        chunk_size=800,
        chunk_overlap=150,
        retrieval_k=4,
        retrieval_fetch_k=12,
        retrieval_lambda_mult=0.6,
        min_relevance_score=0.20,
        app_mode="local_demo",
        auth_enabled=False,
        admin_password_hash="",
    )


@pytest.fixture
def populated_policies_dir(test_settings: Settings) -> Path:
    """Populate temporary policies directory with synthetic Zyro HR PDFs."""
    write_synthetic_pdf(
        test_settings.policies_dir / "Leave_Policy.pdf",
        [
            (
                "ZDL-HR-001 Version 1.2 Effective Date: 2025-01-01\n"
                "Zyro Dynamics Annual Leave Policy.\n"
                "Full-time employees accrue 18 days of earned annual leave per calendar year.\n"
                "Unused annual leave up to 10 days may be carried forward to the next year."
            ),
            (
                "Sick Leave and Casual Leave.\n"
                "Employees are granted 8 days of sick leave and 6 days of casual leave annually."
            ),
        ],
    )
    write_synthetic_pdf(
        test_settings.policies_dir / "WFH_Policy.pdf",
        [
            (
                "ZDL-HR-002 Version 2.0 Effective Date: 2025-02-01\n"
                "Zyro Dynamics Work From Home (WFH) Policy.\n"
                "Eligible employees who have completed probation may work from home up to 2 days per week "
                "with prior reporting manager approval."
            ),
        ],
    )
    return test_settings.policies_dir
