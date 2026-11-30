# teams-bot Specification

## Purpose

Exposes the local RAG pipeline as a Microsoft Teams Bot Framework HTTP service supporting both 1-on-1 direct chats and channel `@mention` Q&A, local emulator testing, and production Azure Bot Service authentication.

## Requirements

### Requirement: Bot Messaging Endpoint
The system SHALL expose a `POST /api/messages` HTTP endpoint that accepts Microsoft Bot Framework Activity payloads, validates authorization headers against configured Microsoft App credentials when present, and allows unauthenticated local emulator requests when credentials are not configured.

#### Scenario: Local unauthenticated emulator request
- **WHEN** `MICROSOFT_APP_ID` and `MICROSOFT_APP_PASSWORD` are unset or empty and a valid Bot Framework message Activity is posted to `POST /api/messages`
- **THEN** the endpoint accepts and processes the Activity without requiring a Bearer token

#### Scenario: Unauthorized request when credentials are configured
- **WHEN** `MICROSOFT_APP_ID` and `MICROSOFT_APP_PASSWORD` are configured and a request arrives at `POST /api/messages` without a valid authorization header
- **THEN** the endpoint rejects the request with HTTP 401 Unauthorized

#### Scenario: Malformed payload handling
- **WHEN** an invalid or non-JSON body is sent to `POST /api/messages`
- **THEN** the endpoint returns HTTP 400 Bad Request without crashing the server

### Requirement: Channel Mention Normalization and Empty Input Handling
The system SHALL strip bot `@mention` markup from incoming message text before running retrieval and reply with brief usage guidance if the resulting query text is empty.

#### Scenario: Channel message with bot mention
- **WHEN** a user sends `@PolicyBot What is the LiDAR range?` with a Bot Framework mention entity targeting the bot
- **THEN** the system removes the mention markup so the RAG pipeline receives `"What is the LiDAR range?"`

#### Scenario: Empty or mention-only message
- **WHEN** a user sends whitespace or only `@PolicyBot` with no question text
- **THEN** the bot replies with a brief prompt explaining how to ask a question without calling the LLM

### Requirement: Grounded RAG Question Answering in Teams
The system SHALL submit each normalized question to the local RAG pipeline over `./chroma_db` and send a Teams reply grounded strictly in the retrieved context chunks, including source references when supported and an explicit insufficient-context refusal when unsupported.

#### Scenario: Answering an in-corpus question
- **WHEN** a Teams user asks a question whose answer exists in the indexed documents in `./chroma_db`
- **THEN** the bot replies with the grounded answer and lists the referenced source file(s)

#### Scenario: Refusing an out-of-corpus question
- **WHEN** a Teams user asks a question whose facts are absent from `./chroma_db`
- **THEN** the bot replies stating it does not have sufficient information in the provided context rather than fabricating an answer

#### Scenario: Local AI server or vector store unavailable
- **WHEN** the local AI server is unreachable or `./chroma_db` is missing or empty during a Teams message turn
- **THEN** the bot sends a clear error message back to the user explaining that the knowledge service is currently unavailable without crashing the server

### Requirement: Welcome Greeting for New Conversations
The system SHALL greet newly added non-bot participants when a conversation update activity indicates a user has joined or started a chat with the bot.

#### Scenario: New user starts conversation
- **WHEN** the bot receives a `conversationUpdate` activity with a non-bot `membersAdded` entry
- **THEN** the bot sends a welcome message introducing itself as the local RAG assistant and showing how to ask a question

### Requirement: Service Health Check and Secret Isolation
The system SHALL expose a `GET /health` endpoint reporting service status and vector store availability, load bot credentials exclusively from environment variables or `.env`, and provide a `.env.example` template free of real secrets.

#### Scenario: Health check request
- **WHEN** a client requests `GET /health`
- **THEN** the service returns HTTP 200 JSON indicating server health and whether `./chroma_db` is initialized

#### Scenario: Secret management
- **WHEN** Microsoft App credentials are configured locally in `.env`
- **THEN** the repository continues to ignore `.env` in git and provides only placeholder keys in `.env.example`
