"""Send one tiny request to the language model and one to the embedding model.

The cloud setup runs this as the Cloud Run job `check-model`. It fails if a model
does not answer, and needs no database.

Usage:
    uv run --package api python -m api.commands.check_model
"""

from __future__ import annotations

import sys

from engine.config import get_settings
from engine.providers.registry import (
    build_embedding_provider,
    build_llm_provider,
    new_database_vector_size,
)


def check_model() -> list[str]:
    """The problems found. Error texts can hold addresses or keys, so only the type is kept."""
    problems = []
    try:
        if (
            not build_llm_provider(get_settings())
            .generate("Answer with one word.", "Say OK.")
            .strip()
        ):
            problems.append("The language model gave an empty answer.")
    except Exception as error:
        problems.append(f"The language model did not answer: {type(error).__name__}")
    try:
        # The stored vector size is in the database, which this command cannot reach.
        if len(build_embedding_provider(new_database_vector_size()).embed(["Tride"])) != 1:
            problems.append("The embedding model gave no vector.")
    except Exception as error:
        problems.append(f"The embedding model did not answer: {type(error).__name__}")
    return problems


def main() -> None:
    problems = check_model()
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        raise SystemExit(1)
    print("Both models answered.")


if __name__ == "__main__":
    main()
