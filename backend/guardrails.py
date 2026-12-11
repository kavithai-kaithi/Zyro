"""Guardrails for input validation, prompt-injection defense, relevance gating, and refusal."""

from __future__ import annotations

import re
from dataclasses import dataclass

from langchain_core.documents import Document

from backend.config import FIXED_REFUSAL_MESSAGE

MAX_QUESTION_LENGTH = 1500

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


def has_sufficient_evidence(
    docs_with_scores: list[tuple[Document, float]],
    min_relevance_score: float,
) -> bool:
    """Check whether retrieved chunks meet the calibrated relevance threshold."""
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
    return best_score >= min_relevance_score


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
