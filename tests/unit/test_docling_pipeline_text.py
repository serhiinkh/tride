import pytest
from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace
from transformers import PreTrainedTokenizerFast

from engine.ingestion import docling_pipeline
from engine.ingestion.docling_pipeline import parse_and_chunk


@pytest.fixture(autouse=True)
def offline_tokenizer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise the real chunker without downloading a pretrained tokenizer."""
    tokenizer = Tokenizer(WordLevel({"[UNK]": 0}, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = Whitespace()
    fast_tokenizer = PreTrainedTokenizerFast(tokenizer_object=tokenizer, unk_token="[UNK]")
    monkeypatch.setattr(
        docling_pipeline,
        "_line_text_tokenizer",
        lambda max_tokens: HuggingFaceTokenizer(tokenizer=fast_tokenizer, max_tokens=max_tokens),
    )


def test_markdown_chunking_does_not_duplicate_nested_list_items() -> None:
    data = b"""# Tride Current Priorities

## Recently Completed

- MCP tools:
  - `search(query, top_k = 5)`
  - `query(question, top_k = 5)`
  - `context(file_id, chunk_id, window = 2)`
- Dynamic OAuth client registration for MCP clients.
- Browser consent flow for choosing one project per OAuth grant.

## Linear Connector Position

A Linear connector may be useful later for task state. It should not become the
main source of project truth.
"""

    chunks = parse_and_chunk(
        filename="PRIORITIES.md",
        data=data,
        chunking_strategy=None,
    )

    combined = "\n\n".join(chunk.content for chunk in chunks)
    assert combined.count("Dynamic OAuth client registration for MCP clients.") == 1
    assert combined.count("Linear Connector Position") == 1
    assert "Tride Current Priorities\nRecently Completed" in combined


def test_plain_text_chunking_splits_large_sections() -> None:
    data = ("alpha " * 80 + "\n\n" + "beta " * 80).encode()

    chunks = parse_and_chunk(
        filename="notes.txt",
        data=data,
        chunking_strategy={"type": "hybrid", "max_tokens": 60},
    )

    assert len(chunks) > 1
    assert chunks[0].content.startswith("notes\n")
    assert chunks[0].ordinal == 0
    assert chunks[-1].ordinal == len(chunks) - 1
    assert all(chunk.content.startswith("notes\n") for chunk in chunks)


def test_markdown_code_fence_headings_do_not_start_sections() -> None:
    data = b"""# Notes

## Real Section

```md
# Example Heading
```

Actual paragraph.
"""

    chunks = parse_and_chunk(
        filename="notes.md",
        data=data,
        chunking_strategy=None,
    )

    combined = "\n\n".join(chunk.content for chunk in chunks)
    assert "Notes\nReal Section" in combined
    assert "# Example Heading" in combined
    assert "Example Heading\nActual paragraph" not in combined
