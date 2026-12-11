"""Citation formatting, extraction, and deduplication utilities."""

from __future__ import annotations

import re
from typing import Iterable

from langchain_core.documents import Document

from backend.schemas import Citation

_WORD_RE = re.compile(r"[a-z0-9]{3,}")
_STOPWORDS = {
    "the", "and", "for", "that", "this", "with", "from", "are", "was",
    "were", "will", "shall", "can", "may", "not", "all", "any", "have",
    "has", "had", "been", "being", "their", "they", "them", "you", "your",
    "our", "zyro", "dynamics", "policy", "policies", "employee", "employees",
    "company", "under", "such", "into", "about", "only", "must", "should",
}


def clean_snippet(text: str, max_chars: int = 320) -> str:
    """Normalize whitespace and return a clean excerpt up to max_chars."""
    normalized = " ".join(text.split()).strip()
    if len(normalized) <= max_chars:
        return normalized
    clipped = normalized[:max_chars].rsplit(" ", 1)[0].strip()
    if not clipped:
        clipped = normalized[:max_chars].strip()
    return f"{clipped}..."


def citation_from_document(
    doc: Document,
    relevance_score: float | None = None,
    max_snippet_chars: int = 320,
) -> Citation:
    """Build a Citation object strictly from verified Document metadata."""
    meta = doc.metadata or {}
    source_file = str(meta.get("source_file") or meta.get("source") or "Unknown document")

    if "page_number" in meta and meta["page_number"] is not None:
        page_number = int(meta["page_number"])
    elif "page" in meta and meta["page"] is not None:
        page_number = int(meta["page"]) + 1
    else:
        page_number = 1

    if page_number < 1:
        page_number = 1

    doc_code = meta.get("document_code")
    doc_version = meta.get("document_version")
    effective_date = meta.get("effective_date")

    return Citation(
        source_file=source_file,
        page_number=page_number,
        snippet=clean_snippet(doc.page_content or "", max_chars=max_snippet_chars),
        document_code=str(doc_code) if doc_code else None,
        document_version=str(doc_version) if doc_version else None,
        effective_date=str(effective_date) if effective_date else None,
        relevance_score=relevance_score,
    )


def deduplicate_citations(citations: Iterable[Citation]) -> list[Citation]:
    """Deduplicate citations by (source_file, page_number), preserving best score/order."""
    by_key: dict[tuple[str, int], Citation] = {}
    order: list[tuple[str, int]] = []

    for cit in citations:
        key = (cit.source_file, cit.page_number)
        if key not in by_key:
            by_key[key] = cit
            order.append(key)
        else:
            existing = by_key[key]
            existing_score = existing.relevance_score if existing.relevance_score is not None else -1.0
            new_score = cit.relevance_score if cit.relevance_score is not None else -1.0
            if new_score > existing_score:
                by_key[key] = cit

    return [by_key[k] for k in order]


def _content_tokens(text: str) -> set[str]:
    return {
        tok
        for tok in _WORD_RE.findall(text.lower())
        if tok not in _STOPWORDS
    }


def select_supporting_citations(
    answer: str,
    retrieved_docs_with_scores: list[tuple[Document, float]],
    max_citations: int = 3,
) -> list[Citation]:
    """Return deduplicated citations that support the generated answer.

    Prioritizes chunks referenced explicitly by filename/code/page or sharing
    meaningful content terms with the answer, and drops distant low-relevance
    bystander documents.
    """
    if not retrieved_docs_with_scores:
        return []

    answer_lower = answer.lower()
    answer_tokens = _content_tokens(answer)
    best_rel = max(score for _, score in retrieved_docs_with_scores)

    scored_citations: list[tuple[float, bool, int, Citation]] = []
    for doc, rel_score in retrieved_docs_with_scores:
        cit = citation_from_document(doc, relevance_score=rel_score)
        chunk_tokens = _content_tokens(doc.page_content or "")
        overlap = len(answer_tokens & chunk_tokens) if answer_tokens and chunk_tokens else 0

        explicit_mention = (
            cit.source_file.lower() in answer_lower
            or (cit.document_code is not None and cit.document_code.lower() in answer_lower)
        )
        support_weight = rel_score + (0.20 if explicit_mention else 0.0) + min(overlap, 5) * 0.04
        scored_citations.append((support_weight, explicit_mention, overlap, cit))

    sorted_items = sorted(scored_citations, key=lambda item: item[0], reverse=True)
    explicit_files = {
        cit.source_file for _, explicit, _, cit in sorted_items if explicit
    }

    filtered: list[Citation] = []
    for _weight, explicit, overlap, cit in sorted_items:
        rel = cit.relevance_score if cit.relevance_score is not None else 0.0
        # If the answer explicitly names source files, prefer those files unless another chunk has very close score + strong overlap
        if explicit_files and cit.source_file not in explicit_files:
            if not (rel >= best_rel - 0.05 and overlap >= 2):
                continue
        if explicit or (rel >= best_rel - 0.12 and (overlap >= 1 or rel >= 0.50)):
            filtered.append(cit)

    if not filtered:
        filtered = [sorted_items[0][3]]

    deduped = deduplicate_citations(filtered)
    return deduped[:max_citations]
