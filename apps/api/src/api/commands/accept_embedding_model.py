"""Tell Tride that the configured embedding model is the one that made the stored
vectors, for example after a gateway gave the same model another name.

It does not convert anything. With a different model, search gets worse.

Usage:
    uv run --package api python -m api.commands.accept_embedding_model
"""

from __future__ import annotations

from engine.db import get_sessionmaker
from engine.services import EmbeddingStateService


def main() -> None:
    with get_sessionmaker()() as session:
        previous, current = EmbeddingStateService(session).accept_configured_model()
    print(f"Recorded embedding model: {previous or 'none'} -> {current}")


if __name__ == "__main__":
    main()
