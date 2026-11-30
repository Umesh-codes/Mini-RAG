from __future__ import annotations

import json
import os
import urllib.request
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from langchain_chroma import Chroma
from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI, OpenAIEmbeddings

# Suppress benign macOS LibreSSL / urllib3 warnings
warnings.filterwarnings("ignore")

# Configuration constants
CHROMA_PATH = "./chroma_db"
COLLECTION_NAME = "local_rag"
API_KEY = "lm-studio"
TOP_K = 3
REFUSAL_MESSAGE = "I do not have sufficient information in the provided context to answer this question."

SYSTEM_PROMPT = (
    "You are a strict and truthful assistant that answers questions based solely and "
    "exclusively on the provided context. Do NOT use outside knowledge, speculate, or fabricate answers.\n"
    "If the answer cannot be found directly in the context, your response MUST be:\n"
    f"\"{REFUSAL_MESSAGE}\""
)

HUMAN_PROMPT = (
    "Context:\n"
    "---------------------\n"
    "{context}\n"
    "---------------------\n\n"
    "Question: {question}\n\n"
    "Answer:"
)


class VectorStoreUnavailableError(RuntimeError):
    """Raised when the local ChromaDB store is missing or contains no records."""


class RagInferenceError(RuntimeError):
    """Raised when query embedding, retrieval, or LLM generation fails."""


@dataclass(frozen=True)
class RagResult:
    """Structured result returned by the RAG pipeline."""

    answer: str
    sources: list[str]
    is_refusal: bool
    chunk_count: int


def get_endpoint_config() -> tuple[str, str, str]:
    """Resolve active base URL, embedding model, and chat model from environment or local server candidates."""
    candidates = [
        os.getenv("LOCAL_AI_BASE_URL"),
        "http://127.0.0.1:1235/v1",
        "http://localhost:1234/v1",
    ]
    for base_url in filter(None, candidates):
        try:
            req = urllib.request.Request(
                f"{base_url}/models",
                headers={"Authorization": f"Bearer {API_KEY}"},
            )
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                models = [m.get("id", "") for m in data.get("data", [])]
                embed_model = next(
                    (m for m in models if "nomic" in m.lower()),
                    "nomic-embed-text-v1.5",
                )
                chat_model = next(
                    (m for m in models if "instruct" in m.lower() or "chat" in m.lower()),
                    models[0] if models else "local-model",
                )
                return base_url, embed_model, chat_model
        except Exception:
            continue
    return "http://localhost:1234/v1", "nomic-embed-text-v1.5", "local-model"


def is_vector_store_ready(chroma_path: str = CHROMA_PATH) -> bool:
    """Return True if the persistent ChromaDB directory exists and is non-empty."""
    db_path = Path(chroma_path)
    return db_path.exists() and db_path.is_dir() and any(db_path.iterdir())


def get_vector_store(
    base_url: str,
    embed_model: str,
    chroma_path: str = CHROMA_PATH,
    collection_name: str = COLLECTION_NAME,
) -> Chroma:
    """Initialize connection to local persistent ChromaDB store."""
    if not is_vector_store_ready(chroma_path):
        raise VectorStoreUnavailableError(
            f"Vector database at '{chroma_path}' is missing or uninitialized. "
            "Please run 'python ingest.py' first to index your documents."
        )

    embeddings = OpenAIEmbeddings(
        base_url=base_url,
        api_key=API_KEY,
        model=embed_model,
        check_embedding_ctx_length=False,
    )
    vector_store = Chroma(
        persist_directory=chroma_path,
        collection_name=collection_name,
        embedding_function=embeddings,
    )
    if vector_store._collection.count() == 0:
        raise VectorStoreUnavailableError(
            f"Vector database at '{chroma_path}' contains no records. "
            "Please run 'python ingest.py' first to populate the vector store."
        )

    return vector_store


def create_chat_llm(base_url: str, chat_model: str) -> ChatOpenAI:
    """Create a deterministic ChatOpenAI client pointing to the local AI server."""
    return ChatOpenAI(
        base_url=base_url,
        api_key=API_KEY,
        model=chat_model,
        temperature=0.0,
    )


def format_context(documents: list) -> str:
    """Format retrieved document chunks into a single readable string."""
    formatted_chunks = []
    for i, doc in enumerate(documents, start=1):
        source = doc.metadata.get("source", "unknown")
        formatted_chunks.append(f"[Chunk {i} | Source: {source}]\n{doc.page_content.strip()}")
    return "\n\n".join(formatted_chunks)


def extract_unique_sources(documents: list) -> list[str]:
    """Return deduplicated source metadata paths in order of retrieval."""
    seen: set[str] = set()
    sources: list[str] = []
    for doc in documents:
        source = str(doc.metadata.get("source", "")).strip()
        if source and source not in seen:
            seen.add(source)
            sources.append(source)
    return sources


def is_refusal_answer(answer: str) -> bool:
    """Check whether the LLM output is the insufficient-context refusal."""
    normalized = answer.strip().strip('"').strip("'").lower()
    return normalized.startswith("i do not have sufficient information in the provided context")


def answer_question(
    question: str,
    vector_store: Optional[Chroma] = None,
    llm: Optional[ChatOpenAI] = None,
    base_url: Optional[str] = None,
    embed_model: Optional[str] = None,
    chat_model: Optional[str] = None,
    top_k: int = TOP_K,
    chroma_path: str = CHROMA_PATH,
    on_status: Optional[Callable[[str], None]] = None,
) -> RagResult:
    """Retrieve matching chunks and generate a strictly grounded response."""
    if base_url is None or embed_model is None or chat_model is None:
        resolved_url, resolved_embed, resolved_chat = get_endpoint_config()
        base_url = base_url or resolved_url
        embed_model = embed_model or resolved_embed
        chat_model = chat_model or resolved_chat

    if vector_store is None:
        vector_store = get_vector_store(base_url, embed_model, chroma_path=chroma_path)

    if llm is None:
        llm = create_chat_llm(base_url, chat_model)

    if on_status:
        on_status(f"[*] Retrieving top {top_k} matching chunks from '{chroma_path}'...")

    try:
        results = vector_store.similarity_search(question, k=top_k)
    except Exception as exc:
        raise RagInferenceError(
            f"Failed to generate query embeddings or query ChromaDB: {exc}\n"
            f"Ensure your local AI server is running at {base_url} with '{embed_model}' loaded."
        ) from exc

    if not results:
        return RagResult(
            answer=REFUSAL_MESSAGE,
            sources=[],
            is_refusal=True,
            chunk_count=0,
        )

    if on_status:
        on_status(f"[+] Retrieved {len(results)} context chunks.")
        on_status("[*] Generating grounded response from local LLM...\n")

    context_text = format_context(results)
    prompt_template = ChatPromptTemplate.from_messages([
        ("system", SYSTEM_PROMPT),
        ("human", HUMAN_PROMPT),
    ])
    chain = prompt_template | llm

    try:
        response = chain.invoke({
            "context": context_text,
            "question": question,
        })
    except Exception as exc:
        raise RagInferenceError(
            f"LLM generation failed: {exc}\n"
            f"Ensure your local AI server is reachable at {base_url}."
        ) from exc

    answer_text = response.content.strip()
    refusal = is_refusal_answer(answer_text)
    sources = [] if refusal else extract_unique_sources(results)
    return RagResult(
        answer=answer_text,
        sources=sources,
        is_refusal=refusal,
        chunk_count=len(results),
    )
