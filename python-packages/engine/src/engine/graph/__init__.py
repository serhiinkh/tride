"""The graph of a project: what is connected to what.

It is optional and holds nothing that PostgreSQL does not have, so it can be built again from
the cards. It does not know who may see a card. Never return anything from it before the ids
were read again through a session with a reader.
"""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING

from engine.config import get_settings

if TYPE_CHECKING:
    from engine.graph.store import GraphStore


@lru_cache
def get_graph() -> GraphStore | None:
    """None when no graph database is set up."""
    s = get_settings()
    if not s.graph_url:
        return None
    from engine.graph.store import GraphStore  # lazy: optional backend

    return GraphStore(s.graph_url, s.graph_user, s.graph_password, s.graph_database)


__all__ = ["get_graph"]
