"""How tables from Docling documents are written into chunks.

Docling's chunker writes a table as one long line of "row, column = value"
facts and cuts it anywhere, which can separate a value from its row and column.
Here a table is written as Markdown instead: Docling then splits it between
rows and repeats the column names in every chunk.

Docling splits a Markdown table that is too wide for one chunk by columns, and
the later parts lose the first column, which usually names the row. Such tables
keep the "row, column = value" form, with one fact per line, because lines are
not cut unless a single line exceeds the chunk size.
"""

from typing import Any

from docling_core.transforms.chunker.hierarchical_chunker import (
    ChunkingDocSerializer,
    ChunkingSerializerProvider,
)
from docling_core.transforms.chunker.tokenizer.base import BaseTokenizer
from docling_core.transforms.serializer.base import (
    BaseDocSerializer,
    SerializationResult,
)
from docling_core.transforms.serializer.common import create_ser_result
from docling_core.transforms.serializer.markdown import MarkdownTableSerializer
from docling_core.types.doc.document import DoclingDocument, TableItem

# Share of a chunk that the column names and one row may use. The rest is left
# for the headings that are added to every chunk.
_ROW_SHARE = 0.75


class RowTableSerializer(MarkdownTableSerializer):
    def __init__(self, tokenizer: BaseTokenizer) -> None:
        self._tokenizer = tokenizer

    def serialize(
        self,
        *,
        item: TableItem,
        doc_serializer: BaseDocSerializer,
        doc: DoclingDocument,
        **kwargs: Any,
    ) -> SerializationResult:
        result = super().serialize(item=item, doc_serializer=doc_serializer, doc=doc, **kwargs)
        # Docling writes a pipe inside a cell as an HTML entity, which is hard to read.
        result.text = result.text.replace("&#124;", "\\|")
        header, rows = self.get_header_and_body_lines(table_text=result.text)
        if not header or self._rows_fit("".join(header), rows):
            return result

        facts = _facts(item, doc)
        if not facts:
            return result
        parts = [
            doc_serializer.serialize_captions(item=item, **kwargs).text,
            "\n".join(facts),
            doc_serializer.serialize_footnotes(item=item, **kwargs).text,
        ]
        return create_ser_result(text="\n\n".join(part for part in parts if part), span_source=item)

    def _rows_fit(self, header: str, rows: list[str]) -> bool:
        limit = self._tokenizer.get_max_tokens() * _ROW_SHARE
        return all(self._tokenizer.count_tokens(header + row) <= limit for row in rows)


class RowTableSerializerProvider(ChunkingSerializerProvider):
    def __init__(self, tokenizer: BaseTokenizer) -> None:
        self._tokenizer = tokenizer

    def get_serializer(self, doc: DoclingDocument) -> ChunkingDocSerializer:
        serializer = ChunkingDocSerializer(
            doc=doc, table_serializer=RowTableSerializer(self._tokenizer)
        )
        # Padding cells to equal width only spends tokens.
        serializer.params = serializer.params.model_copy(update={"compact_tables": True})
        return serializer


def _facts(item: TableItem, doc: DoclingDocument) -> list[str]:
    table = item.export_to_dataframe(doc=doc)
    columns = [_one_line(column) for column in table.columns]
    facts = []
    for row in table.itertuples(index=False, name=None):
        name, *values = (_one_line(value) for value in row)
        facts.extend(
            f"{name}, {column} = {value}"
            for column, value in zip(columns[1:], values, strict=True)
            if value
        )
    return facts


def _one_line(value: object) -> str:
    return " ".join(str(value).split())
