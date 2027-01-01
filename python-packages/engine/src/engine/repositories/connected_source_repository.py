from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, exists, func, or_, select, update
from sqlalchemy.orm import Session

from engine.models import ConnectedSource, ConnectedSourceItem

# A paused source is skipped by the scheduler (see `list_due`).
PAUSED_STATUS = "paused"
OWNER_LEFT_REASON = (
    "Paused because the person who connected this source left the project. "
    "Reconnect the folder with your own Google account to keep syncing."
)

# A source still "syncing" this long after its last update was interrupted, for example
# by a worker restart. Keep it well above the worker's 10 minute request limit in cloud.
INTERRUPTED_SYNC_AFTER = timedelta(hours=1)

# Sharing lists are read again every hour. The checks for due folders run every 5 minutes.
ACCESS_CHECK_AFTER = timedelta(minutes=50)


class ConnectedSourceRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def add(self, source: ConnectedSource) -> None:
        self._s.add(source)

    def get(self, project_id: UUID, source_id: UUID) -> ConnectedSource | None:
        return self._s.execute(
            select(ConnectedSource).where(
                ConnectedSource.id == source_id,
                ConnectedSource.project_id == project_id,
            )
        ).scalar_one_or_none()

    def get_by_id(self, source_id: UUID) -> ConnectedSource | None:
        return self._s.get(ConnectedSource, source_id)

    def lock(self, project_id: UUID, source_id: UUID) -> ConnectedSource | None:
        """Read the current row and hold it until commit."""
        return self._s.execute(
            select(ConnectedSource)
            .where(ConnectedSource.id == source_id, ConnectedSource.project_id == project_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()

    def exists(self, source_id: UUID) -> bool:
        return (
            self._s.execute(
                select(ConnectedSource.id).where(ConnectedSource.id == source_id)
            ).scalar_one_or_none()
            is not None
        )

    def list_by_project(self, project_id: UUID) -> list[ConnectedSource]:
        return list(
            self._s.execute(
                select(ConnectedSource)
                .where(ConnectedSource.project_id == project_id)
                .order_by(ConnectedSource.created_at.desc())
            ).scalars()
        )

    def list_with_access(
        self, project_id: UUID, *, owner_user_id: UUID | None = None
    ) -> list[ConnectedSource]:
        """The project's sources that still store credentials."""
        query = select(ConnectedSource).where(
            ConnectedSource.project_id == project_id,
            ConnectedSource.encrypted_credentials.is_not(None),
        )
        if owner_user_id is not None:
            query = query.where(ConnectedSource.owner_user_id == owner_user_id)
        return list(self._s.execute(query).scalars())

    def list_paused_with_access(self) -> list[ConnectedSource]:
        return list(
            self._s.execute(
                select(ConnectedSource).where(
                    ConnectedSource.status == PAUSED_STATUS,
                    ConnectedSource.encrypted_credentials.is_not(None),
                )
            ).scalars()
        )

    def count_with_access(self, provider: str) -> int:
        """Sources in all projects that still store credentials for this provider."""
        return self._s.execute(
            select(func.count())
            .select_from(ConnectedSource)
            .where(
                ConnectedSource.provider == provider,
                ConnectedSource.encrypted_credentials.is_not(None),
            )
        ).scalar_one()

    def is_account_in_use(
        self, *, provider: str, account_id: str | None, owner_user_id: UUID
    ) -> bool:
        """Whether any source, in any project and connected by anyone, still stores
        credentials for this provider account. Where the account is unknown, every
        source of the same person counts."""
        source_account = ConnectedSource.provider_metadata["account_id"].as_string()
        same_owner = ConnectedSource.owner_user_id == owner_user_id
        return self._s.execute(
            select(
                exists().where(
                    ConnectedSource.provider == provider,
                    ConnectedSource.encrypted_credentials.is_not(None),
                    same_owner
                    if account_id is None
                    else or_(
                        source_account == account_id, and_(source_account.is_(None), same_owner)
                    ),
                )
            )
        ).scalar_one()

    def list_due(self, now: datetime) -> list[ConnectedSource]:
        """Sources whose sync time has come, also after a failed sync, and any whose sync was
        interrupted."""
        return list(
            self._s.execute(
                select(ConnectedSource)
                .where(
                    or_(
                        and_(
                            ConnectedSource.status.in_(["active", "error"]),
                            ConnectedSource.next_sync_at.is_not(None),
                            ConnectedSource.next_sync_at <= now,
                        ),
                        and_(
                            ConnectedSource.status == "syncing",
                            ConnectedSource.updated_at <= now - INTERRUPTED_SYNC_AFTER,
                        ),
                    )
                )
                .order_by(ConnectedSource.next_sync_at.asc())
            ).scalars()
        )

    def list_access_due(self, now: datetime) -> list[ConnectedSource]:
        """Sources in use whose sharing lists were not read for a while."""
        return list(
            self._s.execute(
                select(ConnectedSource).where(
                    ConnectedSource.status == "active",
                    ConnectedSource.encrypted_credentials.is_not(None),
                    or_(
                        ConnectedSource.access_checked_at.is_(None),
                        ConnectedSource.access_checked_at <= now - ACCESS_CHECK_AFTER,
                    ),
                )
            ).scalars()
        )

    def list_with_change_log(self) -> list[ConnectedSource]:
        """Sources in use that know since when to ask the provider for changes."""
        rows = self._s.execute(
            select(ConnectedSource).where(
                ConnectedSource.status == "active",
                ConnectedSource.encrypted_credentials.is_not(None),
            )
        ).scalars()
        return [row for row in rows if "changes" in row.provider_metadata]

    def pause_owned_by(self, *, project_id: UUID, owner_user_id: UUID, reason: str) -> int:
        """Pause every source in the project that this user connected, and forget its
        credentials. Returns the number of sources changed. Synced files stay."""
        result = self._s.execute(
            update(ConnectedSource)
            .where(
                ConnectedSource.project_id == project_id,
                ConnectedSource.owner_user_id == owner_user_id,
                or_(
                    ConnectedSource.status != PAUSED_STATUS,
                    ConnectedSource.encrypted_credentials.is_not(None),
                ),
            )
            .values(
                status=PAUSED_STATUS,
                last_error=reason,
                encrypted_credentials=None,
                credential_metadata={},
            )
        )
        return result.rowcount or 0

    def delete(self, source: ConnectedSource) -> None:
        self._s.delete(source)


class ConnectedSourceItemRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def add(self, item: ConnectedSourceItem) -> None:
        self._s.add(item)

    def get_by_external_id(
        self,
        connected_source_id: UUID,
        external_id: str,
    ) -> ConnectedSourceItem | None:
        return self._s.execute(
            select(ConnectedSourceItem).where(
                ConnectedSourceItem.connected_source_id == connected_source_id,
                ConnectedSourceItem.external_id == external_id,
            )
        ).scalar_one_or_none()

    def get(
        self,
        project_id: UUID,
        connected_source_id: UUID,
        item_id: UUID,
    ) -> ConnectedSourceItem | None:
        return self._s.execute(
            select(ConnectedSourceItem).where(
                ConnectedSourceItem.project_id == project_id,
                ConnectedSourceItem.connected_source_id == connected_source_id,
                ConnectedSourceItem.id == item_id,
            )
        ).scalar_one_or_none()

    def folders_with_files(self, connected_source_id: UUID) -> set[str]:
        """External ids of the folders that hold a file this session may read, at any depth.
        The root of the source is one of them."""
        rows = self._s.execute(
            select(
                ConnectedSourceItem.external_id,
                ConnectedSourceItem.parent_external_id,
                ConnectedSourceItem.item_type,
            ).where(
                ConnectedSourceItem.connected_source_id == connected_source_id,
                ConnectedSourceItem.sync_status != "deleted",
            )
        ).all()
        parents = {row.external_id: row.parent_external_id for row in rows}
        found: set[str] = set()
        for row in rows:
            folder = row.parent_external_id if row.item_type != "folder" else None
            while folder and folder not in found:
                found.add(folder)
                folder = parents.get(folder)
        return found

    def sources_with_files(self, project_id: UUID) -> set[UUID]:
        """Sources that hold a file this session may read."""
        return set(
            self._s.scalars(
                select(ConnectedSourceItem.connected_source_id)
                .where(
                    ConnectedSourceItem.project_id == project_id,
                    ConnectedSourceItem.item_type != "folder",
                    ConnectedSourceItem.sync_status != "deleted",
                )
                .distinct()
            )
        )

    def modified_at_by_files(self, file_ids: list[UUID]) -> dict[UUID, datetime]:
        """When the source last changed each file. Files without that date are left out."""
        if not file_ids:
            return {}
        rows = self._s.execute(
            select(ConnectedSourceItem.file_id, ConnectedSourceItem.external_modified_at).where(
                ConnectedSourceItem.file_id.in_(file_ids),
                ConnectedSourceItem.external_modified_at.is_not(None),
            )
        )
        return {file_id: modified_at for file_id, modified_at in rows}

    def get_by_file_id(self, file_id: UUID) -> ConnectedSourceItem | None:
        return self._s.execute(
            select(ConnectedSourceItem).where(ConnectedSourceItem.file_id == file_id)
        ).scalar_one_or_none()

    def list_children(
        self,
        connected_source_id: UUID,
        parent_external_id: str,
        *,
        item_type: str | None = None,
        active_only: bool = True,
    ) -> list[ConnectedSourceItem]:
        stmt = select(ConnectedSourceItem).where(
            ConnectedSourceItem.connected_source_id == connected_source_id,
            ConnectedSourceItem.parent_external_id == parent_external_id,
        )
        if item_type is not None:
            stmt = stmt.where(ConnectedSourceItem.item_type == item_type)
        if active_only:
            stmt = stmt.where(
                ConnectedSourceItem.sync_status != "deleted",
                ConnectedSourceItem.trashed.is_(False),
            )
        stmt = stmt.order_by(
            ConnectedSourceItem.ignored_at.asc().nullsfirst(),
            ConnectedSourceItem.name.asc(),
        )
        return list(self._s.execute(stmt).scalars())

    def list_by_source(self, connected_source_id: UUID) -> list[ConnectedSourceItem]:
        return list(
            self._s.execute(
                select(ConnectedSourceItem).where(
                    ConnectedSourceItem.connected_source_id == connected_source_id,
                )
            ).scalars()
        )
