"""BeadSummary dataclass and backends for Choo Choo Ralph runner."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import aiosqlite

logger = logging.getLogger(__name__)

# NOTE: The issues table has no parent_id column. Parent-child relationships
# live in the dependencies table (type='parent-child', depends_on_id=parent).
_READY_QUERY = """\
SELECT i.id, i.title, i.status, i.assignee, i.priority,
       d.depends_on_id AS parent_id, i.issue_type
FROM issues i
LEFT JOIN dependencies d
  ON d.issue_id = i.id AND d.type = 'parent-child'
WHERE i.status = 'open'
  AND i.assignee = ?
  AND i.id NOT IN (SELECT issue_id FROM blocked_issues_cache)
ORDER BY i.priority ASC
LIMIT ?
"""

_IN_PROGRESS_QUERY = """\
SELECT i.id, i.title, i.status, i.assignee, i.priority,
       d.depends_on_id AS parent_id, i.issue_type
FROM issues i
LEFT JOIN dependencies d
  ON d.issue_id = i.id AND d.type = 'parent-child'
WHERE i.status = 'in_progress'
  AND i.assignee = ?
ORDER BY i.priority ASC
"""

_BLOCKED_QUERY = """\
SELECT i.id, i.title, i.status, i.assignee, i.priority,
       d.depends_on_id AS parent_id, i.issue_type
FROM issues i
LEFT JOIN dependencies d
  ON d.issue_id = i.id AND d.type = 'parent-child'
WHERE i.status = 'blocked'
  AND i.assignee = ?
ORDER BY i.priority ASC
"""

_LABELS_QUERY = """\
SELECT label FROM labels WHERE issue_id = ?
"""

# ---------------------------------------------------------------------------
# New queries for v2 runner-driven orchestration
# ---------------------------------------------------------------------------

_DETAIL_QUERY = """\
SELECT i.id, i.title, i.description, i.acceptance_criteria,
       i.status, i.assignee, i.priority,
       d.depends_on_id AS parent_id, i.issue_type
FROM issues i
LEFT JOIN dependencies d
  ON d.issue_id = i.id AND d.type = 'parent-child'
WHERE i.id = ?
"""

_CHILDREN_QUERY = """\
SELECT i.id, i.title, i.description, i.acceptance_criteria,
       i.status, i.assignee, i.priority, i.issue_type
FROM issues i
JOIN dependencies d
  ON d.issue_id = i.id AND d.type = 'parent-child'
WHERE d.depends_on_id = ?
ORDER BY i.priority ASC
"""

_READY_EPICS_QUERY = """\
SELECT i.id, i.title, i.description, i.acceptance_criteria,
       i.status, i.assignee, i.priority,
       d.depends_on_id AS parent_id, i.issue_type
FROM issues i
LEFT JOIN dependencies d
  ON d.issue_id = i.id AND d.type = 'parent-child'
WHERE i.status = 'open'
  AND i.assignee = ?
  AND i.issue_type = 'epic'
  AND i.id NOT IN (SELECT issue_id FROM blocked_issues_cache)
ORDER BY i.priority ASC
LIMIT 1
"""


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BeadSummary:
    """Summary representation of a bead (issue) from the Beads tracker."""

    id: str
    title: str
    status: str
    assignee: str | None
    priority: int
    parent_id: str | None
    labels: list[str]
    issue_type: str


@dataclass(frozen=True)
class BeadDetail:
    """Full bead with description fields for prompt injection."""

    id: str
    title: str
    description: str
    acceptance_criteria: str
    status: str
    assignee: str | None
    priority: int
    parent_id: str | None
    labels: list[str]
    issue_type: str


@dataclass(frozen=True)
class EpicWithChildren:
    """An epic and its ordered child steps."""

    epic: BeadDetail
    children: list[BeadDetail] = field(default_factory=list)


# ---------------------------------------------------------------------------
# SQLite backend
# ---------------------------------------------------------------------------


class SQLiteBeadsBackend:
    """SQLite backend for querying and writing bead state.

    Opens ``.beads/beads.db`` and provides methods to query ready and
    in-progress tasks, fetch epic details with children, and perform
    write operations (update status, close, add comments/labels).

    Read-only operations use ``?mode=ro``; write operations open a
    separate read-write connection with short transactions.
    """

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = Path(db_path)

    def _uri(self, *, readonly: bool = True) -> str:
        """Return a SQLite URI for the database."""
        mode = "ro" if readonly else "rw"
        return f"file:{self._db_path}?mode={mode}"

    # -- label helper -------------------------------------------------------

    async def _fetch_labels(self, db: aiosqlite.Connection, issue_id: str) -> list[str]:
        """Fetch labels for a single issue."""
        cursor = await db.execute(_LABELS_QUERY, (issue_id,))
        rows = await cursor.fetchall()
        return [row[0] for row in rows]

    # -- summary helpers ----------------------------------------------------

    async def _rows_to_summaries(
        self, db: aiosqlite.Connection, rows: Iterable[aiosqlite.Row]
    ) -> list[BeadSummary]:
        """Convert raw rows into BeadSummary instances with labels."""
        summaries: list[BeadSummary] = []
        for row in rows:
            labels = await self._fetch_labels(db, row[0])
            summaries.append(
                BeadSummary(
                    id=row[0],
                    title=row[1],
                    status=row[2],
                    assignee=row[3],
                    priority=row[4],
                    parent_id=row[5],
                    labels=labels,
                    issue_type=row[6],
                )
            )
        return summaries

    # -- existing read methods ----------------------------------------------

    async def ready_tasks(self, assignee: str, limit: int = 100) -> list[BeadSummary]:
        """Return open, unblocked tasks for *assignee* ordered by priority."""
        if not self._db_path.exists():
            logger.warning("Beads database not found: %s", self._db_path)
            return []
        try:
            async with aiosqlite.connect(self._uri(), uri=True) as db:
                cursor = await db.execute(_READY_QUERY, (assignee, limit))
                rows = await cursor.fetchall()
                return await self._rows_to_summaries(db, rows)
        except Exception:
            logger.exception("Failed to query ready tasks from %s", self._db_path)
            return []

    async def in_progress_tasks(self, assignee: str) -> list[BeadSummary]:
        """Return in-progress tasks for *assignee*."""
        if not self._db_path.exists():
            logger.warning("Beads database not found: %s", self._db_path)
            return []
        try:
            async with aiosqlite.connect(self._uri(), uri=True) as db:
                cursor = await db.execute(_IN_PROGRESS_QUERY, (assignee,))
                rows = await cursor.fetchall()
                return await self._rows_to_summaries(db, rows)
        except Exception:
            logger.exception("Failed to query in-progress tasks from %s", self._db_path)
            return []

    async def blocked_tasks(self, assignee: str) -> list[BeadSummary]:
        """Return blocked tasks for *assignee*."""
        if not self._db_path.exists():
            logger.warning("Beads database not found: %s", self._db_path)
            return []
        try:
            async with aiosqlite.connect(self._uri(), uri=True) as db:
                cursor = await db.execute(_BLOCKED_QUERY, (assignee,))
                rows = await cursor.fetchall()
                return await self._rows_to_summaries(db, rows)
        except Exception:
            logger.exception("Failed to query blocked tasks from %s", self._db_path)
            return []

    def ready_count(self, assignee: str) -> int:
        """Synchronous ready count for BeadsClient protocol compatibility.

        This runs the async query in a blocking fashion.  For the runner
        loop this is acceptable because the query is fast and local.
        """
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            # We're inside an async context — use a helper to run the query
            # synchronously via a new connection to avoid nested event loops.
            return self._ready_count_sync(assignee)

        return len(asyncio.run(self.ready_tasks(assignee)))

    def _ready_count_sync(self, assignee: str) -> int:
        """Synchronous fallback using sqlite3 directly."""
        if not self._db_path.exists():
            return 0
        try:
            conn = sqlite3.connect(self._uri(), uri=True)
            try:
                cursor = conn.execute(
                    "SELECT COUNT(*) FROM issues "
                    "WHERE status = 'open' AND assignee = ? "
                    "AND id NOT IN (SELECT issue_id FROM blocked_issues_cache)",
                    (assignee,),
                )
                row = cursor.fetchone()
                return row[0] if row is not None else 0
            finally:
                conn.close()
        except Exception:
            logger.exception("Failed to count ready tasks from %s", self._db_path)
            return 0

    # -- new read methods (v2) ----------------------------------------------

    async def _row_to_detail(
        self, db: aiosqlite.Connection, row: aiosqlite.Row, *, has_parent: bool = True
    ) -> BeadDetail:
        """Convert a detail-query row into a BeadDetail."""
        labels = await self._fetch_labels(db, row[0])
        if has_parent:
            # Row layout: id, title, desc, ac, status, assignee, priority, parent_id, issue_type
            return BeadDetail(
                id=row[0],
                title=row[1],
                description=row[2] or "",
                acceptance_criteria=row[3] or "",
                status=row[4],
                assignee=row[5],
                priority=row[6],
                parent_id=row[7],
                labels=labels,
                issue_type=row[8],
            )
        # Children query has no parent_id column (it's implicit)
        return BeadDetail(
            id=row[0],
            title=row[1],
            description=row[2] or "",
            acceptance_criteria=row[3] or "",
            status=row[4],
            assignee=row[5],
            priority=row[6],
            parent_id=None,
            labels=labels,
            issue_type=row[7],
        )

    async def epic_with_children(self, epic_id: str) -> EpicWithChildren | None:
        """Fetch an epic and all its direct children.

        Returns ``None`` if the epic does not exist.
        """
        if not self._db_path.exists():
            return None
        try:
            async with aiosqlite.connect(self._uri(), uri=True) as db:
                # Fetch the epic itself
                cursor = await db.execute(_DETAIL_QUERY, (epic_id,))
                row = await cursor.fetchone()
                if row is None:
                    return None
                epic = await self._row_to_detail(db, row, has_parent=True)

                # Fetch children
                cursor = await db.execute(_CHILDREN_QUERY, (epic_id,))
                child_rows = await cursor.fetchall()
                children = [await self._row_to_detail(db, r, has_parent=False) for r in child_rows]
                # Set parent_id on children for clarity
                children_with_parent = [
                    BeadDetail(
                        id=c.id,
                        title=c.title,
                        description=c.description,
                        acceptance_criteria=c.acceptance_criteria,
                        status=c.status,
                        assignee=c.assignee,
                        priority=c.priority,
                        parent_id=epic_id,
                        labels=c.labels,
                        issue_type=c.issue_type,
                    )
                    for c in children
                ]
                return EpicWithChildren(epic=epic, children=children_with_parent)
        except Exception:
            logger.exception("Failed to fetch epic %s from %s", epic_id, self._db_path)
            return None

    async def next_ready_epic(self, assignee: str) -> EpicWithChildren | None:
        """Return the highest-priority ready epic with its children.

        Returns ``None`` if no ready epics exist for *assignee*.
        """
        if not self._db_path.exists():
            return None
        try:
            async with aiosqlite.connect(self._uri(), uri=True) as db:
                cursor = await db.execute(_READY_EPICS_QUERY, (assignee,))
                row = await cursor.fetchone()
                if row is None:
                    return None
                epic = await self._row_to_detail(db, row, has_parent=True)

                cursor = await db.execute(_CHILDREN_QUERY, (epic.id,))
                child_rows = await cursor.fetchall()
                children = [await self._row_to_detail(db, r, has_parent=False) for r in child_rows]
                children_with_parent = [
                    BeadDetail(
                        id=c.id,
                        title=c.title,
                        description=c.description,
                        acceptance_criteria=c.acceptance_criteria,
                        status=c.status,
                        assignee=c.assignee,
                        priority=c.priority,
                        parent_id=epic.id,
                        labels=c.labels,
                        issue_type=c.issue_type,
                    )
                    for c in children
                ]
                return EpicWithChildren(epic=epic, children=children_with_parent)
        except Exception:
            logger.exception("Failed to find next ready epic from %s", self._db_path)
            return None

    # -- write methods (v2) -------------------------------------------------

    async def update_status(self, bead_id: str, status: str) -> None:
        """Update the status of a bead.

        Uses a short read-write transaction as recommended by beads
        EXTENDING.md.
        """
        async with aiosqlite.connect(self._uri(readonly=False), uri=True) as db:
            await db.execute(
                "UPDATE issues SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (status, bead_id),
            )
            await db.commit()
        logger.debug("Updated %s status to %s", bead_id, status)

    async def claim_epic_if_open(self, epic_id: str) -> bool:
        """Atomically claim an epic by transitioning ``open`` -> ``in_progress``.

        Returns ``True`` only when the status transition succeeds.  If another
        runner has already claimed the epic, this returns ``False``.
        """
        async with aiosqlite.connect(self._uri(readonly=False), uri=True) as db:
            cursor = await db.execute(
                "UPDATE issues "
                "SET status = 'in_progress', updated_at = CURRENT_TIMESTAMP "
                "WHERE id = ? AND issue_type = 'epic' AND status = 'open'",
                (epic_id,),
            )
            await db.commit()
            claimed = cursor.rowcount > 0
        logger.debug(
            "Claim %s for epic %s",
            "succeeded" if claimed else "missed (already claimed)",
            epic_id,
        )
        return claimed

    async def close(self, bead_id: str) -> None:
        """Close a bead (set status to 'closed' with timestamp)."""
        async with aiosqlite.connect(self._uri(readonly=False), uri=True) as db:
            await db.execute(
                "UPDATE issues SET status = 'closed', closed_at = CURRENT_TIMESTAMP, "
                "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (bead_id,),
            )
            await db.commit()
        logger.debug("Closed %s", bead_id)

    async def add_comment(self, bead_id: str, author: str, text: str) -> None:
        """Add a comment to a bead."""
        async with aiosqlite.connect(self._uri(readonly=False), uri=True) as db:
            await db.execute(
                "INSERT INTO comments (issue_id, author, text) VALUES (?, ?, ?)",
                (bead_id, author, text),
            )
            await db.commit()
        logger.debug("Added comment to %s by %s", bead_id, author)

    async def add_label(self, bead_id: str, label: str) -> None:
        """Add a label to a bead. No-op if the label already exists."""
        async with aiosqlite.connect(self._uri(readonly=False), uri=True) as db:
            await db.execute(
                "INSERT OR IGNORE INTO labels (issue_id, label) VALUES (?, ?)",
                (bead_id, label),
            )
            await db.commit()
        logger.debug("Added label %s to %s", label, bead_id)


# ---------------------------------------------------------------------------
# Client wrapper
# ---------------------------------------------------------------------------


class BeadsClient:
    """Client that delegates to :class:`SQLiteBeadsBackend`.

    Requires a ``.beads/beads.db`` file under *project_root*.  If the
    database does not exist, raises :class:`FileNotFoundError` directing
    the user to run ``bd init`` and ``bd sync``.

    A specific backend can be injected via the *backend* parameter, which
    is useful for testing.
    """

    def __init__(
        self,
        project_root: str | Path,
        *,
        backend: SQLiteBeadsBackend | None = None,
    ) -> None:
        self._project_root = Path(project_root)
        if backend is not None:
            self._backend = backend
            logger.debug("Using explicitly provided backend: %s", type(backend).__name__)
        else:
            db_path = self._project_root / ".beads" / "beads.db"
            if not db_path.exists():
                raise FileNotFoundError(
                    f"Beads database not found at {db_path}. "
                    "Run 'bd init' and 'bd sync' to create it."
                )
            self._backend = SQLiteBeadsBackend(db_path)
            logger.debug("Using SQLite backend at %s", db_path)

    @property
    def backend(self) -> SQLiteBeadsBackend:
        """The selected backend instance."""
        return self._backend

    async def ready_tasks(self, assignee: str, limit: int = 100) -> list[BeadSummary]:
        """Return open, unblocked tasks for *assignee* ordered by priority."""
        return await self._backend.ready_tasks(assignee, limit)

    async def in_progress_tasks(self, assignee: str) -> list[BeadSummary]:
        """Return in-progress tasks for *assignee*."""
        return await self._backend.in_progress_tasks(assignee)

    async def blocked_tasks(self, assignee: str) -> list[BeadSummary]:
        """Return blocked tasks for *assignee*."""
        return await self._backend.blocked_tasks(assignee)

    def ready_count(self, assignee: str) -> int:
        """Return the number of ready tasks for *assignee*."""
        return self._backend.ready_count(assignee)

    async def epic_with_children(self, epic_id: str) -> EpicWithChildren | None:
        """Fetch an epic and its children."""
        return await self._backend.epic_with_children(epic_id)

    async def next_ready_epic(self, assignee: str) -> EpicWithChildren | None:
        """Return the highest-priority ready epic with children."""
        return await self._backend.next_ready_epic(assignee)

    async def update_status(self, bead_id: str, status: str) -> None:
        """Update the status of a bead."""
        await self._backend.update_status(bead_id, status)

    async def claim_epic_if_open(self, epic_id: str) -> bool:
        """Claim an epic only if its status is still ``open``."""
        return await self._backend.claim_epic_if_open(epic_id)

    async def close(self, bead_id: str) -> None:
        """Close a bead."""
        await self._backend.close(bead_id)

    async def add_comment(self, bead_id: str, author: str, text: str) -> None:
        """Add a comment to a bead."""
        await self._backend.add_comment(bead_id, author, text)

    async def add_label(self, bead_id: str, label: str) -> None:
        """Add a label to a bead."""
        await self._backend.add_label(bead_id, label)
