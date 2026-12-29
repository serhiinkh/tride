"""Finds every line that matches a pattern in the text extracted from a project's files."""

from uuid import UUID

from sqlalchemy import Uuid, bindparam, func, select, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.engine import Row
from sqlalchemy.orm import Session

from engine.models import File, StoreFile

# PostgreSQL does all the matching, so `statement_timeout` also stops a slow pattern.
# A chunk repeats the titles and column names of the chunk before it at its start.
# `copied` is the number of those lines, so that a title counts as one match.
_MATCHED_LINES = r"""
    WITH hits AS MATERIALIZED (
        SELECT c.id, c.store_file_id, c.ordinal, c.page_no, c.content, sf.file_id, f.filename
        FROM chunks c
        JOIN store_files sf ON sf.id = c.store_file_id
        JOIN files f ON f.id = sf.file_id
        WHERE c.project_id = :project_id
          AND f.archived_at IS NULL
          AND f.id = ANY (:visible)
          AND (CAST(:file_id AS uuid) IS NULL OR f.id = CAST(:file_id AS uuid))
          AND strpos(lower(f.filename), lower(:filename)) > 0
          AND regexp_like(c.content, :pattern, :flags)
    ),
    matches AS MATERIALIZED (
        SELECT h.*, l.line, l.number
        FROM hits h
        CROSS JOIN LATERAL string_to_table(h.content, E'\n') WITH ORDINALITY AS l(line, number)
        LEFT JOIN chunks before
          ON before.store_file_id = h.store_file_id AND before.ordinal = h.ordinal - 1
        CROSS JOIN LATERAL (
            SELECT coalesce(min(o.number) - 1, 0) AS copied
            FROM string_to_table(h.content, E'\n') WITH ORDINALITY AS o(line, number)
            WHERE before.id IS NULL
               OR o.line <> ALL (string_to_array(before.content, E'\n'))
        ) AS start
        WHERE regexp_like(l.line, :pattern, :flags) AND l.number > start.copied
    )
"""

_VISIBLE = bindparam("visible", type_=ARRAY(Uuid))

_LINES = text(
    _MATCHED_LINES
    + r"""
    SELECT id AS chunk_id, file_id, page_no,
           regexp_instr(line, :pattern, 1, 1, 0, :flags) AS position,
           length(line) AS length,
           substr(
               line,
               greatest(regexp_instr(line, :pattern, 1, 1, 0, :flags) - :before, 1),
               :width
           ) AS excerpt,
           left(line, :beginning) AS beginning,
           (SELECT count(*) FROM matches) AS total,
           (SELECT count(DISTINCT file_id) FROM matches) AS total_files
    FROM matches
    ORDER BY filename, file_id, ordinal, number
    LIMIT :limit
    """
).bindparams(_VISIBLE)

# A pattern with parentheses gives what they matched, otherwise the whole match.
_DIFFERENT_MATCHES = text(
    _MATCHED_LINES
    + r"""
    , found AS (
        SELECT m.file_id, part.value
        FROM matches m
        CROSS JOIN LATERAL regexp_matches(m.line, :pattern, :flags || 'g') AS r(parts)
        CROSS JOIN LATERAL (
            SELECT btrim(p.value) AS value
            FROM unnest(r.parts) WITH ORDINALITY AS p(value, number)
            WHERE btrim(p.value) <> ''
            ORDER BY p.number
            LIMIT 1
        ) AS part
    )
    SELECT left(mode() WITHIN GROUP (ORDER BY value), :width) AS value,
           count(DISTINCT file_id) AS files,
           count(*) AS matches,
           count(*) OVER () AS total
    FROM found
    GROUP BY CASE WHEN :ignore_case THEN lower(value) ELSE value END
    ORDER BY files DESC, matches DESC, value
    LIMIT :limit
    """
).bindparams(_VISIBLE)


class TextMatchRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def limit_time(self, milliseconds: int) -> None:
        """Until the end of the transaction."""
        self._s.execute(select(func.set_config("statement_timeout", str(milliseconds), True)))

    def _visible(self, project_id: UUID) -> list[UUID]:
        """The rule about who reads a file does not reach SQL written as text."""
        return list(
            self._s.scalars(
                select(File.id).where(File.project_id == project_id, File.archived_at.is_(None))
            )
        )

    def find(
        self,
        *,
        project_id: UUID,
        pattern: str,
        case_sensitive: bool,
        file_id: UUID | None,
        filename: str,
        limit: int,
        before: int,
        width: int,
        beginning: int,
    ) -> list[Row]:
        return list(
            self._s.execute(
                _LINES,
                {
                    "visible": self._visible(project_id),
                    "project_id": project_id,
                    "pattern": pattern,
                    # n: `^`, `$` and `.` work on single lines.
                    "flags": "n" if case_sensitive else "ni",
                    "file_id": file_id,
                    "filename": filename,
                    "limit": limit,
                    "before": before,
                    "width": width,
                    "beginning": beginning,
                },
            )
        )

    def find_different(
        self,
        *,
        project_id: UUID,
        pattern: str,
        case_sensitive: bool,
        file_id: UUID | None,
        filename: str,
        limit: int,
        width: int,
    ) -> list[Row]:
        return list(
            self._s.execute(
                _DIFFERENT_MATCHES,
                {
                    "visible": self._visible(project_id),
                    "project_id": project_id,
                    "pattern": pattern,
                    "flags": "n" if case_sensitive else "ni",
                    "ignore_case": not case_sensitive,
                    "file_id": file_id,
                    "filename": filename,
                    "limit": limit,
                    "width": width,
                },
            )
        )

    def count_files_without_text(
        self, *, project_id: UUID, file_id: UUID | None, filename: str
    ) -> int:
        """Active files that are still being processed, failed, or were never attached."""
        ready = select(StoreFile.file_id).where(
            StoreFile.project_id == project_id, StoreFile.status == "completed"
        )
        query = (
            select(func.count())
            .select_from(File)
            .where(File.project_id == project_id, File.archived_at.is_(None), File.id.not_in(ready))
        )
        if file_id is not None:
            query = query.where(File.id == file_id)
        if filename:
            query = query.where(func.strpos(func.lower(File.filename), filename.lower()) > 0)
        return int(self._s.execute(query).scalar_one())
