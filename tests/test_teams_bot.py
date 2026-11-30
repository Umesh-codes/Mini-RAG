from __future__ import annotations

import unittest
from unittest.mock import AsyncMock

from botbuilder.core import BotFrameworkAdapterSettings, TurnContext
from botbuilder.schema import Activity, ActivityTypes, ChannelAccount, ConversationAccount, Entity
from fastapi.testclient import TestClient

from rag_engine import REFUSAL_MESSAGE, RagInferenceError, RagResult, VectorStoreUnavailableError
from teams_bot import (
    EMPTY_INPUT_MESSAGE,
    WELCOME_MESSAGE,
    RagBotAdapter,
    RagTeamsBot,
    create_app,
    strip_bot_mentions,
)


def _make_message_activity(text: str, mentions: list | None = None) -> Activity:
    return Activity(
        type=ActivityTypes.message,
        id="msg-1",
        channel_id="msteams",
        text=text,
        from_property=ChannelAccount(id="user-1", name="Alice"),
        recipient=ChannelAccount(id="bot-1", name="PolicyBot"),
        conversation=ConversationAccount(id="conv-1"),
        entities=mentions or [],
    )


class TeamsBotUnitTests(unittest.IsolatedAsyncioTestCase):
    def test_strip_bot_mentions_at_tag_and_plain(self) -> None:
        act_xml = _make_message_activity(
            "<at>PolicyBot</at>  What is the LiDAR range? ",
            mentions=[
                Entity().deserialize(
                    {
                        "type": "mention",
                        "mentioned": {"id": "bot-1", "name": "PolicyBot"},
                        "text": "<at>PolicyBot</at>",
                    }
                )
            ],
        )
        self.assertEqual(strip_bot_mentions(act_xml), "What is the LiDAR range?")

        act_plain = _make_message_activity(
            "@PolicyBot What is the battery life?",
            mentions=[
                {
                    "type": "mention",
                    "mentioned": {"id": "bot-1", "name": "PolicyBot"},
                    "text": "@PolicyBot",
                }
            ],
        )
        self.assertEqual(strip_bot_mentions(act_plain), "What is the battery life?")

    async def test_welcome_greeting_only_for_non_bot_members(self) -> None:
        sent: list[str] = []
        bot = RagTeamsBot(query_fn=lambda q: RagResult(q, [], False, 1))
        turn_context = AsyncMock(spec=TurnContext)
        turn_context.activity = Activity(
            type=ActivityTypes.conversation_update,
            recipient=ChannelAccount(id="bot-1", name="PolicyBot"),
            members_added=[
                ChannelAccount(id="bot-1", name="PolicyBot"),
                ChannelAccount(id="user-1", name="Alice"),
            ],
        )

        async def _capture(activity_or_text):
            sent.append(activity_or_text if isinstance(activity_or_text, str) else activity_or_text.text)

        turn_context.send_activity.side_effect = _capture
        await bot.on_members_added_activity(turn_context.activity.members_added, turn_context)
        self.assertEqual(sent, [WELCOME_MESSAGE])

    async def test_empty_or_mention_only_message_skips_rag(self) -> None:
        called = False

        def _should_not_run(_q: str) -> RagResult:
            nonlocal called
            called = True
            return RagResult("unused", [], False, 0)

        bot = RagTeamsBot(query_fn=_should_not_run)
        sent: list[str] = []
        turn_context = AsyncMock(spec=TurnContext)
        turn_context.activity = _make_message_activity(
            "<at>PolicyBot</at>   ",
            mentions=[
                {
                    "type": "mention",
                    "mentioned": {"id": "bot-1", "name": "PolicyBot"},
                    "text": "<at>PolicyBot</at>",
                }
            ],
        )
        turn_context.send_activity.side_effect = lambda msg: sent.append(
            msg if isinstance(msg, str) else msg.type
        )

        await bot.on_message_activity(turn_context)
        self.assertFalse(called)
        self.assertEqual(sent, [EMPTY_INPUT_MESSAGE])

    async def test_message_activity_grounded_and_error_paths(self) -> None:
        # Grounded reply with sources + typing indicator
        bot = RagTeamsBot(
            query_fn=lambda _q: RagResult(
                answer="0.2m to 25.0m.",
                sources=["data/sample_notes.md"],
                is_refusal=False,
                chunk_count=3,
            )
        )
        sent: list[str] = []
        turn_context = AsyncMock(spec=TurnContext)
        turn_context.activity = _make_message_activity("What is the LiDAR range?")
        turn_context.send_activity.side_effect = lambda msg: sent.append(
            msg if isinstance(msg, str) else f"TYPE:{msg.type}"
        )

        await bot.on_message_activity(turn_context)
        self.assertEqual(sent[0], "TYPE:typing")
        self.assertIn("0.2m to 25.0m.", sent[1])
        self.assertIn("`data/sample_notes.md`", sent[1])

        # VectorStoreUnavailableError
        bot_no_db = RagTeamsBot(query_fn=lambda _q: (_ for _ in ()).throw(VectorStoreUnavailableError("missing")))
        sent.clear()
        turn_context.activity = _make_message_activity("Hello?")
        await bot_no_db.on_message_activity(turn_context)
        self.assertIn("knowledge base is currently unavailable", sent[1].lower())

        # RagInferenceError
        bot_no_llm = RagTeamsBot(query_fn=lambda _q: (_ for _ in ()).throw(RagInferenceError("down")))
        sent.clear()
        turn_context.activity = _make_message_activity("Hello?")
        await bot_no_llm.on_message_activity(turn_context)
        self.assertIn("local ai service is currently unreachable", sent[1].lower())


class TeamsBotEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        def _fake_rag(question: str) -> RagResult:
            if "lidar" in question.lower():
                return RagResult(
                    answer="The LiDAR range is 0.2m to 25.0m.",
                    sources=["data/sample_notes.md"],
                    is_refusal=False,
                    chunk_count=3,
                )
            return RagResult(
                answer=REFUSAL_MESSAGE,
                sources=[],
                is_refusal=True,
                chunk_count=3,
            )

        self.open_adapter = RagBotAdapter(BotFrameworkAdapterSettings("", ""))
        self.bot = RagTeamsBot(query_fn=_fake_rag)
        self.app = create_app(adapter=self.open_adapter, bot=self.bot, chroma_path="./chroma_db")
        self.client = TestClient(self.app)

    def test_health_endpoint(self) -> None:
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["status"], "ok")
        self.assertIsInstance(data["vector_store_ready"], bool)

    def test_local_unauthenticated_message_grounded_and_refusal(self) -> None:
        payload = {
            "type": "message",
            "id": "1",
            "channelId": "msteams",
            "text": "<at>PolicyBot</at> What is the LiDAR range?",
            "from": {"id": "user-1", "name": "Alice"},
            "recipient": {"id": "bot-1", "name": "PolicyBot"},
            "conversation": {"id": "conv-1"},
            "entities": [
                {
                    "type": "mention",
                    "mentioned": {"id": "bot-1", "name": "PolicyBot"},
                    "text": "<at>PolicyBot</at>",
                }
            ],
        }
        resp = self.client.post("/api/messages", json=payload)
        self.assertEqual(resp.status_code, 200)
        replies = resp.json()["replies"]
        self.assertEqual(len(replies), 1)
        self.assertIn("0.2m to 25.0m", replies[0]["text"])
        self.assertIn("data/sample_notes.md", replies[0]["text"])

        # Out-of-corpus refusal omits sources
        payload["text"] = "Who is the CEO?"
        payload["entities"] = []
        resp_refusal = self.client.post("/api/messages", json=payload)
        self.assertEqual(resp_refusal.status_code, 200)
        reply_text = resp_refusal.json()["replies"][0]["text"]
        self.assertIn(REFUSAL_MESSAGE, reply_text)
        self.assertNotIn("Sources:", reply_text)

    def test_malformed_payload_returns_400(self) -> None:
        resp_bad_json = self.client.post(
            "/api/messages",
            content="{not-json",
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(resp_bad_json.status_code, 400)

        resp_missing_type = self.client.post("/api/messages", json={"text": "hello"})
        self.assertEqual(resp_missing_type.status_code, 400)

    def test_unauthorized_request_returns_401_when_credentials_configured(self) -> None:
        secured_adapter = RagBotAdapter(
            BotFrameworkAdapterSettings("00000000-0000-0000-0000-000000000001", "fake-secret")
        )
        secured_app = create_app(adapter=secured_adapter, bot=self.bot)
        secured_client = TestClient(secured_app)

        payload = {
            "type": "message",
            "id": "1",
            "channelId": "msteams",
            "text": "Hello",
            "from": {"id": "user-1"},
            "recipient": {"id": "bot-1"},
            "conversation": {"id": "conv-1"},
        }
        resp = secured_client.post("/api/messages", json=payload)
        self.assertEqual(resp.status_code, 401)


if __name__ == "__main__":
    unittest.main()
