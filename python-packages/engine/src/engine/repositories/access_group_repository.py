from collections.abc import Iterable
from datetime import datetime

from sqlalchemy import delete, exists, func, or_, select
from sqlalchemy.orm import Session

from engine.models import AccessGroup, AccessGroupMember, FileAccess, GroupConnection

_SHARED_WITH = select(FileAccess.value).where(FileAccess.kind == "group")


class AccessGroupRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def connection(self, provider: str, *, lock: bool = False) -> GroupConnection | None:
        statement = select(GroupConnection).where(GroupConnection.provider == provider)
        if lock:
            statement = statement.with_for_update().execution_options(populate_existing=True)
        return self._s.scalar(statement)

    def is_due(self, provider: str, *, checked_before: datetime) -> bool:
        """Connected, and last checked before this time or not at all."""
        return bool(
            self._s.scalar(
                select(
                    exists().where(
                        GroupConnection.provider == provider,
                        or_(
                            GroupConnection.checked_at.is_(None),
                            GroupConnection.checked_at <= checked_before,
                        ),
                    )
                )
            )
        )

    def add_connection(self, connection: GroupConnection) -> None:
        self._s.add(connection)

    def shared_groups(self) -> list[str]:
        """Groups that a connected file is shared with, in any project."""
        return list(self._s.scalars(_SHARED_WITH.distinct().order_by(FileAccess.value)))

    def has_new_groups(self) -> bool:
        known = select(AccessGroup.email)
        return bool(
            self._s.scalar(select(exists(_SHARED_WITH.where(FileAccess.value.not_in(known)))))
        )

    def count_unreadable(self) -> int:
        return self._s.scalar(
            select(func.count())
            .select_from(AccessGroup)
            .where(AccessGroup.readable.is_(False), AccessGroup.email.in_(_SHARED_WITH))
        )

    def save_group(
        self, email: str, members: Iterable[tuple[str, str]] | None, checked_at: datetime
    ) -> None:
        """The whole list, so a person who left the group is gone here too. `None` stands for a
        group that cannot be read."""
        self._s.execute(delete(AccessGroupMember).where(AccessGroupMember.group_email == email))
        group = self._s.get(AccessGroup, email)
        if group is None:
            group = AccessGroup(email=email)
            self._s.add(group)
        group.readable = members is not None
        group.checked_at = checked_at
        self._s.flush()
        self._s.add_all(
            AccessGroupMember(group_email=email, kind=kind, value=value)
            for kind, value in set(members or ())
        )
        self._s.flush()

    def forget_unused_groups(self) -> None:
        unused = select(AccessGroup.email).where(AccessGroup.email.not_in(_SHARED_WITH))
        self._delete(unused)

    def forget_all(self, connection: GroupConnection) -> None:
        self._delete(select(AccessGroup.email))
        self._s.delete(connection)

    def _delete(self, emails) -> None:
        options = {"synchronize_session": False}
        self._s.execute(
            delete(AccessGroupMember).where(AccessGroupMember.group_email.in_(emails)),
            execution_options=options,
        )
        self._s.execute(
            delete(AccessGroup).where(AccessGroup.email.in_(emails)), execution_options=options
        )
