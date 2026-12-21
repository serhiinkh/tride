"""One ordered citation registry for prompting, streaming, and persistence."""

from collections.abc import Iterable

from api.agents.graph.state import Evidence
from engine.dto import CitationDTO


def collect_citations(evidence: Iterable[Evidence | dict]) -> list[CitationDTO]:
    """Keep every position, including repeated chunks, so [N] stays stable."""
    return [
        CitationDTO.model_validate(citation)
        for item in evidence
        for citation in (
            item.citations if isinstance(item, Evidence) else item.get("citations", [])
        )
    ]
