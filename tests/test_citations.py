"""Tests for citation extraction, formatting, and deduplication."""

from __future__ import annotations

from langchain_core.documents import Document

from backend.citations import (
    citation_from_document,
    deduplicate_citations,
    select_supporting_citations,
)


def test_citation_from_document_uses_verified_metadata_only() -> None:
    doc = Document(
        page_content="Employees accrue 18 days of annual earned leave per year.",
        metadata={
            "source_file": "Leave_Policy.pdf",
            "page": 0,
            "page_number": 1,
            "document_code": "ZDL-HR-001",
        },
    )
    cit = citation_from_document(doc, relevance_score=0.82)
    assert cit.source_file == "Leave_Policy.pdf"
    assert cit.page_number == 1
    assert cit.document_code == "ZDL-HR-001"
    assert cit.document_version is None
    assert "18 days" in cit.snippet


def test_deduplicate_citations_keeps_highest_scored_chunk_per_page() -> None:
    doc_low = Document(
        page_content="General leave overview.",
        metadata={"source_file": "Leave_Policy.pdf", "page_number": 1},
    )
    doc_high = Document(
        page_content="Specific earned leave entitlement is 18 days.",
        metadata={"source_file": "Leave_Policy.pdf", "page_number": 1},
    )
    c1 = citation_from_document(doc_low, relevance_score=0.41)
    c2 = citation_from_document(doc_high, relevance_score=0.79)
    deduped = deduplicate_citations([c1, c2])
    assert len(deduped) == 1
    assert "18 days" in deduped[0].snippet


def test_select_supporting_citations_prefers_answer_supporting_chunks() -> None:
    leave_doc = Document(
        page_content="Full-time employees accrue 18 days of earned annual leave per year.",
        metadata={"source_file": "Leave_Policy.pdf", "page_number": 1},
    )
    travel_doc = Document(
        page_content="Domestic air travel requires economy class booking.",
        metadata={"source_file": "Travel_Policy.pdf", "page_number": 3},
    )
    citations = select_supporting_citations(
        answer="Full-time employees receive 18 days of annual earned leave (Leave_Policy.pdf, p. 1).",
        retrieved_docs_with_scores=[(leave_doc, 0.72), (travel_doc, 0.25)],
    )
    assert len(citations) == 1
    assert citations[0].source_file == "Leave_Policy.pdf"
    assert citations[0].page_number == 1


def test_select_supporting_citations_excludes_unrelated_bystander_docs() -> None:
    perf_doc = Document(
        page_content="Performance reviews are conducted semi-annually in April and October.",
        metadata={"source_file": "05_Performance_Review_Policy.pdf", "page_number": 1, "document_code": "ZDL-HR-005"},
    )
    posh_doc = Document(
        page_content="POSH complaints are reviewed by the Internal Complaints Committee.",
        metadata={"source_file": "08_Prevention_of_Sexual_Harassment_Policy.pdf", "page_number": 2, "document_code": "ZDL-HR-007"},
    )
    citations = select_supporting_citations(
        answer="Performance reviews are conducted semi-annually (05_Performance_Review_Policy.pdf, ZDL-HR-005, p. 1).",
        retrieved_docs_with_scores=[(perf_doc, 0.58), (posh_doc, 0.42)],
    )
    assert [c.source_file for c in citations] == ["05_Performance_Review_Policy.pdf"]
