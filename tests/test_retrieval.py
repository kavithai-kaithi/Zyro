"""Tests for RAG single-retrieval execution, refusal behavior, and API error handling."""

from __future__ import annotations

from pathlib import Path

from backend.config import FIXED_REFUSAL_MESSAGE, Settings
from backend.ingestion import build_vector_index
from backend.rag_engine import RAGEngine
from tests.conftest import DeterministicHashEmbeddings, FakeGroundedLLM


def test_rag_engine_answers_in_scope_question_with_citations(
    test_settings: Settings,
    populated_policies_dir: Path,
) -> None:
    embedder = DeterministicHashEmbeddings()
    build_vector_index(test_settings, embeddings=embedder)

    llm = FakeGroundedLLM()
    engine = RAGEngine(settings=test_settings, embeddings=embedder, llm=llm)

    result = engine.ask("How many days of annual earned leave do employees receive?")
    assert result.ok
    assert not result.is_refusal
    assert "18 days" in result.answer
    assert len(result.citations) >= 1
    assert result.citations[0].source_file == "Leave_Policy.pdf"
    assert result.citations[0].page_number == 1
    assert len(llm.calls) == 1


def test_rag_engine_refuses_out_of_scope_without_calling_llm(
    test_settings: Settings,
    populated_policies_dir: Path,
) -> None:
    embedder = DeterministicHashEmbeddings()
    build_vector_index(test_settings, embeddings=embedder)

    llm = FakeGroundedLLM()
    engine = RAGEngine(settings=test_settings, embeddings=embedder, llm=llm)

    result = engine.ask("What is the weather forecast in Tokyo tomorrow?")
    assert result.ok
    assert result.is_refusal
    assert result.answer == FIXED_REFUSAL_MESSAGE
    assert result.citations == []
    assert len(llm.calls) == 0


def test_rag_engine_handles_missing_api_key_safely(
    test_settings: Settings,
    populated_policies_dir: Path,
) -> None:
    embedder = DeterministicHashEmbeddings()
    build_vector_index(test_settings, embeddings=embedder)

    no_key_settings = Settings(**{**test_settings.__dict__, "groq_api_key": ""})
    engine = RAGEngine(settings=no_key_settings, embeddings=embedder, llm=None)

    result = engine.ask("How many days of annual earned leave do employees receive?")
    assert not result.ok
    assert result.error_code == "MISSING_API_KEY"
    assert result.answer == ""


def test_rag_engine_handles_llm_timeout_safely(
    test_settings: Settings,
    populated_policies_dir: Path,
) -> None:
    embedder = DeterministicHashEmbeddings()
    build_vector_index(test_settings, embeddings=embedder)

    failing_llm = FakeGroundedLLM(raise_exc=TimeoutError("Request timed out"))
    engine = RAGEngine(settings=test_settings, embeddings=embedder, llm=failing_llm)

    result = engine.ask("How many days of annual earned leave do employees receive?")
    assert not result.ok
    assert result.error_code == "LLM_TIMEOUT"
    assert result.answer == ""
