"""Which files a session may read.

Uploaded files belong to the whole project. A connected file is visible only to people who can
open it at its provider (D-099): it is shared with their email, their domain, a group they are in
or everyone, and Tride read that list in the last 7 days. The person who connected the folder
always sees it.

A card of a document has the readers of its file. A card of a ticket or chat thread is visible only
to people who could open it at its source in the last 7 days (`card_readers`).

The rule is added here to every ORM read of a session that has a reader, so a new query cannot
forget it. The API gives each request a reader. The worker has none and reads everything.
Two things are not covered: SQL written as text, which must ask for the visible ids first
(see `TextMatchRepository`), and writes, which must start from a row that was read.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, event, exists, false, func, or_, select
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from engine.models import (
    AccessGroup,
    AccessGroupMember,
    Card,
    CardConnection,
    CardReader,
    Chunk,
    ConnectedSource,
    ConnectedSourceItem,
    DocumentMetadata,
    File,
    FileAccess,
    FileNote,
    ProjectChange,
    StoreFile,
    SuggestedUpdate,
    TicketChunk,
    TicketText,
    User,
)

# Without a newer check nobody knows whether a file is still shared, so it is hidden.
ACCESS_VALID_FOR = timedelta(days=7)

_READER = "reader"
# For a statement that joins `File` itself. The rule is then applied once instead of for each
# table, which matters for search.
JOINS_FILE = "joins_file"


@dataclass(frozen=True)
class Reader:
    """`None` stands for nobody, who sees only uploaded files."""

    user_id: UUID | None = None
    project_id: UUID | None = None


NOBODY = Reader()


def read_as(session: Session, reader: Reader) -> None:
    session.info[_READER] = reader


def read_like(session: Session, other: Session) -> None:
    """Give `session` the reader of `other`."""
    if (reader := other.info.get(_READER)) is not None:
        read_as(session, reader)


@contextmanager
def all_files(session: Session) -> Iterator[None]:
    """For work on a whole folder or project. Never return what was read here to a person."""
    reader = session.info.pop(_READER, None)
    try:
        yield
    finally:
        if reader is not None:
            session.info[_READER] = reader


def sees_whole_source(session: Session, source: ConnectedSource) -> bool:
    reader = session.info.get(_READER)
    return reader is None or (
        source.owner_user_id == reader.user_id
        and source.status != "paused"
        and source.taken_over_at is None
    )


def is_connected_by_reader(session: Session, source: ConnectedSource) -> bool:
    reader = session.info.get(_READER)
    return reader is None or source.owner_user_id == reader.user_id


@event.listens_for(Session, "do_orm_execute")
def _hide_files(state: ORMExecuteState) -> None:
    reader = state.session.info.get(_READER)
    # A column load refreshes a row that was already read.
    if reader is None or not state.is_select or state.is_column_load:
        return
    rules = _rules(reader)
    if state.execution_options.get(JOINS_FILE):
        rules = {File: rules[File]}
    state.statement = state.statement.options(
        *(with_loader_criteria(model, rule, include_aliases=True) for model, rule in rules.items())
    )


# Tables, not models, so that the rules are not applied to themselves.
_files = File.__table__.alias("reader_files")
_items = ConnectedSourceItem.__table__.alias("reader_items")
_sources = ConnectedSource.__table__.alias("reader_sources")
_access = FileAccess.__table__.alias("reader_access")
_groups = AccessGroup.__table__.alias("reader_groups")
_members = AccessGroupMember.__table__.alias("reader_group_members")
_users = User.__table__.alias("reader_users")
_cards = Card.__table__.alias("reader_cards")
_card_readers = CardReader.__table__.alias("reader_card_readers")
_attachments = StoreFile.__table__.alias("reader_store_files")
_syncs = ProjectChange.__table__.alias("reader_syncs")


def _rules(reader: Reader) -> dict[type, ColumnElement[bool]]:
    visible = select(_files.c.id).where(_can_read(reader, _files.c))
    if reader.project_id is not None:
        visible = visible.where(_files.c.project_id == reader.project_id)
    return {
        # Directly on its columns and without the project. Otherwise PostgreSQL can choose a very
        # slow way to join it, until it has counted the rows of a large sync.
        File: _can_read(reader, File),
        StoreFile: StoreFile.file_id.in_(visible),
        Chunk: Chunk.store_file_id.in_(
            select(_attachments.c.id).where(_attachments.c.file_id.in_(visible))
        ),
        DocumentMetadata: DocumentMetadata.file_id.in_(visible),
        FileNote: FileNote.file_id.in_(visible),
        SuggestedUpdate: SuggestedUpdate.target_file_id.in_(visible),
        Card: _can_read_card(reader, visible, Card),
        CardConnection: and_(
            _is_visible_card(reader, visible, CardConnection.from_card_id),
            _is_visible_card(reader, visible, CardConnection.to_card_id),
        ),
        TicketText: _sees_ticket(reader, TicketText.card_id),
        TicketChunk: _sees_ticket(reader, TicketChunk.card_id),
        # Folder names are filtered by `ConnectedSourceItemRepository.folders_with_files`.
        ConnectedSourceItem: or_(
            ConnectedSourceItem.item_type == "folder",
            ConnectedSourceItem.file_id.in_(visible),
        ),
        # The history of a deleted file stays, unless it came from a connected folder.
        ProjectChange: or_(
            ProjectChange.file_id.in_(visible),
            and_(
                ProjectChange.file_id.not_in(select(_files.c.id)),
                ProjectChange.file_id.not_in(
                    select(_syncs.c.file_id).where(
                        _syncs.c.via == "sync", _syncs.c.project_id == reader.project_id
                    )
                ),
            ),
        ),
    }


def _is_visible_card(reader: Reader, visible_files: Any, card_id: Any) -> ColumnElement[bool]:
    """For the card of each row. A list of all visible cards could be very long. As a value
    and not as `exists`, which PostgreSQL would turn into that list again."""
    query = select(_can_read_card(reader, visible_files, _cards.c)).where(_cards.c.id == card_id)
    if reader.project_id is not None:
        query = query.where(_cards.c.project_id == reader.project_id)
    return func.coalesce(query.correlate(CardConnection).scalar_subquery(), False)


def _can_read_card(reader: Reader, visible_files: Any, card: Any) -> ColumnElement[bool]:
    """`card` has the columns of a card: the model or an alias of its table."""
    of_visible_file = card.file_id.in_(visible_files)
    return or_(of_visible_file, and_(card.file_id.is_(None), _sees_ticket(reader, card.id)))


def _sees_ticket(reader: Reader, card_id: Any) -> ColumnElement[bool]:
    """Asked for each row, because a person can see very many and a query needs only a few."""
    if reader.user_id is None:
        return false()
    return exists().where(
        _card_readers.c.card_id == card_id,
        _card_readers.c.user_id == reader.user_id,
        _card_readers.c.checked_at > datetime.now(timezone.utc) - ACCESS_VALID_FOR,
    )


def _can_read(reader: Reader, file: Any) -> ColumnElement[bool]:
    """`file` has the columns of a file: the model or an alias of its table."""
    uploaded = file.source_type == "direct_upload"
    if reader.user_id is None:
        return uploaded

    # None of these depend on the file, so the database works out each list only once.
    connected_by_reader = (
        select(_items.c.file_id)
        .select_from(_items.join(_sources, _sources.c.id == _items.c.connected_source_id))
        .where(
            _items.c.file_id.is_not(None),
            _sources.c.owner_user_id == reader.user_id,
            _sources.c.status != "paused",
            # Someone who took the folder over sees what their own account has found.
            or_(
                _sources.c.taken_over_at.is_(None),
                _items.c.last_seen_at >= _sources.c.taken_over_at,
            ),
        )
    )
    now = datetime.now(timezone.utc)
    address = (
        select(func.lower(_users.c.email)).where(_users.c.id == reader.user_id).scalar_subquery()
    )
    ending = func.substr(address, func.length(address) - func.length(_access.c.value))
    member_ending = func.substr(address, func.length(address) - func.length(_members.c.value))
    groups = (
        select(_members.c.group_email)
        .select_from(_members.join(_groups, _groups.c.email == _members.c.group_email))
        .where(
            _groups.c.checked_at > now - ACCESS_VALID_FOR,
            or_(
                and_(_members.c.kind == "user", _members.c.value == address),
                and_(_members.c.kind == "domain", member_ending == "@" + _members.c.value),
            ),
        )
    )
    shared_with_reader = select(_access.c.file_id).where(
        or_(_access.c.expires_at.is_(None), _access.c.expires_at > now),
        or_(
            _access.c.kind == "anyone",
            and_(_access.c.kind == "user", _access.c.value == address),
            and_(_access.c.kind == "domain", ending == "@" + _access.c.value),
            and_(_access.c.kind == "group", _access.c.value.in_(groups)),
        ),
    )
    return or_(
        uploaded,
        file.id.in_(connected_by_reader),
        and_(
            file.access_checked_at > now - ACCESS_VALID_FOR,
            file.id.in_(shared_with_reader),
        ),
    )
