# Proposal

## Why

Currently, the local RAG assistant can only be queried through the terminal CLI (`query.py`), which limits adoption for non-technical users who work inside Microsoft Teams. Adding a full Microsoft Teams Bot interface on top of the existing local RAG pipeline enables both 1-on-1 direct chats and channel `@mention` Q&A while keeping document indexing and LLM inference 100% local.

## What Changes

- Extract the core vector-store retrieval and grounded LLM prompt logic from `query.py` into a reusable `rag_engine.py` module, keeping `query.py` CLI behavior unchanged.
- Add a FastAPI-based Microsoft Teams Bot service (`teams_bot.py`) powered by the Microsoft Bot Framework (`botbuilder-core`) exposing `POST /api/messages` and `GET /health`.
- Support both local development mode (unauthenticated, compatible with Bot Framework Emulator and local HTTP testing when `MICROSOFT_APP_ID`/`MICROSOFT_APP_PASSWORD` are unset) and production Azure Bot Service mode (authenticated via environment variables).
- Strip bot `@mention` markup from channel messages, execute blocking RAG retrieval/LLM calls in a worker thread so the async web server does not block, and return grounded answers (plus retrieved source references) back to Teams.
- Add `.env.example` documenting optional Teams Bot and local AI endpoint variables (while keeping `.env` ignored by git) and add required runtime packages to `requirements.txt`.

## Capabilities

### New Capabilities
- `teams-bot`: Microsoft Teams Bot Framework messaging endpoint (`/api/messages`), health check (`/health`), member-added welcome message, channel mention stripping, grounded RAG Q&A responses, and environment-based credential configuration.

### Modified Capabilities
<!-- Existing rag-pipeline CLI behavior is preserved without spec-level requirement changes. -->

## Impact

- **Code:** Adds `rag_engine.py`, `teams_bot.py`, and `.env.example`; refactors `query.py` to call `rag_engine.py`.
- **Dependencies:** Updates `requirements.txt` with `fastapi`, `uvicorn`, `botbuilder-core`, and `python-dotenv` (explicitly tracked in `tasks.md` per project guardrails).
- **Data & Existing Workflows:** `ingest.py` and the `./chroma_db` schema remain untouched; existing CLI usage (`python query.py`) continues to work identically.
