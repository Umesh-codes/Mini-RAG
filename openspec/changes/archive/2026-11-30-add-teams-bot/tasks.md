# Tasks

## 1. Dependencies & Environment Configuration

- [x] 1.1 Update `requirements.txt` to include `fastapi`, `uvicorn`, `botbuilder-core`, and `python-dotenv`, install into `.venv`, and verify `fastapi` and `botbuilder.core` import cleanly with `.venv/bin/python3`
- [x] 1.2 Create `.env.example` with placeholder keys (`MICROSOFT_APP_ID`, `MICROSOFT_APP_PASSWORD`, `MICROSOFT_APP_TENANT_ID`, `LOCAL_AI_BASE_URL`, `BOT_HOST`, `BOT_PORT`) and verify `git status` confirms `.env` remains ignored

## 2. Shared RAG Engine Extraction (`rag_engine.py` & `query.py`)

- [x] 2.1 Create `rag_engine.py` with endpoint auto-discovery, `./chroma_db` loading, typed unavailability/inference errors, and `answer_question(question)` returning answer text and unique source metadata, and verify unit tests for missing store and refusal vs. cited source formatting pass
- [x] 2.2 Refactor `query.py` to call `rag_engine.py` while preserving single-shot and interactive CLI behavior, and verify `python3 -m py_compile query.py` and a live CLI query against `./chroma_db` succeed

## 3. Microsoft Teams Bot Service (`teams_bot.py`)

- [x] 3.1 Implement the Bot Framework `ActivityHandler` in `teams_bot.py` with welcome greetings on `conversationUpdate`, `@mention` stripping, empty-input guidance, typing indicators, threadpool RAG execution, source citations, and graceful unavailability replies, verified with unit tests covering each handler path
- [x] 3.2 Implement the FastAPI server in `teams_bot.py` exposing `GET /health` and `POST /api/messages` via `BotFrameworkAdapter` with dual-mode `.env` credentials, verified with FastAPI `TestClient` tests covering `/health`, local unauthenticated message turns, HTTP 401 on unauthorized requests when credentials are set, and HTTP 400 on malformed JSON

## 4. End-to-End Integration & Documentation

- [x] 4.1 Update `README.md` with setup, `.env` credential configuration, Bot Framework Emulator / `curl` local testing, and Azure Bot Service connection notes, and verify the documented `uvicorn` startup command boots cleanly
- [x] 4.2 Verify end-to-end integration by running the full test suite and sending live in-corpus and out-of-corpus Bot Framework Activity requests against the running server connected to `./chroma_db` and the local AI server

## Workflow follow-up

- Review all 4 OpenSpec artifacts (`proposal.md`, `specs/teams-bot/spec.md`, `design.md`, `tasks.md`) and run `apply` when ready to implement.
- Archive the change with `openspec archive add-teams-bot` after implementation and verification are complete.
