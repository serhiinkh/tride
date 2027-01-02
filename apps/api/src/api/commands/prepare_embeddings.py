"""Prepare the stored documents for the embedding model in the settings. The worker does the
work, and search changes to the new model when everything is ready.

Usage:
    uv run --package api python -m api.commands.prepare_embeddings [--yes]
"""

from __future__ import annotations

import sys

from engine.db import get_sessionmaker
from engine.services import EmbeddingChangeError, EmbeddingStateService


def main() -> None:
    with get_sessionmaker()() as session:
        embeddings = EmbeddingStateService(session)
        status = embeddings.status()
        if status.state == "current":
            print(f"Search already uses {status.model}.")
            return
        print(f"Search uses {status.model}. The next model is {status.next_model}.")
        print(f"{status.ready} of {status.texts} texts are ready.")
        if status.state == "preparing":
            return
        if status.estimated_tokens:
            cost = status.estimated_cost_usd
            price = "unknown" if cost is None else f"about ${float(cost):.2f}"
            print(f"About {status.estimated_tokens} tokens, price {price}.")
        if "--yes" not in sys.argv[1:] and input("Prepare the documents now? [y/N] ") != "y":
            print("Nothing was started.")
            return
        try:
            embeddings.start()
        except EmbeddingChangeError as error:
            raise SystemExit(str(error)) from error
    print("Started. Run this command again to see how far it is.")


if __name__ == "__main__":
    main()
