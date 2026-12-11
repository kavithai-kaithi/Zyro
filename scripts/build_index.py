"""CLI script to build and validate the local FAISS policy vector index."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.config import get_settings
from backend.db import create_db_engine, create_session_factory, init_db, session_scope
from backend.ingestion import IngestionError, build_vector_index
from backend.repositories import PolicyRepository


def main() -> int:
    parser = argparse.ArgumentParser(description="Build and activate FAISS policy index.")
    parser.add_argument(
        "--no-db",
        action="store_true",
        help="Skip database sync (useful during container build before DB is reachable).",
    )
    args = parser.parse_args()

    settings = get_settings()
    print(f"Policies directory : {settings.policies_dir}")
    print(f"FAISS index dir    : {settings.faiss_index_dir}")
    print(f"Embedding model    : {settings.embedding_model}")
    print(f"Chunk size/overlap : {settings.chunk_size} / {settings.chunk_overlap}")

    session_factory = None
    if not args.no_db:
        engine = create_db_engine(settings.database_url)
        init_db(engine)
        session_factory = create_session_factory(engine)

    try:
        manifest = build_vector_index(settings)
    except IngestionError as exc:
        print(f"\n[ERROR] Index build failed: {exc}")
        if session_factory is not None:
            with session_scope(session_factory) as session:
                PolicyRepository.record_failed_build(session, "failed_cli", str(exc))
        return 1

    if session_factory is not None:
        with session_scope(session_factory) as session:
            PolicyRepository.sync_manifest(session, manifest)

    print("\nIndex built and activated successfully!")
    print(f"  Version        : {manifest.index_version}")
    print(f"  Documents      : {manifest.document_count}")
    print(f"  Total pages    : {manifest.page_count}")
    print(f"  Total chunks   : {manifest.chunk_count}")

    failed = [d for d in manifest.documents if d.status != "active"]
    if failed:
        print("\nFiles with issues:")
        for doc in failed:
            print(f"  - {doc.source_file}: {doc.status} ({doc.error_message})")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
