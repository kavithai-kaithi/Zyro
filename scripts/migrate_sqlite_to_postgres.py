"""Initialize PostgreSQL tables and migrate existing local SQLite rows safely."""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import func, select

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.config import get_settings
from backend.db import create_db_engine, create_session_factory, init_db, session_scope
from backend.models import (
    CitationRecord,
    Conversation,
    Feedback,
    IndexBuild,
    Message,
    PolicyDocument,
    User,
)

MODEL_ORDER = [
    User,
    Conversation,
    Message,
    CitationRecord,
    Feedback,
    PolicyDocument,
    IndexBuild,
]


def _clone_row(model_cls, row):
    data = {col.name: getattr(row, col.name) for col in model_cls.__table__.columns}
    return model_cls(**data)


def main() -> int:
    settings = get_settings(reload_env=True)
    if not settings.database_url.startswith("postgresql"):
        print(f"DATABASE_URL is not PostgreSQL: {settings.database_url}")
        return 1

    pg_engine = create_db_engine(settings.database_url)
    init_db(pg_engine)
    pg_factory = create_session_factory(pg_engine)

    sqlite_path = PROJECT_ROOT / "data" / "hr_assistant.db"
    if not sqlite_path.exists():
        print("PostgreSQL schema initialized (no local SQLite file to migrate).")
        return 0

    sqlite_engine = create_db_engine(f"sqlite:///{sqlite_path}")
    sqlite_factory = create_session_factory(sqlite_engine)

    with session_scope(pg_factory) as pg_session:
        existing_users = pg_session.scalar(select(func.count(User.id))) or 0
        existing_policies = pg_session.scalar(select(func.count(PolicyDocument.id))) or 0
        if existing_users > 0 or existing_policies > 0:
            print("PostgreSQL already contains data; skipping duplicate migration.")
        else:
            with session_scope(sqlite_factory) as sq_session:
                for model_cls in MODEL_ORDER:
                    rows = list(sq_session.scalars(select(model_cls)).all())
                    for row in rows:
                        pg_session.add(_clone_row(model_cls, row))
                    print(f"Migrated {len(rows)} row(s) -> {model_cls.__tablename__}")

    with session_scope(pg_factory) as pg_session:
        print("\nPostgreSQL table counts:")
        for model_cls in MODEL_ORDER:
            count = pg_session.scalar(select(func.count(model_cls.id))) or 0
            print(f"  - {model_cls.__tablename__}: {count}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
