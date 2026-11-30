# Mini-RAG Assistant

A local Retrieval-Augmented Generation (RAG) assistant built with Python, LangChain, ChromaDB, and a local OpenAI-compatible AI server (such as LM Studio), exposed via both a CLI and a Microsoft Teams Bot Framework server.

## Prerequisites

- Python 3.9+ (virtual environment at `.venv`)
- Local AI server running at `http://127.0.0.1:1235/v1` or `http://localhost:1234/v1` (e.g., LM Studio) with:
  - Embedding model: `nomic-embed-text-v1.5` (or `text-embedding-nomic-embed-text-v1.5`)
  - Chat model: an instruction-tuned model such as `llama-3.2-3b-instruct`

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 1. Ingest Documents

Place Markdown notes in `data/sample_notes.md` and run:

```bash
python ingest.py
```

This chunks the document, generates embeddings locally, and persists vectors into `./chroma_db`.

## 2. Query via CLI

Single question:

```bash
python query.py "What is the operational detection range of the LiDAR?"
```

Interactive mode:

```bash
python query.py
```

## 3. Run the Microsoft Teams Bot

### Configure Environment Variables

Copy `.env.example` to `.env` (never commit `.env`):

```bash
cp .env.example .env
```

- **Local testing mode:** Leave `MICROSOFT_APP_ID` and `MICROSOFT_APP_PASSWORD` blank in `.env`.
- **Azure / Microsoft Teams mode:** Set `MICROSOFT_APP_ID`, `MICROSOFT_APP_PASSWORD`, and (for single-tenant apps) `MICROSOFT_APP_TENANT_ID`.

### Start the Bot Server

```bash
uvicorn teams_bot:app --host 0.0.0.0 --port 3978
```

Verify server health:

```bash
curl http://127.0.0.1:3978/health
```

### Test Locally Without Azure

**Option A — `curl` (Direct HTTP test when credentials are blank):**

```bash
curl -X POST http://127.0.0.1:3978/api/messages \
  -H "Content-Type: application/json" \
  -d '{
    "type": "message",
    "id": "1",
    "channelId": "msteams",
    "text": "What is the operational detection range of the LiDAR?",
    "from": {"id": "user-1", "name": "Tester"},
    "recipient": {"id": "bot-1", "name": "PolicyBot"},
    "conversation": {"id": "conv-1"}
  }'
```

**Option B — Microsoft Bot Framework Emulator:**
1. Open Bot Framework Emulator.
2. Connect to `http://127.0.0.1:3978/api/messages` with App ID and App Password left blank.

### Connect to Microsoft Teams (Production / Tunnel)

1. Expose port `3978` over HTTPS (e.g., via Microsoft Dev Tunnels or `ngrok http 3978` for testing, or deploy behind HTTPS on your internal server).
2. Create an **Azure Bot** resource in Azure Portal and set its **Messaging endpoint** to `https://<your-host>/api/messages`.
3. Copy the App ID, App Secret, and Tenant ID into `.env`.
4. Enable the **Microsoft Teams** channel in the Azure Bot resource and install the bot app package in Teams for 1-on-1 chats and channel `@mention` Q&A.
