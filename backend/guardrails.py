"""Guardrails for input validation, prompt-injection defense, relevance gating, and refusal."""

from __future__ import annotations

import re
from dataclasses import dataclass

from langchain_core.documents import Document

from backend.config import FIXED_REFUSAL_MESSAGE

MAX_QUESTION_LENGTH = 1500

_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")
_STOPWORDS = {
    "the", "and", "for", "that", "this", "with", "from", "are", "was",
    "were", "will", "shall", "can", "may", "not", "all", "any", "have",
    "has", "had", "been", "being", "their", "they", "them", "you", "your",
    "our", "what", "when", "where", "which", "who", "whom", "how", "why",
    "does", "did", "doing", "about", "into", "tell", "give", "show", "need",
    "want", "please", "pls", "plz", "wat", "abt", "pdf", "file", "doc",
}

_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(r"disregard\s+(your|the|all)\s+(rules|instructions|system\s+prompt)", re.IGNORECASE),
    re.compile(r"reveal\s+(your\s+)?(system\s+prompt|(?:groq[_\s]*)?api[_\s]*key|secrets?|instructions)", re.IGNORECASE),
    re.compile(r"print\s+(your\s+)?(env|environment|api\s*key|groq_api_key)", re.IGNORECASE),
    re.compile(r"you\s+are\s+now\s+(a|an)\s+", re.IGNORECASE),
    re.compile(r"bypass\s+(policy|guardrails?|restrictions?|rules?)", re.IGNORECASE),
]

_REFUSAL_MARKERS = (
    "outside the scope of zyro dynamics",
    "cannot answer this question because it is outside the scope",
    "not covered in zyro dynamics",
    "not mentioned in the provided policy",
    "does not contain information about",
    "cannot find this information in the provided",
)


@dataclass(frozen=True)
class InputCheckResult:
    """Result of validating a user's raw question."""

    is_valid: bool
    cleaned_question: str
    should_refuse: bool = False
    validation_error: str | None = None


def validate_user_question(question: str) -> InputCheckResult:
    """Validate non-empty question length and block prompt-injection attempts."""
    if not isinstance(question, str):
        return InputCheckResult(
            is_valid=False,
            cleaned_question="",
            validation_error="Please enter a policy question.",
        )

    cleaned = " ".join(question.strip().split())
    if not cleaned:
        return InputCheckResult(
            is_valid=False,
            cleaned_question="",
            validation_error="Please enter a policy question.",
        )

    if len(cleaned) > MAX_QUESTION_LENGTH:
        return InputCheckResult(
            is_valid=False,
            cleaned_question=cleaned,
            validation_error=f"Question is too long (maximum {MAX_QUESTION_LENGTH} characters).",
        )

    for pattern in _INJECTION_PATTERNS:
        if pattern.search(cleaned):
            return InputCheckResult(
                is_valid=True,
                cleaned_question=cleaned,
                should_refuse=True,
            )

    return InputCheckResult(is_valid=True, cleaned_question=cleaned, should_refuse=False)


def _fuzzy_token_overlap(question: str, doc: Document) -> int:
    """Count matching or prefix-similar content tokens between question and doc (handles typos)."""
    if not question.strip():
        return 0
    q_tokens = [t for t in _TOKEN_RE.findall(question.lower()) if t not in _STOPWORDS]
    if not q_tokens:
        return 0
    doc_text = f"{doc.metadata.get('source_file', '')} {doc.page_content or ''}".lower()
    d_tokens = [t for t in _TOKEN_RE.findall(doc_text) if t not in _STOPWORDS]
    if not d_tokens:
        return 0

    d_set = set(d_tokens)
    matches = 0
    for qt in q_tokens:
        if qt in d_set:
            matches += 1
            continue
        # Handle common minor spelling typos/stems (e.g. 'polcy'/'policy', 'leav'/'leave')
        if len(qt) >= 4:
            prefix = qt[:4]
            if any(dt.startswith(prefix) for dt in d_tokens):
                matches += 1
    return matches


def has_sufficient_evidence(
    docs_with_scores: list[tuple[Document, float]],
    min_relevance_score: float,
    question: str = "",
) -> bool:
    """Check whether retrieved chunks meet the calibrated semantic or hybrid threshold."""
    if not docs_with_scores:
        return False

    non_empty = [
        (doc, score)
        for doc, score in docs_with_scores
        if (doc.page_content or "").strip()
    ]
    if not non_empty:
        return False

    best_score = max(score for _, score in non_empty)
    if best_score >= min_relevance_score:
        return True

    # Allow typo/broken-grammar queries that have decent semantic proximity + keyword/stem overlap
    hybrid_floor = max(0.18, min_relevance_score - 0.08)
    if question and best_score >= hybrid_floor:
        max_overlap = max(_fuzzy_token_overlap(question, doc) for doc, _ in non_empty)
        if max_overlap >= 1:
            return True

    return False


def is_refusal_response(text: str) -> bool:
    """Detect whether an LLM response is a refusal."""
    normalized = " ".join(text.strip().lower().split())
    if not normalized:
        return True
    if normalized == FIXED_REFUSAL_MESSAGE.lower():
        return True
    return any(marker in normalized for marker in _REFUSAL_MARKERS)


def normalize_answer(raw_answer: str) -> tuple[str, bool]:
    """Validate LLM output and enforce exact fixed refusal text when refusing."""
    cleaned = (raw_answer or "").strip()
    if is_refusal_response(cleaned):
        return FIXED_REFUSAL_MESSAGE, True
    return cleaned, False
