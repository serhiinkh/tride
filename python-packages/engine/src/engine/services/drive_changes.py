"""What an entry of the Google Drive change log means for a connected folder.

The log covers the whole Drive of a person, and says nothing about files below a folder that
was moved. So it only decides when a normal sync runs, and never changes files itself."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from enum import IntEnum
from uuid import UUID

from engine.connectors import AccessEntry, ConnectorChange
from engine.models import ConnectedSourceItem


class Reaction(IntEnum):
    NOTHING = 0
    # Only the text changed, so people may still be writing.
    SYNC_WHEN_QUIET = 1
    SYNC_NOW = 2


def reaction_to(
    changes: Iterable[ConnectorChange],
    *,
    root_external_id: str,
    items: Mapping[str, ConnectedSourceItem],
    saved_access: Callable[[UUID], Collection[AccessEntry]],
) -> Reaction:
    """The strongest reaction that any of the changes needs."""
    folders = {root_external_id} | {
        item.external_id
        for item in items.values()
        if item.item_type == "folder" and item.sync_status != "deleted"
    }
    strongest = Reaction.NOTHING
    for change in changes:
        strongest = max(
            strongest, _reaction(change, root_external_id, items, folders, saved_access)
        )
        if strongest == Reaction.SYNC_NOW:
            break
    return strongest


def _reaction(
    change: ConnectorChange,
    root_external_id: str,
    items: Mapping[str, ConnectedSourceItem],
    folders: set[str],
    saved_access: Callable[[UUID], Collection[AccessEntry]],
) -> Reaction:
    item = items.get(change.external_id)
    # Tride remembers files that left the folder. Changes to them elsewhere do not matter.
    in_use = item is not None and item.sync_status != "deleted"
    if change.external_id == root_external_id:
        return Reaction.SYNC_NOW if change.removed else Reaction.NOTHING
    if change.removed:
        return Reaction.SYNC_NOW if in_use else Reaction.NOTHING
    if not in_use:
        is_listed = change.is_folder or change.file is not None
        is_inside = any(parent in folders for parent in change.parent_external_ids)
        return Reaction.SYNC_NOW if is_listed and is_inside else Reaction.NOTHING
    if item.parent_external_id not in change.parent_external_ids or item.name != change.name:
        return Reaction.SYNC_NOW
    file = change.file
    if file is None:
        return Reaction.NOTHING
    if item.file_id and set(file.access or ()) != set(saved_access(item.file_id)):
        return Reaction.SYNC_NOW
    if item.ignored_at is not None or item.sync_status == "unsupported":
        return Reaction.NOTHING
    if (file.external_modified_at, file.checksum) != (item.external_modified_at, item.checksum):
        return Reaction.SYNC_WHEN_QUIET
    # For example a comment or a star. Google gives the file a new version for those too.
    return Reaction.NOTHING
