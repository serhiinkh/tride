import pytest
from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
from docling_core.types.doc.document import DoclingDocument, TableCell, TableData
from docling_core.types.doc.labels import DocItemLabel
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace
from transformers import PreTrainedTokenizerFast

from engine.ingestion.table_serializer import RowTableSerializerProvider


@pytest.fixture
def chunker() -> HybridChunker:
    tokenizer = Tokenizer(WordLevel({"[UNK]": 0}, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = Whitespace()
    fast = PreTrainedTokenizerFast(tokenizer_object=tokenizer, unk_token="[UNK]")
    wrapped = HuggingFaceTokenizer(tokenizer=fast, max_tokens=80)
    return HybridChunker(tokenizer=wrapped, serializer_provider=RowTableSerializerProvider(wrapped))


def _document(rows: list[list[str]]) -> DoclingDocument:
    doc = DoclingDocument(name="vendors")
    doc.add_heading("Contracts")
    caption = doc.add_text(label=DocItemLabel.CAPTION, text="Active contracts only")
    cells = [
        TableCell(
            text=text,
            row_span=1,
            col_span=1,
            start_row_offset_idx=r,
            end_row_offset_idx=r + 1,
            start_col_offset_idx=c,
            end_col_offset_idx=c + 1,
            column_header=r == 0,
        )
        for r, row in enumerate(rows)
        for c, text in enumerate(row)
    ]
    data = TableData(num_rows=len(rows), num_cols=len(rows[0]), table_cells=cells)
    doc.add_table(data=data, caption=caption)
    return doc


def _texts(chunker: HybridChunker, doc: DoclingDocument) -> list[str]:
    return [chunker.contextualize(chunk) for chunk in chunker.chunk(doc)]


def test_every_row_is_whole_and_has_the_column_names(chunker: HybridChunker) -> None:
    rows = [[f"Vendor{i}", f"{i}000 EUR", f"2027-01-{i:02d}"] for i in range(1, 21)]
    texts = _texts(chunker, _document([["Vendor", "Annual cost", "Renewal date"], *rows]))

    assert len(texts) > 2
    for row in rows:
        holding = [text for text in texts if f"| {' | '.join(row)} |" in text]
        assert len(holding) == 1
        assert "| Vendor | Annual cost | Renewal date |" in holding[0]
    assert all(text.startswith("Contracts\n") for text in texts)
    assert "Active contracts only" in texts[0]


def test_wide_table_keeps_row_and_column_name_with_every_value(chunker: HybridChunker) -> None:
    columns = [f"Metric {i}" for i in range(30)]
    rows = [[f"Site{s}", *(f"{s}0{i}" for i in range(30))] for s in range(1, 4)]
    texts = _texts(chunker, _document([["Site", *columns], *rows]))

    lines = [line for text in texts for line in text.splitlines()]
    for site, *values in rows:
        for column, value in zip(columns, values, strict=True):
            assert lines.count(f"{site}, {column} = {value}") == 1
    assert "Active contracts only" in texts[0]


def test_pipe_inside_a_cell_stays_readable(chunker: HybridChunker) -> None:
    [text] = _texts(chunker, _document([["Command", "Use"], ["ps | grep", "find"]]))

    assert "| ps \\| grep | find |" in text


def test_long_cell_is_split_without_losing_text(chunker: HybridChunker) -> None:
    rows = [["Rule", "Text"], ["R1", " ".join(["word"] * 300)], ["R2", "short"]]
    texts = _texts(chunker, _document(rows))

    assert sum(text.split().count("word") for text in texts) == 300
    assert any("R2, Text = short" in text for text in texts)
