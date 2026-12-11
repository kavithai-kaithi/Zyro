# Zyro Dynamics HR Help Desk Chatbot

An internal, policy-grounded HR policy assistant built with Streamlit, LangChain, FAISS, HuggingFace `all-MiniLM-L6-v2`, Groq `ChatGroq`, and SQLAlchemy.

## Project Structure

- `app.py`: Streamlit chat and HR admin interface
- `backend/config.py`: Centralized `.env` configuration and fixed refusal message
- `backend/ingestion.py`: PDF validation, page extraction, chunking, and atomic versioned FAISS index builds
- `backend/rag_engine.py`: Single-retrieval MMR search, relevance gating, and grounded answer generation
- `backend/guardrails.py`: Input validation, prompt-injection defense, and refusal normalization
- `backend/citations.py`: Metadata-verified citation extraction and deduplication
- `backend/db.py`, `backend/models.py`, `backend/repositories.py`: SQLAlchemy schema and user-isolated persistence
- `backend/auth.py`, `backend/services.py`: Authentication, RBAC checks, and service orchestration
- `ui/`: Corporate theme CSS and reusable Streamlit UI components
- `scripts/check_policies.py`: Validate approved policy PDFs before indexing
- `scripts/build_index.py`: Build and activate the local FAISS index

## Setup

1. Create and activate the virtual environment:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and set `GROQ_API_KEY`:
   ```powershell
   Copy-Item .env.example .env
   ```
3. Place the approved Zyro Dynamics HR policy PDFs in `data/policies/`.
4. Validate PDF extraction and build the vector index:
   ```powershell
   .\.venv\Scripts\python.exe scripts\check_policies.py
   .\.venv\Scripts\python.exe scripts\build_index.py
   ```
5. Run automated tests:
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```
6. Launch the Streamlit application:
   ```powershell
   .\.venv\Scripts\streamlit.exe run app.py
   ```
