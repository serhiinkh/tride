from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def no_models_chosen_by_an_admin(monkeypatch: pytest.MonkeyPatch) -> None:
    """They are saved in the database, which most tests do not have."""
    from engine import chosen_models  # lazy: not every test needs the engine

    chosen_models.read_again()
    monkeypatch.setattr(chosen_models, "_read", dict)


@pytest.fixture
def offline_tokenizer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise the real chunker without downloading a pretrained tokenizer."""
    # lazy: slow to load, and most tests need none of it
    from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
    from tokenizers import Tokenizer
    from tokenizers.models import WordLevel
    from tokenizers.pre_tokenizers import Whitespace
    from transformers import PreTrainedTokenizerFast

    from engine.ingestion import docling_pipeline

    tokenizer = Tokenizer(WordLevel({"[UNK]": 0}, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = Whitespace()
    fast_tokenizer = PreTrainedTokenizerFast(tokenizer_object=tokenizer, unk_token="[UNK]")
    monkeypatch.setattr(
        docling_pipeline,
        "_line_text_tokenizer",
        lambda max_tokens: HuggingFaceTokenizer(tokenizer=fast_tokenizer, max_tokens=max_tokens),
    )
