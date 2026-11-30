from __future__ import annotations

import sys

from rag_engine import (
    RagInferenceError,
    VectorStoreUnavailableError,
    answer_question,
    create_chat_llm,
    get_endpoint_config,
    get_vector_store,
)


def ask_question(question: str, vector_store, llm, base_url: str, embed_model: str) -> None:
    """Retrieve top-3 chunks, construct grounded prompt, and print answer."""
    print(f"\n[?] Question: {question}")
    try:
        result = answer_question(
            question=question,
            vector_store=vector_store,
            llm=llm,
            base_url=base_url,
            embed_model=embed_model,
            on_status=print,
        )
    except RagInferenceError as exc:
        print(f"\n[!] {exc}", file=sys.stderr)
        return

    print("=== Answer ===")
    print(result.answer)
    print("==============\n")


def main() -> None:
    """Main CLI entrypoint."""
    base_url, embed_model, chat_model = get_endpoint_config()
    try:
        vector_store = get_vector_store(base_url, embed_model)
    except VectorStoreUnavailableError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)

    llm = create_chat_llm(base_url, chat_model)

    # Single-shot query argument mode
    if len(sys.argv) > 1:
        query = " ".join(sys.argv[1:])
        ask_question(query, vector_store, llm, base_url, embed_model)
        return

    # Interactive CLI loop
    print("=== Local RAG Assistant Interactive Query CLI ===")
    print(f"Connected to {base_url} (LLM: '{chat_model}')")
    print("Type your question and press Enter. Type 'exit' or 'quit' to close.")
    while True:
        try:
            query = input("\nEnter Question > ").strip()
            if not query:
                continue
            if query.lower() in ("exit", "quit", "q"):
                print("Exiting.")
                break
            ask_question(query, vector_store, llm, base_url, embed_model)
        except (KeyboardInterrupt, EOFError):
            print("\nExiting.")
            break


if __name__ == "__main__":
    main()
