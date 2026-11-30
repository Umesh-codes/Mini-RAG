from __future__ import annotations

import unittest
from types import SimpleNamespace

from langchain_core.documents import Document

from rag_engine import (
    REFUSAL_MESSAGE,
    RagInferenceError,
    VectorStoreUnavailableError,
    answer_question,
    extract_unique_sources,
    get_vector_store,
    is_refusal_answer,
)


class _FakeVectorStore:
    def __init__(self, docs: list[Document], fail: bool = False):
        self._docs = docs
        self._fail = fail

    def similarity_search(self, query: str, k: int = 3) -> list[Document]:
        if self._fail:
            raise RuntimeError("embedding server unreachable")
        return self._docs[:k]


class _FakeLLM:
    def __init__(self, reply: str, fail: bool = False):
        self._reply = reply
        self._fail = fail

    def __call__(self, _prompt_value) -> SimpleNamespace:
        if self._fail:
            raise RuntimeError("llm connection refused")
        return SimpleNamespace(content=self._reply)


class RagEngineTests(unittest.TestCase):
    def test_missing_vector_store_raises_unavailable(self) -> None:
        with self.assertRaises(VectorStoreUnavailableError):
            get_vector_store(
                base_url="http://127.0.0.1:1235/v1",
                embed_model="nomic-embed-text-v1.5",
                chroma_path="./nonexistent_chroma_dir_for_test",
            )

    def test_extract_unique_sources_preserves_order(self) -> None:
        docs = [
            Document(page_content="a", metadata={"source": "data/policy_a.md"}),
            Document(page_content="b", metadata={"source": "data/policy_a.md"}),
            Document(page_content="c", metadata={"source": "data/policy_b.md"}),
        ]
        self.assertEqual(extract_unique_sources(docs), ["data/policy_a.md", "data/policy_b.md"])

    def test_answer_question_grounded_includes_sources(self) -> None:
        docs = [
            Document(page_content="LiDAR range is 0.2m to 25.0m.", metadata={"source": "data/sample_notes.md"}),
            Document(page_content="Another chunk.", metadata={"source": "data/sample_notes.md"}),
        ]
        result = answer_question(
            question="What is the LiDAR range?",
            vector_store=_FakeVectorStore(docs),
            llm=_FakeLLM("The operational detection range is 0.2m to 25.0m."),
            base_url="http://127.0.0.1:1235/v1",
            embed_model="nomic",
            chat_model="llama",
        )
        self.assertFalse(result.is_refusal)
        self.assertEqual(result.sources, ["data/sample_notes.md"])
        self.assertEqual(result.chunk_count, 2)
        self.assertIn("0.2m to 25.0m", result.answer)

    def test_answer_question_refusal_omits_sources(self) -> None:
        docs = [
            Document(page_content="Unrelated chunk.", metadata={"source": "data/sample_notes.md"}),
        ]
        result = answer_question(
            question="What is the capital of France?",
            vector_store=_FakeVectorStore(docs),
            llm=_FakeLLM(REFUSAL_MESSAGE),
            base_url="http://127.0.0.1:1235/v1",
            embed_model="nomic",
            chat_model="llama",
        )
        self.assertTrue(result.is_refusal)
        self.assertTrue(is_refusal_answer(result.answer))
        self.assertEqual(result.sources, [])

    def test_similarity_search_failure_raises_inference_error(self) -> None:
        with self.assertRaises(RagInferenceError):
            answer_question(
                question="Test?",
                vector_store=_FakeVectorStore([], fail=True),
                llm=_FakeLLM("ok"),
                base_url="http://127.0.0.1:1235/v1",
                embed_model="nomic",
                chat_model="llama",
            )


if __name__ == "__main__":
    unittest.main()
