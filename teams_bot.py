from __future__ import annotations

import json
import logging
import os
import re
from typing import Callable, Optional

import uvicorn
from botbuilder.core import (
    ActivityHandler,
    BotFrameworkAdapter,
    BotFrameworkAdapterSettings,
    TurnContext,
)
from botbuilder.schema import Activity, ActivityTypes, ChannelAccount, ResourceResponse
from dotenv import load_dotenv
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from rag_engine import (
    CHROMA_PATH,
    RagInferenceError,
    RagResult,
    VectorStoreUnavailableError,
    answer_question,
    is_vector_store_ready,
)

load_dotenv()
if not logging.getLogger().handlers:
    logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

WELCOME_MESSAGE = (
    "Hello! I am the Local RAG Assistant.\n\n"
    "Ask me any question about the indexed documents (for example: "
    "\"What is the operational detection range of the LiDAR?\") "
    "and I will answer strictly from the local knowledge base."
)

EMPTY_INPUT_MESSAGE = (
    "Please include a question after mentioning me, for example: "
    "\"What is the battery capacity?\""
)

CAPTURED_REPLIES_KEY = "captured_replies"


def strip_bot_mentions(activity: Activity) -> str:
    """Remove bot @mention markup from incoming activity text and normalize whitespace."""
    raw_text = activity.text or ""
    if not raw_text:
        return ""

    bot_id = activity.recipient.id if activity.recipient and activity.recipient.id else None
    text = raw_text
    if bot_id:
        for entity in activity.entities or []:
            if isinstance(entity, dict):
                entity_type = str(entity.get("type", "")).lower()
                props = entity
            else:
                entity_type = str(getattr(entity, "type", "") or "").lower()
                props = getattr(entity, "additional_properties", {}) or {}

            if entity_type != "mention":
                continue
            mentioned = props.get("mentioned") or {}
            if mentioned.get("id") != bot_id:
                continue

            mention_text = props.get("text")
            if mention_text:
                text = re.sub(re.escape(str(mention_text)), "", text, flags=re.IGNORECASE)
            mentioned_name = mentioned.get("name")
            if mentioned_name:
                text = re.sub(
                    rf"<at[^>]*>\s*{re.escape(str(mentioned_name))}\s*</at>",
                    "",
                    text,
                    flags=re.IGNORECASE,
                )

    # Strip any residual empty <at>...</at> tags and collapse whitespace
    text = re.sub(r"<at[^>]*>\s*</at>", "", text, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", text).strip()


def format_bot_reply(result: RagResult) -> str:
    """Format a grounded RAG answer for Teams, appending source citations when supported."""
    if result.is_refusal or not result.sources:
        return result.answer
    sources_str = ", ".join(f"`{src}`" for src in result.sources)
    return f"{result.answer}\n\n**Sources:** {sources_str}"


class RagBotAdapter(BotFrameworkAdapter):
    """BotFrameworkAdapter that also supports local direct-HTTP testing without a live connector URL."""

    def __init__(self, settings: BotFrameworkAdapterSettings):
        super().__init__(settings)
        self._allow_local_capture = not bool(settings.app_id)

    async def send_activities(
        self, context: TurnContext, activities: list[Activity]
    ) -> list[ResourceResponse]:
        # When running unauthenticated without a serviceUrl (e.g. curl / TestClient),
        # capture non-typing replies in turn_state instead of calling an external Connector URL.
        local_mode = self._allow_local_capture and all(
            not getattr(act, "service_url", None) or str(act.service_url).startswith("local://")
            for act in activities
        )
        if not local_mode:
            return await super().send_activities(context, activities)

        captured = context.turn_state.setdefault(CAPTURED_REPLIES_KEY, [])
        responses: list[ResourceResponse] = []
        for idx, act in enumerate(activities, start=1):
            if act.type != ActivityTypes.typing:
                captured.append({"type": act.type, "text": act.text or ""})
            responses.append(ResourceResponse(id=act.id or f"local-{idx}"))
        return responses


class RagTeamsBot(ActivityHandler):
    """Bot Framework ActivityHandler backed by the local RAG pipeline."""

    def __init__(self, query_fn: Callable[[str], RagResult] = answer_question):
        super().__init__()
        self._query_fn = query_fn

    async def on_members_added_activity(
        self, members_added: list[ChannelAccount], turn_context: TurnContext
    ) -> None:
        recipient_id = (
            turn_context.activity.recipient.id
            if turn_context.activity.recipient
            else None
        )
        for member in members_added:
            if member.id != recipient_id:
                await turn_context.send_activity(WELCOME_MESSAGE)

    async def on_message_activity(self, turn_context: TurnContext) -> None:
        question = strip_bot_mentions(turn_context.activity)
        if not question:
            await turn_context.send_activity(EMPTY_INPUT_MESSAGE)
            return

        await turn_context.send_activity(Activity(type=ActivityTypes.typing))

        try:
            result = await run_in_threadpool(self._query_fn, question)
            reply_text = format_bot_reply(result)
        except VectorStoreUnavailableError as exc:
            logger.warning("Vector store unavailable: %s", exc)
            reply_text = (
                "The knowledge base is currently unavailable or empty. "
                "Please ask an administrator to run document ingestion (`python ingest.py`)."
            )
        except RagInferenceError as exc:
            logger.error("RAG inference error: %s", exc)
            reply_text = (
                "The local AI service is currently unreachable or encountered an error. "
                "Please verify the local AI server is running and try again."
            )
        except Exception:
            logger.exception("Unexpected error during Teams message handling")
            reply_text = "An unexpected error occurred while answering your question."

        await turn_context.send_activity(reply_text)


def create_adapter() -> RagBotAdapter:
    """Create a BotFrameworkAdapter configured from environment variables."""
    app_id = os.getenv("MICROSOFT_APP_ID", "").strip()
    app_password = os.getenv("MICROSOFT_APP_PASSWORD", "").strip()
    app_tenant_id = os.getenv("MICROSOFT_APP_TENANT_ID", "").strip() or None
    settings = BotFrameworkAdapterSettings(
        app_id=app_id,
        app_password=app_password,
        channel_auth_tenant=app_tenant_id,
    )
    return RagBotAdapter(settings)


def create_app(
    adapter: Optional[BotFrameworkAdapter] = None,
    bot: Optional[ActivityHandler] = None,
    chroma_path: str = CHROMA_PATH,
) -> FastAPI:
    """Create the FastAPI application exposing /health and /api/messages."""
    active_adapter = adapter or create_adapter()
    active_bot = bot or RagTeamsBot()

    fastapi_app = FastAPI(title="Local RAG Microsoft Teams Bot")

    @fastapi_app.get("/health")
    async def health() -> dict[str, object]:
        return {
            "status": "ok",
            "vector_store_ready": is_vector_store_ready(chroma_path),
        }

    @fastapi_app.post("/api/messages")
    async def messages(request: Request) -> Response:
        try:
            body = await request.json()
        except Exception:
            return JSONResponse(status_code=400, content={"detail": "Invalid JSON payload."})

        if not isinstance(body, dict):
            return JSONResponse(
                status_code=400,
                content={"detail": "Activity payload must be a JSON object."},
            )

        try:
            activity = Activity().deserialize(body)
        except Exception:
            return JSONResponse(
                status_code=400,
                content={"detail": "Failed to deserialize Bot Framework Activity."},
            )

        if not isinstance(activity.type, str) or not activity.type.strip():
            return JSONResponse(
                status_code=400,
                content={"detail": "Missing or invalid Activity 'type' field."},
            )

        auth_header = request.headers.get("Authorization", "")
        captured_replies: list[dict[str, str]] = []

        async def _logic(turn_context: TurnContext) -> None:
            await active_bot.on_turn(turn_context)
            captured_replies.extend(turn_context.turn_state.get(CAPTURED_REPLIES_KEY, []))

        try:
            invoke_response = await active_adapter.process_activity(
                activity, auth_header, _logic
            )
        except PermissionError:
            return JSONResponse(status_code=401, content={"detail": "Unauthorized."})
        except TypeError as exc:
            return JSONResponse(status_code=400, content={"detail": str(exc)})

        if invoke_response:
            return Response(
                content=json.dumps(invoke_response.body),
                status_code=invoke_response.status,
                media_type="application/json",
            )

        if captured_replies:
            return JSONResponse(status_code=200, content={"replies": captured_replies})

        return Response(status_code=200)

    return fastapi_app


app = create_app()


if __name__ == "__main__":
    host = os.getenv("BOT_HOST", "0.0.0.0")
    port = int(os.getenv("BOT_PORT", "3978"))
    uvicorn.run(app, host=host, port=port)
