# Design

## Context

See [proposal.md](./proposal.md) for motivation. Currently, `query.py` mixes CLI I/O (`sys.argv`, `input()`, `sys.exit(1)`) with ChromaDB initialization, similarity retrieval, and `ChatOpenAI` invocation. The active virtual environment (`.venv`) runs Python 3.9.6 and already includes `uvicorn`, `httpx`, `pydantic`, and `python-dotenv` as transitive dependencies, while `fastapi` and `botbuilder-core` are not yet installed. `GUARDRAILS.md` / `GEMINI.md` require OpenSpec tracking for new dependencies and prohibit committing `.env` or secrets.

## Goals / Non-Goals

**Goals:**
- Decouple RAG retrieval and generation from CLI I/O so both `query.py` and the Teams bot share one implementation with zero duplicated logic.
- Provide a standard Microsoft Bot Framework HTTP endpoint (`POST /api/messages`) compatible with both local unauthenticated testing (Bot Framework Emulator / HTTP tests) and Azure Bot Service production credentials.
- Keep the ASGI server responsive when local LLM inference takes several seconds.
- Preserve Python 3.9+ compatibility in code (avoiding Python 3.10-only union syntax `X | Y` unless `from __future__ import annotations` or `typing.Optional` is used) while remaining forward-compatible with Python 3.10+.

**Non-Goals:**
- Multi-turn conversational memory in the LLM prompt (each Teams message is answered independently from retrieved context, matching `rag-pipeline`).
- Adaptive Card authoring or interactive feedback buttons (plain Markdown text with source attribution works cleanly in both Teams and Bot Framework Emulator).
- Automated Azure Bot Service provisioning, Dockerization, or public tunneling (`ngrok` / Dev Tunnel setup is documented, not automated).
- Changes to `ingest.py` or `./chroma_db` schema.

## Decisions

### 1. Extract Shared `rag_engine.py` Module
- **Choice:** Move `get_endpoint_config`, `get_vector_store`, `format_context`, prompt constants, and a structured `answer_question(question: str) -> RagResult` function into `rag_engine.py`, raising typed exceptions (e.g., `VectorStoreUnavailableError`, `RagInferenceError`) instead of calling `sys.exit(1)`. Update `query.py` to wrap `rag_engine.py` for CLI error messages and loop handling.
- **Alternative Considered:** Importing functions directly from `query.py` inside `teams_bot.py`. Rejected because `query.py` currently calls `sys.exit(1)` on missing `./chroma_db` or empty store, which would terminate the web server process on a request.

### 2. FastAPI + `botbuilder-core` (`BotFrameworkAdapter`)
- **Choice:** Use FastAPI served by `uvicorn` together with `botbuilder.core.BotFrameworkAdapter`, `BotFrameworkAdapterSettings`, and `ActivityHandler`. On `POST /api/messages`, parse the incoming JSON into `Activity().deserialize(body)`, pass `Authorization` header and `bot.on_turn` to `adapter.process_activity`, and map `InvokeResponse` or authentication failures (`PermissionError` / unauthorized) to the appropriate HTTP status (`400`, `401`, `200`/`201`).
- **Alternative Considered:** `aiohttp` with `botbuilder-integration-aiohttp` or building a Teams Outgoing Webhook. FastAPI was chosen over `aiohttp` because `uvicorn` and `pydantic` are already in `.venv`, `/health` and automated testing via FastAPI `TestClient` are cleaner, and `botbuilder-core` works directly with any async web framework. Outgoing Webhook was rejected because it only supports channel `@mentions` and not 1-on-1 DMs.

### 3. Non-Blocking Execution & Typing Indicator
- **Choice:** Initialize or lazily acquire the RAG configuration/vector store and run synchronous LangChain calls (`similarity_search` + `chain.invoke`) inside `starlette.concurrency.run_in_threadpool` (or `asyncio.to_thread`). Send a `"typing"` activity before invoking the RAG pipeline when running in Bot Framework turns so Teams users see immediate feedback while local inference runs.
- **Alternative Considered:** Calling LangChain synchronously inside an `async def` FastAPI handler. Rejected because synchronous network calls to LM Studio would freeze the asyncio event loop for all concurrent requests and health checks.

### 4. Dual-Mode Credential Configuration
- **Choice:** Load `.env` via `python-dotenv` at startup (`MICROSOFT_APP_ID`, `MICROSOFT_APP_PASSWORD`, optional `LOCAL_AI_BASE_URL`, `BOT_HOST`, `BOT_PORT`). When `MICROSOFT_APP_ID` and `MICROSOFT_APP_PASSWORD` are unset/empty, `BotFrameworkAdapterSettings("", "")` runs in local open mode for Bot Framework Emulator and automated HTTP tests. Provide `.env.example` with empty placeholders; `.gitignore` already excludes `.env`.
- **Alternative Considered:** Requiring Azure credentials even in local dev. Rejected because developers should be able to verify the full bot locally before Azure IT provisioning.

### 5. Mention Stripping & Source Attribution
- **Choice:** Use Bot Framework's `TurnContext.remove_recipient_mention(turn_context.activity)` (with whitespace normalization) to strip `@BotName` in channel messages, and append unique retrieved `source` metadata paths (e.g., `Sources: data/sample_notes.md`) only when the response is not the refusal sentinel.
- **Alternative Considered:** Always appending sources even on refusal. Rejected because citing document sources alongside *"I do not have sufficient information..."* confuses users.

## Risks / Trade-offs

- **[Risk] Local LLM latency exceeds Teams 15-second webhook timeout on slow hardware** → **Mitigation:** Send a `typing` activity immediately before RAG execution, keep `TOP_K=3`, and keep prompts concise. (If future multi-page PDFs increase latency, proactive messaging via `continue_conversation` can be added without breaking the endpoint contract.)
- **[Risk] `botbuilder-core` dependency conflicts with `chromadb` / `pydantic` / `aiohttp` in Python 3.9** → **Mitigation:** Install and verify `pip check` / imports inside `.venv` as the first implementation step in `tasks.md`.
- **[Risk] Missing `./chroma_db` or offline LM Studio server at bot startup** → **Mitigation:** Do not crash FastAPI startup when `./chroma_db` is missing; report vector-store readiness via `GET /health` and return a graceful user-facing reply on `POST /api/messages`.
