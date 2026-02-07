"""Tests for BeadsClient with SQLite backend."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest

from choochoo.beads_client import (
    BeadDetail,
    BeadSummary,
    BeadsClient,
    EpicWithChildren,
    SQLiteBeadsBackend,
)

# ---------------------------------------------------------------------------
# Schema & fixture helpers
# ---------------------------------------------------------------------------

_SCHEMA = """\
CREATE TABLE issues (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    assignee TEXT,
    priority INTEGER NOT NULL DEFAULT 2,
    issue_type TEXT NOT NULL DEFAULT 'task',
    description TEXT NOT NULL DEFAULT '',
    acceptance_criteria TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    closed_at DATETIME
);

CREATE TABLE labels (
    issue_id TEXT NOT NULL,
    label TEXT NOT NULL,
    PRIMARY KEY (issue_id, label),
    FOREIGN KEY (issue_id) REFERENCES issues(id) ON DELETE CASCADE
);

CREATE TABLE dependencies (
    issue_id TEXT NOT NULL,
    depends_on_id TEXT NOT NULL,
    type TEXT NOT NULL DEFAULT 'blocks',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    created_by TEXT NOT NULL,
    metadata TEXT,
    thread_id TEXT,
    PRIMARY KEY (issue_id, depends_on_id, type),
    FOREIGN KEY (issue_id) REFERENCES issues(id) ON DELETE CASCADE
);

CREATE TABLE blocked_issues_cache (
    issue_id TEXT NOT NULL,
    PRIMARY KEY (issue_id),
    FOREIGN KEY (issue_id) REFERENCES issues(id) ON DELETE CASCADE
);

CREATE TABLE comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id TEXT NOT NULL,
    author TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (issue_id) REFERENCES issues(id) ON DELETE CASCADE
);
"""


def _create_db(path: Path) -> None:
    """Create a beads database with the standard schema at *path*."""
    conn = sqlite3.connect(str(path))
    conn.executescript(_SCHEMA)
    conn.close()


def _seed_db(path: Path) -> None:
    """Seed the database with representative test data."""
    conn = sqlite3.connect(str(path))

    # Issues: mix of open, in_progress, closed; different assignees & priorities
    conn.executemany(
        "INSERT INTO issues "
        "(id, title, status, assignee, priority, issue_type, description, acceptance_criteria) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("task-1", "First task", "open", "ralph", 1, "task", "Do the first thing", ""),
            ("task-2", "Second task", "open", "ralph", 0, "task", "", ""),
            ("task-3", "Third task", "open", "ralph", 2, "task", "", ""),
            ("task-4", "Blocked task", "open", "ralph", 0, "task", "", ""),
            ("task-5", "In-progress task", "in_progress", "ralph", 1, "task", "", ""),
            ("task-6", "Other user task", "open", "alice", 0, "task", "", ""),
            ("task-7", "Closed task", "closed", "ralph", 0, "task", "", ""),
            (
                "epic-1",
                "An epic",
                "open",
                "ralph",
                1,
                "epic",
                "Epic description",
                "bash: just check\nfile_exists: src/main.py",
            ),
            ("mol-1", "A molecule", "open", "ralph", 2, "molecule", "Mol desc", ""),
            ("step-1", "Bearings", "open", "ralph", 0, "task", "Explore codebase", ""),
            ("step-2", "Implement", "open", "ralph", 1, "task", "Write code", ""),
        ],
    )

    # Labels
    conn.executemany(
        "INSERT INTO labels (issue_id, label) VALUES (?, ?)",
        [
            ("task-1", "runner"),
            ("task-1", "p0"),
            ("task-5", "wip"),
            ("epic-1", "epic-label"),
        ],
    )

    # Parent-child dependencies
    conn.executemany(
        "INSERT INTO dependencies (issue_id, depends_on_id, type, created_by) "
        "VALUES (?, ?, ?, ?)",
        [
            ("task-1", "epic-1", "parent-child", "test"),
            ("mol-1", "epic-1", "parent-child", "test"),
            ("step-1", "epic-1", "parent-child", "test"),
            ("step-2", "epic-1", "parent-child", "test"),
        ],
    )

    # Blocked issues
    conn.execute("INSERT INTO blocked_issues_cache (issue_id) VALUES (?)", ("task-4",))

    conn.commit()
    conn.close()


@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    """Create a seeded beads database and return its path."""
    path = tmp_path / ".beads" / "beads.db"
    path.parent.mkdir(parents=True)
    _create_db(path)
    _seed_db(path)
    return path


@pytest.fixture()
def backend(db_path: Path) -> SQLiteBeadsBackend:
    """Return a SQLiteBeadsBackend pointed at the test database."""
    return SQLiteBeadsBackend(db_path)


# ---------------------------------------------------------------------------
# SQLiteBeadsBackend — ready_tasks
# ---------------------------------------------------------------------------


class TestReadyTasks:
    """Tests for SQLiteBeadsBackend.ready_tasks."""

    async def test_returns_unblocked_open_tasks(self, backend: SQLiteBeadsBackend) -> None:
        """ready_tasks returns open tasks that are not in blocked_issues_cache."""
        results = await backend.ready_tasks("ralph")
        ids = [r.id for r in results]
        assert "task-1" in ids
        assert "task-2" in ids
        assert "task-3" in ids

    async def test_excludes_blocked_tasks(self, backend: SQLiteBeadsBackend) -> None:
        """Blocked tasks must not appear in ready results."""
        results = await backend.ready_tasks("ralph")
        ids = [r.id for r in results]
        assert "task-4" not in ids

    async def test_excludes_in_progress_tasks(self, backend: SQLiteBeadsBackend) -> None:
        """In-progress tasks are not 'open' and should not appear."""
        results = await backend.ready_tasks("ralph")
        ids = [r.id for r in results]
        assert "task-5" not in ids

    async def test_excludes_closed_tasks(self, backend: SQLiteBeadsBackend) -> None:
        """Closed tasks should not appear."""
        results = await backend.ready_tasks("ralph")
        ids = [r.id for r in results]
        assert "task-7" not in ids

    async def test_filters_by_assignee(self, backend: SQLiteBeadsBackend) -> None:
        """Only tasks assigned to the requested user are returned."""
        results = await backend.ready_tasks("ralph")
        ids = [r.id for r in results]
        assert "task-6" not in ids

        alice_results = await backend.ready_tasks("alice")
        alice_ids = [r.id for r in alice_results]
        assert "task-6" in alice_ids

    async def test_priority_ordering(self, backend: SQLiteBeadsBackend) -> None:
        """Results are ordered by priority ascending (0 = highest)."""
        results = await backend.ready_tasks("ralph")
        priorities = [r.priority for r in results]
        assert priorities == sorted(priorities)

    async def test_limit_parameter(self, backend: SQLiteBeadsBackend) -> None:
        """The limit parameter caps the number of returned results."""
        results = await backend.ready_tasks("ralph", limit=2)
        assert len(results) == 2

    async def test_includes_epic_and_molecule_types(self, backend: SQLiteBeadsBackend) -> None:
        """Epic and molecule issue types appear in ready results."""
        results = await backend.ready_tasks("ralph")
        types = {r.issue_type for r in results}
        assert "epic" in types
        assert "molecule" in types

    async def test_empty_when_no_matching_tasks(self, backend: SQLiteBeadsBackend) -> None:
        """Returns empty list when no tasks match."""
        results = await backend.ready_tasks("nonexistent-user")
        assert results == []

    async def test_empty_when_db_missing(self, tmp_path: Path) -> None:
        """Returns empty list when the database file does not exist."""
        missing = tmp_path / "no-such.db"
        be = SQLiteBeadsBackend(missing)
        results = await be.ready_tasks("ralph")
        assert results == []


# ---------------------------------------------------------------------------
# SQLiteBeadsBackend — in_progress_tasks
# ---------------------------------------------------------------------------


class TestInProgressTasks:
    """Tests for SQLiteBeadsBackend.in_progress_tasks."""

    async def test_returns_in_progress_tasks(self, backend: SQLiteBeadsBackend) -> None:
        """in_progress_tasks returns tasks with status 'in_progress'."""
        results = await backend.in_progress_tasks("ralph")
        assert len(results) == 1
        assert results[0].id == "task-5"
        assert results[0].status == "in_progress"

    async def test_excludes_open_tasks(self, backend: SQLiteBeadsBackend) -> None:
        """Open tasks should not appear in in_progress results."""
        results = await backend.in_progress_tasks("ralph")
        ids = [r.id for r in results]
        assert "task-1" not in ids

    async def test_filters_by_assignee(self, backend: SQLiteBeadsBackend) -> None:
        """Only in-progress tasks for the requested assignee are returned."""
        results = await backend.in_progress_tasks("alice")
        assert results == []

    async def test_empty_when_db_missing(self, tmp_path: Path) -> None:
        """Returns empty list when database does not exist."""
        be = SQLiteBeadsBackend(tmp_path / "nope.db")
        results = await be.in_progress_tasks("ralph")
        assert results == []


# ---------------------------------------------------------------------------
# BeadSummary field population
# ---------------------------------------------------------------------------


class TestBeadSummaryPopulation:
    """Verify that BeadSummary fields are correctly populated from SQL rows."""

    async def test_fields_populated(self, backend: SQLiteBeadsBackend) -> None:
        """All BeadSummary fields map correctly from the database."""
        results = await backend.ready_tasks("ralph")
        task1 = next(r for r in results if r.id == "task-1")

        assert task1.title == "First task"
        assert task1.status == "open"
        assert task1.assignee == "ralph"
        assert task1.priority == 1
        assert task1.parent_id == "epic-1"
        assert task1.issue_type == "task"

    async def test_labels_populated(self, backend: SQLiteBeadsBackend) -> None:
        """Labels are fetched and attached to the BeadSummary."""
        results = await backend.ready_tasks("ralph")
        task1 = next(r for r in results if r.id == "task-1")
        assert set(task1.labels) == {"runner", "p0"}

    async def test_no_labels(self, backend: SQLiteBeadsBackend) -> None:
        """Tasks without labels have an empty labels list."""
        results = await backend.ready_tasks("ralph")
        task2 = next(r for r in results if r.id == "task-2")
        assert task2.labels == []

    async def test_parent_id_none_when_no_dependency(self, backend: SQLiteBeadsBackend) -> None:
        """parent_id is None when no parent-child dependency exists."""
        results = await backend.ready_tasks("ralph")
        task2 = next(r for r in results if r.id == "task-2")
        assert task2.parent_id is None

    async def test_frozen(self, backend: SQLiteBeadsBackend) -> None:
        """BeadSummary is immutable (frozen dataclass)."""
        results = await backend.ready_tasks("ralph")
        with pytest.raises(AttributeError):
            results[0].title = "mutated"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# BeadsClient auto-detection
# ---------------------------------------------------------------------------


class TestBeadsClientInit:
    """Tests for BeadsClient backend selection."""

    def test_uses_sqlite_when_db_exists(self, db_path: Path) -> None:
        """Uses SQLiteBeadsBackend when beads.db is present."""
        project_root = db_path.parent.parent  # tmp_path
        client = BeadsClient(project_root)
        assert isinstance(client.backend, SQLiteBeadsBackend)

    def test_raises_when_db_missing(self, tmp_path: Path) -> None:
        """Raises FileNotFoundError when .beads/beads.db does not exist."""
        with pytest.raises(FileNotFoundError, match=r"bd init.*bd sync"):
            BeadsClient(tmp_path)

    def test_accepts_injected_backend(self, db_path: Path) -> None:
        """An explicitly provided backend is used as-is."""
        custom = SQLiteBeadsBackend(db_path)
        client = BeadsClient(db_path.parent.parent, backend=custom)
        assert client.backend is custom

    async def test_delegates_ready_tasks(self, db_path: Path) -> None:
        """BeadsClient.ready_tasks delegates to the backend."""
        project_root = db_path.parent.parent
        client = BeadsClient(project_root)
        results = await client.ready_tasks("ralph")
        assert len(results) > 0

    async def test_delegates_in_progress_tasks(self, db_path: Path) -> None:
        """BeadsClient.in_progress_tasks delegates to the backend."""
        project_root = db_path.parent.parent
        client = BeadsClient(project_root)
        results = await client.in_progress_tasks("ralph")
        assert len(results) == 1

    async def test_delegates_claim_epic_if_open(self, db_path: Path) -> None:
        """BeadsClient.claim_epic_if_open delegates to the backend."""
        project_root = db_path.parent.parent
        client = BeadsClient(project_root)
        assert await client.claim_epic_if_open("epic-1") is True
        assert await client.claim_epic_if_open("epic-1") is False


# ---------------------------------------------------------------------------
# ready_count (sync interface)
# ---------------------------------------------------------------------------


class TestReadyCount:
    """Tests for the synchronous ready_count method."""

    def test_ready_count_returns_correct_value(self, backend: SQLiteBeadsBackend) -> None:
        """ready_count returns the number of unblocked open tasks."""
        count = backend.ready_count("ralph")
        # task-1, task-2, task-3, epic-1, mol-1, step-1, step-2 are open & unblocked for ralph
        assert count == 7

    def test_ready_count_zero_for_unknown_assignee(self, backend: SQLiteBeadsBackend) -> None:
        """ready_count returns 0 when no tasks match."""
        count = backend.ready_count("nobody")
        assert count == 0

    def test_ready_count_zero_when_db_missing(self, tmp_path: Path) -> None:
        """ready_count returns 0 when database does not exist."""
        be = SQLiteBeadsBackend(tmp_path / "missing.db")
        count = be.ready_count("ralph")
        assert count == 0


# ---------------------------------------------------------------------------
# epic_with_children
# ---------------------------------------------------------------------------


class TestEpicWithChildren:
    """Tests for SQLiteBeadsBackend.epic_with_children."""

    async def test_returns_epic_and_children(self, backend: SQLiteBeadsBackend) -> None:
        """epic_with_children returns the epic and its child beads."""
        result = await backend.epic_with_children("epic-1")
        assert result is not None
        assert result.epic.id == "epic-1"
        assert result.epic.title == "An epic"
        assert result.epic.description == "Epic description"
        assert result.epic.acceptance_criteria == "bash: just check\nfile_exists: src/main.py"
        child_ids = {c.id for c in result.children}
        assert "task-1" in child_ids
        assert "mol-1" in child_ids
        assert "step-1" in child_ids
        assert "step-2" in child_ids

    async def test_children_have_parent_id(self, backend: SQLiteBeadsBackend) -> None:
        """Children have parent_id set to the epic ID."""
        result = await backend.epic_with_children("epic-1")
        assert result is not None
        for child in result.children:
            assert child.parent_id == "epic-1"

    async def test_children_include_descriptions(self, backend: SQLiteBeadsBackend) -> None:
        """Children include description fields."""
        result = await backend.epic_with_children("epic-1")
        assert result is not None
        step1 = next(c for c in result.children if c.id == "step-1")
        assert step1.description == "Explore codebase"

    async def test_nonexistent_epic_returns_none(self, backend: SQLiteBeadsBackend) -> None:
        """Returns None for a non-existent epic ID."""
        result = await backend.epic_with_children("nonexistent")
        assert result is None

    async def test_epic_with_no_children(self, backend: SQLiteBeadsBackend) -> None:
        """Returns epic with empty children list if no children exist."""
        result = await backend.epic_with_children("task-2")
        assert result is not None
        assert result.epic.id == "task-2"
        assert result.children == []

    async def test_labels_on_epic(self, backend: SQLiteBeadsBackend) -> None:
        """Epic labels are populated."""
        result = await backend.epic_with_children("epic-1")
        assert result is not None
        assert "epic-label" in result.epic.labels

    async def test_missing_db_returns_none(self, tmp_path: Path) -> None:
        """Returns None when database does not exist."""
        be = SQLiteBeadsBackend(tmp_path / "nope.db")
        result = await be.epic_with_children("epic-1")
        assert result is None


# ---------------------------------------------------------------------------
# next_ready_epic
# ---------------------------------------------------------------------------


class TestNextReadyEpic:
    """Tests for SQLiteBeadsBackend.next_ready_epic."""

    async def test_returns_highest_priority_epic(self, backend: SQLiteBeadsBackend) -> None:
        """Returns the highest-priority ready epic."""
        result = await backend.next_ready_epic("ralph")
        assert result is not None
        assert result.epic.id == "epic-1"
        assert result.epic.issue_type == "epic"

    async def test_includes_children(self, backend: SQLiteBeadsBackend) -> None:
        """The returned epic includes its children."""
        result = await backend.next_ready_epic("ralph")
        assert result is not None
        assert len(result.children) > 0

    async def test_returns_none_when_no_epics(self, backend: SQLiteBeadsBackend) -> None:
        """Returns None when no epics match the assignee."""
        result = await backend.next_ready_epic("nobody")
        assert result is None

    async def test_missing_db_returns_none(self, tmp_path: Path) -> None:
        """Returns None when database does not exist."""
        be = SQLiteBeadsBackend(tmp_path / "missing.db")
        result = await be.next_ready_epic("ralph")
        assert result is None


# ---------------------------------------------------------------------------
# Write methods
# ---------------------------------------------------------------------------


class TestUpdateStatus:
    """Tests for SQLiteBeadsBackend.update_status."""

    async def test_updates_status(self, backend: SQLiteBeadsBackend, db_path: Path) -> None:
        """update_status changes the status of an issue."""
        await backend.update_status("task-1", "in_progress")
        conn = sqlite3.connect(str(db_path))
        row = conn.execute("SELECT status FROM issues WHERE id = 'task-1'").fetchone()
        conn.close()
        assert row is not None
        assert row[0] == "in_progress"


class TestClaimEpicIfOpen:
    """Tests for SQLiteBeadsBackend.claim_epic_if_open."""

    async def test_claims_open_epic(self, backend: SQLiteBeadsBackend, db_path: Path) -> None:
        """Open epic can be claimed exactly once."""
        claimed = await backend.claim_epic_if_open("epic-1")
        assert claimed is True

        conn = sqlite3.connect(str(db_path))
        row = conn.execute("SELECT status FROM issues WHERE id = 'epic-1'").fetchone()
        conn.close()
        assert row is not None
        assert row[0] == "in_progress"

    async def test_returns_false_when_epic_is_already_claimed(
        self, backend: SQLiteBeadsBackend
    ) -> None:
        """Claim fails when epic status is no longer open."""
        assert await backend.claim_epic_if_open("epic-1") is True
        assert await backend.claim_epic_if_open("epic-1") is False

    async def test_returns_false_for_non_epic(self, backend: SQLiteBeadsBackend) -> None:
        """Method only claims epics; non-epics are rejected."""
        claimed = await backend.claim_epic_if_open("task-1")
        assert claimed is False

    async def test_race_only_one_claimant_succeeds(self, db_path: Path) -> None:
        """Concurrent claims for the same epic produce exactly one winner."""
        be1 = SQLiteBeadsBackend(db_path)
        be2 = SQLiteBeadsBackend(db_path)

        results = await asyncio.gather(
            be1.claim_epic_if_open("epic-1"),
            be2.claim_epic_if_open("epic-1"),
        )
        assert results.count(True) == 1
        assert results.count(False) == 1

        conn = sqlite3.connect(str(db_path))
        row = conn.execute("SELECT status FROM issues WHERE id = 'epic-1'").fetchone()
        conn.close()
        assert row is not None
        assert row[0] == "in_progress"


class TestClose:
    """Tests for SQLiteBeadsBackend.close."""

    async def test_closes_bead(self, backend: SQLiteBeadsBackend, db_path: Path) -> None:
        """close sets status to closed and sets closed_at."""
        await backend.close("task-1")
        conn = sqlite3.connect(str(db_path))
        row = conn.execute("SELECT status, closed_at FROM issues WHERE id = 'task-1'").fetchone()
        conn.close()
        assert row is not None
        assert row[0] == "closed"
        assert row[1] is not None  # closed_at is set


class TestAddComment:
    """Tests for SQLiteBeadsBackend.add_comment."""

    async def test_adds_comment(self, backend: SQLiteBeadsBackend, db_path: Path) -> None:
        """add_comment inserts a comment row."""
        await backend.add_comment("epic-1", "ralph", "Test comment")
        conn = sqlite3.connect(str(db_path))
        row = conn.execute("SELECT author, text FROM comments WHERE issue_id = 'epic-1'").fetchone()
        conn.close()
        assert row is not None
        assert row[0] == "ralph"
        assert row[1] == "Test comment"


class TestAddLabel:
    """Tests for SQLiteBeadsBackend.add_label."""

    async def test_adds_label(self, backend: SQLiteBeadsBackend, db_path: Path) -> None:
        """add_label inserts a label row."""
        await backend.add_label("task-2", "new-label")
        conn = sqlite3.connect(str(db_path))
        row = conn.execute(
            "SELECT label FROM labels WHERE issue_id = 'task-2' AND label = 'new-label'"
        ).fetchone()
        conn.close()
        assert row is not None

    async def test_duplicate_label_is_noop(
        self, backend: SQLiteBeadsBackend, db_path: Path
    ) -> None:
        """Adding an existing label does not raise or duplicate."""
        await backend.add_label("task-1", "runner")  # already exists
        conn = sqlite3.connect(str(db_path))
        rows = conn.execute(
            "SELECT COUNT(*) FROM labels WHERE issue_id = 'task-1' AND label = 'runner'"
        ).fetchone()
        conn.close()
        assert rows is not None
        assert rows[0] == 1
