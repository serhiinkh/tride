"""Queries for ArcadeDB. Keep to Cypher that Neo4j understands too, so that it stays a choice.
The integration tests run against either one."""

from __future__ import annotations

import random
import time
from collections.abc import Iterable
from dataclasses import dataclass
from threading import Lock
from typing import Any, LiteralString
from uuid import UUID

from neo4j import GraphDatabase, ManagedTransaction
from neo4j.exceptions import ConstraintError

from engine.models import Card, CardConnection

# A topic such as "payments" can belong to thousands of cards.
MAX_FOUND = 500
_WRITE_TRIES = 6


@dataclass(frozen=True)
class Link:
    """A connection of `card_id`. `outgoing` means that `card_id` is the one that says it."""

    card_id: UUID
    other_id: UUID
    kind: str
    found_by: str
    outgoing: bool


class GraphStore:
    def __init__(self, url: str, user: str, password: str, database: str) -> None:
        self._driver = GraphDatabase.driver(
            url,
            auth=(user, password),
            connection_timeout=3,
            connection_acquisition_timeout=5,
            max_transaction_retry_time=15,
        )
        self._database = database
        self._prepared = False
        self._lock = Lock()

    def close(self) -> None:
        self._driver.close()

    # --- write ---

    def write(self, card: Card, connections: list[CardConnection]) -> None:
        """Safe to repeat. Afterwards the graph says about this card what PostgreSQL says."""
        self._prepare()
        project = str(card.project_id)
        values: dict[str, Any] = {
            "id": str(card.id),
            "project": project,
            "kind": card.kind,
            "to": [
                {"id": str(c.to_card_id), "kind": c.kind, "found_by": c.found_by}
                for c in connections
                if c.ended_at is None
            ],
            "people": [_shared(project, card.source, p["key"]) for p in card.people],
            "topics": [_shared(project, "", topic.casefold()) for topic in card.topics],
            "places": [_shared(project, card.source, card.place["key"])] if card.place else [],
        }
        with self._driver.session(database=self._database) as session:
            for left in reversed(range(_WRITE_TRIES)):
                try:
                    session.execute_write(_write, values)
                    return
                except ConstraintError:
                    # Another worker made the same topic, person or card at this moment. The
                    # driver repeats other conflicts, but not this one.
                    if not left:
                        raise
                    time.sleep(random.uniform(0.05, 0.3))

    def remove(self, card_id: UUID) -> None:
        self._prepare()
        self._change("MATCH (c:Item {id: $id}) DETACH DELETE c", id=str(card_id))

    def remove_project(self, project_id: UUID) -> None:
        self._prepare()
        for query in (
            "MATCH (n:Item {project: $project}) WITH n LIMIT 1000 DETACH DELETE n RETURN count(*) AS n",
            "MATCH (n:Person {project: $project}) WITH n LIMIT 1000 DETACH DELETE n RETURN count(*) AS n",
            "MATCH (n:Topic {project: $project}) WITH n LIMIT 1000 DETACH DELETE n RETURN count(*) AS n",
            "MATCH (n:Place {project: $project}) WITH n LIMIT 1000 DETACH DELETE n RETURN count(*) AS n",
        ):
            while self._change(query, project=str(project_id))[0]["n"]:
                pass

    # --- read ---

    def item_ids(self, project_id: UUID, after: UUID | None, limit: int) -> list[UUID]:
        rows = self._read(
            "MATCH (c:Item {project: $project}) WHERE c.id > $after "
            "RETURN c.id AS id ORDER BY id LIMIT $limit",
            project=str(project_id),
            after=str(after or ""),
            limit=limit,
        )
        return [UUID(row["id"]) for row in rows]

    def links(self, project_id: UUID, card_ids: Iterable[UUID]) -> list[Link]:
        """Direct connections, in both directions."""
        rows = self._read(
            "UNWIND $ids AS id MATCH (a:Item {id: id})-[r:CONNECTED]-(b:Item) "
            "WHERE a.project = $project AND b.project = $project "
            "RETURN a.id AS card, b.id AS other, r.kind AS kind, r.found_by AS found_by, "
            "startNode(r).id = a.id AS outgoing "
            "ORDER BY card, other, kind LIMIT $limit",
            ids=[str(card_id) for card_id in card_ids],
            project=str(project_id),
            limit=MAX_FOUND,
        )
        return [
            Link(UUID(r["card"]), UUID(r["other"]), r["kind"], r["found_by"], r["outgoing"])
            for r in rows
        ]

    def sharing(self, project_id: UUID, card_id: UUID) -> list[UUID]:
        """Cards with a topic or person of this card. Those that share the most come first."""
        rows = self._read(
            "MATCH (a:Item {id: $id})-[:ABOUT|BY]->(s)<-[:ABOUT|BY]-(b:Item) "
            "WHERE a.project = $project AND b.project = $project AND b.id <> a.id "
            "RETURN b.id AS id, count(DISTINCT s) AS shared "
            "ORDER BY shared DESC, id LIMIT $limit",
            id=str(card_id),
            project=str(project_id),
            limit=MAX_FOUND,
        )
        return [UUID(row["id"]) for row in rows]

    # --- helpers ---

    def _prepare(self) -> None:
        with self._lock:
            if self._prepared:
                return
            for label in ("Item", "Person", "Topic", "Place"):
                self._change(
                    f"CREATE CONSTRAINT {label.lower()}_id IF NOT EXISTS "
                    f"FOR (n:{label}) REQUIRE n.id IS UNIQUE"
                )
                self._change(
                    f"CREATE INDEX {label.lower()}_project IF NOT EXISTS "
                    f"FOR (n:{label}) ON (n.project)"
                )
            self._prepared = True

    def _change(self, query: str, **values: Any) -> list[dict[str, Any]]:
        with self._driver.session(database=self._database) as session:
            return session.run(query, values).data()

    def _read(self, query: LiteralString, **values: Any) -> list[dict[str, Any]]:
        with self._driver.session(database=self._database) as session:
            return session.execute_read(lambda tx: tx.run(query, values).data())


def _shared(project: str, source: str, key: str) -> str:
    """People, topics and places belong to one project too."""
    return f"{project}/{source}/{key}"


def _write(tx: ManagedTransaction, values: dict[str, Any]) -> None:
    tx.run(
        "MERGE (c:Item {id: $id}) SET c.project = $project, c.kind = $kind "
        "WITH c OPTIONAL MATCH (c)-[r]->() DELETE r",
        values,
    ).consume()
    # A card that is not written yet gets its details when its own job runs.
    tx.run(
        "UNWIND $to AS t MATCH (c:Item {id: $id}) MERGE (o:Item {id: t.id}) "
        "SET o.project = $project "
        "CREATE (c)-[:CONNECTED {kind: t.kind, found_by: t.found_by}]->(o)",
        values,
    ).consume()
    for name, label, relation in (
        ("people", "Person", "BY"),
        ("topics", "Topic", "ABOUT"),
        ("places", "Place", "IN"),
    ):
        tx.run(
            f"UNWIND ${name} AS key MATCH (c:Item {{id: $id}}) MERGE (n:{label} {{id: key}}) "
            f"SET n.project = $project MERGE (c)-[:{relation}]->(n)",
            values,
        ).consume()
