from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.models import Store


class StoreRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def find_by_project_and_id(
        self, project_id: UUID, store_id: UUID
    ) -> Store | None:
        return self._s.execute(
            select(Store).where(Store.id == store_id, Store.project_id == project_id)
        ).scalar_one_or_none()

    def get_default_for_project(self, project_id: UUID) -> Store | None:
        return self._s.execute(
            select(Store).where(
                Store.project_id == project_id, Store.is_default.is_(True)
            )
        ).scalar_one_or_none()

    def list_by_project(self, project_id: UUID) -> list[Store]:
        return list(
            self._s.execute(
                select(Store)
                .where(Store.project_id == project_id)
                .order_by(Store.created_at.desc())
            ).scalars()
        )

    def find_existing_ids(self, project_id: UUID, ids: Iterable[UUID]) -> set[UUID]:
        rows = self._s.execute(
            select(Store.id).where(
                Store.project_id == project_id, Store.id.in_(list(ids))
            )
        ).scalars()
        return set(rows)

    def add(self, store: Store) -> None:
        self._s.add(store)

    def delete(self, store: Store) -> None:
        self._s.delete(store)
