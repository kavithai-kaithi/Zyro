"""Centralized configuration management for Zyro Dynamics HR Help Desk."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent

FIXED_REFUSAL_MESSAGE = (
    "I cannot answer this question because it is outside the scope of "
    "Zyro Dynamics Pvt. Ltd.'s HR policy documents."
)


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _resolve_path(raw_path: str, base_dir: Path) -> Path:
    path = Path(raw_path)
    if path.is_absolute():
        return path
    return (base_dir / path).resolve()


@dataclass(frozen=True)
class Settings:
    """Application settings loaded from environment variables."""

    project_root: Path
    groq_api_key: str
    langchain_tracing_v2: bool
    langchain_api_key: str
    langchain_project: str
    database_url: str
    policies_dir: Path
    faiss_index_dir: Path
    embedding_model: str
    llm_model: str
    llm_temperature: float
    chunk_size: int
    chunk_overlap: int
    retrieval_k: int
    retrieval_fetch_k: int
    retrieval_lambda_mult: float
    min_relevance_score: float
    app_mode: str
    auth_enabled: bool
    admin_password_hash: str
    refusal_message: str = FIXED_REFUSAL_MESSAGE

    def validate(self) -> None:
        """Validate numeric and structural configuration invariants."""
        if self.chunk_size <= 0:
            raise ValueError("CHUNK_SIZE must be positive.")
        if self.chunk_overlap < 0 or self.chunk_overlap >= self.chunk_size:
            raise ValueError("CHUNK_OVERLAP must be >= 0 and < CHUNK_SIZE.")
        if self.retrieval_k <= 0:
            raise ValueError("RETRIEVAL_K must be positive.")
        if self.retrieval_fetch_k < self.retrieval_k:
            raise ValueError("RETRIEVAL_FETCH_K must be >= RETRIEVAL_K.")
        if not 0.0 <= self.retrieval_lambda_mult <= 1.0:
            raise ValueError("RETRIEVAL_LAMBDA_MULT must be between 0.0 and 1.0.")
        if not 0.0 <= self.min_relevance_score <= 1.0:
            raise ValueError("MIN_RELEVANCE_SCORE must be between 0.0 and 1.0.")

    @property
    def has_groq_api_key(self) -> bool:
        """Return True when a non-placeholder Groq API key is configured."""
        key = self.groq_api_key.strip()
        return bool(key) and key != "replace_with_your_key"


def get_settings(env_file: Path | str | None = None, reload_env: bool = False) -> Settings:
    """Load and validate application settings from environment variables."""
    if env_file is not None:
        load_dotenv(dotenv_path=env_file, override=reload_env)
    else:
        default_env = PROJECT_ROOT / ".env"
        if default_env.exists():
            load_dotenv(dotenv_path=default_env, override=reload_env)

    settings = Settings(
        project_root=PROJECT_ROOT,
        groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
        langchain_tracing_v2=_parse_bool(os.getenv("LANGCHAIN_TRACING_V2"), False),
        langchain_api_key=os.getenv("LANGCHAIN_API_KEY", "").strip(),
        langchain_project=os.getenv("LANGCHAIN_PROJECT", "zyro-hr-helpdesk").strip(),
        database_url=os.getenv("DATABASE_URL", "sqlite:///./data/hr_assistant.db").strip(),
        policies_dir=_resolve_path(os.getenv("POLICIES_DIR", "data/policies"), PROJECT_ROOT),
        faiss_index_dir=_resolve_path(os.getenv("FAISS_INDEX_DIR", "data/index"), PROJECT_ROOT),
        embedding_model=os.getenv(
            "EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
        ).strip(),
        llm_model=os.getenv("LLM_MODEL", "openai/gpt-oss-120b").strip(),
        llm_temperature=float(os.getenv("LLM_TEMPERATURE", "0")),
        chunk_size=int(os.getenv("CHUNK_SIZE", "800")),
        chunk_overlap=int(os.getenv("CHUNK_OVERLAP", "150")),
        retrieval_k=int(os.getenv("RETRIEVAL_K", "4")),
        retrieval_fetch_k=int(os.getenv("RETRIEVAL_FETCH_K", "12")),
        retrieval_lambda_mult=float(os.getenv("RETRIEVAL_LAMBDA_MULT", "0.6")),
        min_relevance_score=float(os.getenv("MIN_RELEVANCE_SCORE", "0.35")),
        app_mode=os.getenv("APP_MODE", "local_demo").strip(),
        auth_enabled=_parse_bool(os.getenv("AUTH_ENABLED"), False),
        admin_password_hash=os.getenv("ADMIN_PASSWORD_HASH", "").strip(),
        refusal_message=FIXED_REFUSAL_MESSAGE,
    )
    settings.validate()
    return settings
