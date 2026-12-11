"""CLI script to inspect approved HR policy PDFs and verify text extraction quality."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.config import get_settings
from backend.ingestion import discover_pdfs, load_and_validate_pdf, split_documents


def main() -> int:
    settings = get_settings()
    pdfs = discover_pdfs(settings.policies_dir)
    if not pdfs:
        print(f"No PDF files found in: {settings.policies_dir}")
        print("Place your approved Zyro Dynamics HR policy PDFs there and re-run.")
        return 1

    print(f"Found {len(pdfs)} PDF(s) in {settings.policies_dir}:\n")
    total_pages = 0
    total_chunks = 0
    has_failures = False

    for pdf_path in pdfs:
        pages, status = load_and_validate_pdf(pdf_path)
        chunks = (
            split_documents(pages, settings.chunk_size, settings.chunk_overlap)
            if pages
            else []
        )
        total_pages += status.page_count
        total_chunks += len(chunks)
        if status.status != "active":
            has_failures = True

        print(
            f"- {status.source_file} | status={status.status} | "
            f"pages={status.page_count} | chunks={len(chunks)} | "
            f"code={status.document_code or '-'} | ver={status.document_version or '-'}"
        )
        if status.empty_pages:
            print(f"    Warning: empty pages = {status.empty_pages}")
        if status.suspected_scanned_pages:
            print(f"    Warning: low-text/scanned pages = {status.suspected_scanned_pages}")
        if status.error_message:
            print(f"    Error: {status.error_message}")

    print(f"\nSummary: {len(pdfs)} PDFs, {total_pages} pages, {total_chunks} chunks.")
    return 1 if has_failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
