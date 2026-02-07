"""Tests for the choochoo CLI entry point."""

from __future__ import annotations

import logging
import sqlite3
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from click.testing import CliRunner
from rich.console import Console
from rich.logging import RichHandler

from choochoo.cli import main, run_cmd, setup_logging, unblock_cmd
from choochoo.beads_client import BeadSummary
from choochoo.config import Config
from choochoo.output_formatter import (
    PlainOutputFormatter,
    RichOutputFormatter,
    Verbosity,
)


def test_help_flag(cli_runner: CliRunner) -> None:
    """CLI --help exits 0 and shows usage info."""
    result = cli_runner.invoke(main, ["--help"])
    assert result.exit_code == 0
    assert "Backend-agnostic runner" in result.output


def test_help_shows_run_subcommand(cli_runner: CliRunner) -> None:
    """CLI --help lists 'run' as an available subcommand."""
    result = cli_runner.invoke(main, ["--help"])
    assert result.exit_code == 0
    assert "run" in result.output


def test_help_includes_default_run_options(cli_runner: CliRunner) -> None:
    """CLI --help includes embedded run-command options for quick discovery."""
    result = cli_runner.invoke(main, ["--help"])
    assert result.exit_code == 0
    assert "--backend" in result.output
    assert "--max-iterations" in result.output
    assert "equivalent to" in result.output


def test_cli_entry_point_exists() -> None:
    """The main CLI function is importable and callable."""
    assert callable(main)


def test_help_shows_assignee_option(cli_runner: CliRunner) -> None:
    """CLI run --help mentions the --assignee option."""
    result = cli_runner.invoke(main, ["run", "--help"])
    assert "--assignee" in result.output


def test_help_shows_backend_option(cli_runner: CliRunner) -> None:
    """CLI run --help mentions the --backend option."""
    result = cli_runner.invoke(main, ["run", "--help"])
    assert "--backend" in result.output


def test_help_lists_codex_backend(cli_runner: CliRunner) -> None:
    """CLI run --help includes codex in backend choices."""
    result = cli_runner.invoke(main, ["run", "--help"])
    assert "codex" in result.output


def test_bare_invocation_invokes_run(
    cli_runner: CliRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Invoking the group with no subcommand delegates to run_cmd via invoke_without_command."""
    mock_backend = _make_mock_backend()
    monkeypatch.setattr("choochoo.cli.get_backend", lambda _: mock_backend)
    monkeypatch.setattr("choochoo.cli.load_config", lambda: Config())
    monkeypatch.setattr("choochoo.cli.BeadsClient", lambda _: MagicMock())

    from pathlib import Path as _Path

    _original_is_dir = _Path.is_dir

    def _fake_is_dir(self: _Path) -> bool:
        if self == _Path(".git"):
            return True
        return _original_is_dir(self)

    monkeypatch.setattr(_Path, "is_dir", _fake_is_dir)

    class FakeRunner:
        def __init__(self, **kwargs: object) -> None:
            pass

        async def run(self) -> int:
            return 0

    monkeypatch.setattr("choochoo.cli.Runner", FakeRunner)

    # Bare invocation (no subcommand)
    result_bare = cli_runner.invoke(main, [])
    # Explicit 'run' subcommand
    result_run = cli_runner.invoke(main, ["run"])

    assert result_bare.exit_code == 0, result_bare.output
    assert result_run.exit_code == 0, result_run.output


class TestSetupLogging:
    """Tests for the setup_logging function."""

    def _call(self, monkeypatch: object, level: str = "WARNING") -> logging.Logger:
        """Helper to call setup_logging with a given LOGLEVEL."""
        import os as _os

        # Use pytest's monkeypatch via the fixture
        from _pytest.monkeypatch import MonkeyPatch

        mp = MonkeyPatch()
        mp.setenv("LOGLEVEL", level)
        try:
            console = Console(stderr=True)
            setup_logging(console)
        finally:
            mp.undo()
        return logging.getLogger("choochoo")

    def test_default_level_is_warning(self, monkeypatch: object) -> None:
        """Default LOGLEVEL is WARNING when env var is unset."""
        from _pytest.monkeypatch import MonkeyPatch

        mp = MonkeyPatch()
        mp.delenv("LOGLEVEL", raising=False)
        try:
            console = Console(stderr=True)
            setup_logging(console)
        finally:
            mp.undo()
        choochoo_logger = logging.getLogger("choochoo")
        assert choochoo_logger.level == logging.WARNING

    def test_debug_level_gets_rich_handler(self) -> None:
        """LOGLEVEL=DEBUG attaches a RichHandler."""
        choochoo_logger = self._call(None, "DEBUG")
        assert choochoo_logger.level == logging.DEBUG
        assert len(choochoo_logger.handlers) == 1
        assert isinstance(choochoo_logger.handlers[0], RichHandler)

    def test_info_level_gets_rich_handler(self) -> None:
        """LOGLEVEL=INFO attaches a RichHandler."""
        choochoo_logger = self._call(None, "INFO")
        assert choochoo_logger.level == logging.INFO
        assert len(choochoo_logger.handlers) == 1
        assert isinstance(choochoo_logger.handlers[0], RichHandler)

    def test_warning_level_gets_null_handler(self) -> None:
        """LOGLEVEL=WARNING attaches a NullHandler."""
        choochoo_logger = self._call(None, "WARNING")
        assert choochoo_logger.level == logging.WARNING
        assert len(choochoo_logger.handlers) == 1
        assert isinstance(choochoo_logger.handlers[0], logging.NullHandler)

    def test_error_level_gets_null_handler(self) -> None:
        """LOGLEVEL=ERROR attaches a NullHandler."""
        choochoo_logger = self._call(None, "ERROR")
        assert choochoo_logger.level == logging.ERROR
        assert len(choochoo_logger.handlers) == 1
        assert isinstance(choochoo_logger.handlers[0], logging.NullHandler)

    def test_clears_existing_handlers(self) -> None:
        """setup_logging clears any pre-existing handlers."""
        choochoo_logger = logging.getLogger("choochoo")
        choochoo_logger.addHandler(logging.StreamHandler())
        choochoo_logger.addHandler(logging.StreamHandler())
        assert len(choochoo_logger.handlers) >= 2

        self._call(None, "WARNING")
        assert len(choochoo_logger.handlers) == 1

    def test_root_logger_not_configured(self) -> None:
        """setup_logging does not add handlers to the root logger."""
        root = logging.getLogger()
        original_handlers = list(root.handlers)
        self._call(None, "DEBUG")
        assert root.handlers == original_handlers

    def test_only_choochoo_logger_configured(self) -> None:
        """Only the 'choochoo' logger gets configured, not arbitrary loggers."""
        other_logger = logging.getLogger("other_test_logger")
        other_handlers_before = list(other_logger.handlers)
        self._call(None, "DEBUG")
        assert other_logger.handlers == other_handlers_before


def _make_mock_backend() -> MagicMock:
    """Create a mock backend that passes availability checks."""
    backend = MagicMock()
    backend.is_available.return_value = True
    backend.run_agent = AsyncMock(return_value=iter([]))
    return backend


class TestFormatterSelection:
    """Tests for TTY-based formatter selection in _async_main."""

    @pytest.fixture(autouse=True)
    def _patch_deps(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Patch external dependencies so _async_main can run."""
        self._captured_formatter = None

        mock_backend = _make_mock_backend()

        monkeypatch.setattr("choochoo.cli.get_backend", lambda _: mock_backend)
        monkeypatch.setattr("choochoo.cli.load_config", lambda: Config())
        monkeypatch.setattr("choochoo.cli.BeadsClient", lambda _: MagicMock())

        # The CLI checks for .git directory; pretend it exists.
        from pathlib import Path as _Path

        _original_is_dir = _Path.is_dir

        def _fake_is_dir(self: _Path) -> bool:
            if self == _Path(".git"):
                return True
            return _original_is_dir(self)

        monkeypatch.setattr(_Path, "is_dir", _fake_is_dir)

        original_runner_init = None

        captured = self  # capture reference for closure

        class FakeRunner:
            def __init__(self, **kwargs: object) -> None:
                captured._captured_formatter = kwargs.get("output_formatter")

            async def run(self) -> int:
                return 0

        monkeypatch.setattr("choochoo.cli.Runner", FakeRunner)

    def _invoke_with_tty(
        self,
        cli_runner: CliRunner,
        is_tty: bool,
        args: list[str] | None = None,
    ) -> object:
        """Invoke the CLI with stdout.isatty() returning *is_tty*.

        CliRunner replaces sys.stdout during invoke, so we wrap it to
        intercept isatty() on whatever stdout object is active at call time.
        """
        import choochoo.cli as cli_mod

        original_async_main = cli_mod._async_main

        async def _patched_async_main(config: Config) -> None:
            # Patch isatty on the *current* sys.stdout (CliRunner's stream)
            real_stdout = sys.stdout
            real_isatty = getattr(real_stdout, "isatty", lambda: False)
            sys.stdout.isatty = lambda: is_tty  # type: ignore[attr-defined]
            try:
                await original_async_main(config)
            finally:
                sys.stdout.isatty = real_isatty  # type: ignore[attr-defined]

        with patch.object(cli_mod, "_async_main", _patched_async_main):
            result = cli_runner.invoke(main, ["run"] + (args or []))
        assert result.exit_code == 0, result.output
        return self._captured_formatter

    def test_tty_selects_rich_formatter(self, cli_runner: CliRunner) -> None:
        """When stdout is a TTY, RichOutputFormatter is selected."""
        fmt = self._invoke_with_tty(cli_runner, is_tty=True)
        assert isinstance(fmt, RichOutputFormatter)
        assert fmt.verbosity is Verbosity.NORMAL

    def test_non_tty_selects_plain_formatter(self, cli_runner: CliRunner) -> None:
        """When stdout is not a TTY, PlainOutputFormatter is selected."""
        fmt = self._invoke_with_tty(cli_runner, is_tty=False)
        assert isinstance(fmt, PlainOutputFormatter)

    def test_tty_verbose_sets_verbose_verbosity(self, cli_runner: CliRunner) -> None:
        """--verbose with TTY sets Verbosity.VERBOSE on RichOutputFormatter."""
        fmt = self._invoke_with_tty(cli_runner, is_tty=True, args=["--verbose"])
        assert isinstance(fmt, RichOutputFormatter)
        assert fmt.verbosity is Verbosity.VERBOSE

    def test_tty_quiet_sets_quiet_verbosity(self, cli_runner: CliRunner) -> None:
        """--quiet with TTY sets Verbosity.QUIET on RichOutputFormatter."""
        fmt = self._invoke_with_tty(cli_runner, is_tty=True, args=["--quiet"])
        assert isinstance(fmt, RichOutputFormatter)
        assert fmt.verbosity is Verbosity.QUIET

    def test_tty_default_is_rich_formatter(self, cli_runner: CliRunner) -> None:
        """Default TTY mode (NORMAL verbosity) uses RichOutputFormatter."""
        fmt = self._invoke_with_tty(cli_runner, is_tty=True)
        assert isinstance(fmt, RichOutputFormatter)
        assert fmt.verbosity is Verbosity.NORMAL

    def test_non_tty_verbose_sets_verbose_verbosity(self, cli_runner: CliRunner) -> None:
        """--verbose with non-TTY sets Verbosity.VERBOSE on PlainOutputFormatter."""
        fmt = self._invoke_with_tty(cli_runner, is_tty=False, args=["--verbose"])
        assert isinstance(fmt, PlainOutputFormatter)
        assert fmt.verbosity is Verbosity.VERBOSE

    def test_non_tty_quiet_sets_quiet_verbosity(self, cli_runner: CliRunner) -> None:
        """--quiet with non-TTY sets Verbosity.QUIET on PlainOutputFormatter."""
        fmt = self._invoke_with_tty(cli_runner, is_tty=False, args=["--quiet"])
        assert isinstance(fmt, PlainOutputFormatter)
        assert fmt.verbosity is Verbosity.QUIET

    def test_backend_codex_is_accepted(self, cli_runner: CliRunner) -> None:
        """--backend codex is accepted by CLI option parsing."""
        fmt = self._invoke_with_tty(cli_runner, is_tty=False, args=["--backend", "codex"])
        assert isinstance(fmt, PlainOutputFormatter)


def _make_bead_summary(id: str, title: str, status: str = "blocked") -> BeadSummary:
    """Create a BeadSummary for testing."""
    return BeadSummary(
        id=id,
        title=title,
        status=status,
        assignee="ralph",
        priority=1,
        parent_id=None,
        labels=[],
        issue_type="task",
    )


class TestUnblockCommand:
    """Tests for the unblock subcommand."""

    def test_help_shows_unblock_subcommand(self, cli_runner: CliRunner) -> None:
        """CLI --help lists 'unblock' as an available subcommand."""
        result = cli_runner.invoke(main, ["--help"])
        assert result.exit_code == 0
        assert "unblock" in result.output

    def test_unblock_help(self, cli_runner: CliRunner) -> None:
        """unblock --help shows usage info."""
        result = cli_runner.invoke(main, ["unblock", "--help"])
        assert result.exit_code == 0
        assert "--all" in result.output
        assert "BEAD_IDS" in result.output

    def test_unblock_all_unblocks_blocked_tasks(
        self, cli_runner: CliRunner, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """--all unblocks all blocked tasks for the assignee."""
        beads = [
            _make_bead_summary("b1", "Task One"),
            _make_bead_summary("b2", "Task Two"),
        ]
        mock_client = MagicMock()
        mock_client.blocked_tasks = AsyncMock(return_value=beads)
        mock_client.update_status = AsyncMock()

        monkeypatch.setattr("choochoo.cli.load_config", lambda: Config())
        monkeypatch.setattr("choochoo.cli.BeadsClient", lambda _: mock_client)

        result = cli_runner.invoke(main, ["unblock", "--all"])
        assert result.exit_code == 0
        assert "Unblocked b1: Task One" in result.output
        assert "Unblocked b2: Task Two" in result.output
        assert mock_client.update_status.call_count == 2

    def test_unblock_all_no_blocked_tasks(
        self, cli_runner: CliRunner, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """--all with no blocked tasks prints informational message."""
        mock_client = MagicMock()
        mock_client.blocked_tasks = AsyncMock(return_value=[])
        monkeypatch.setattr("choochoo.cli.load_config", lambda: Config())
        monkeypatch.setattr("choochoo.cli.BeadsClient", lambda _: mock_client)

        result = cli_runner.invoke(main, ["unblock", "--all"])
        assert result.exit_code == 0
        assert "No blocked tasks found" in result.output

    def test_unblock_specific_ids(
        self, cli_runner: CliRunner, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Specific bead IDs are unblocked when they exist and are blocked."""
        beads = [
            _make_bead_summary("b1", "Task One"),
            _make_bead_summary("b2", "Task Two"),
        ]
        mock_client = MagicMock()
        mock_client.blocked_tasks = AsyncMock(return_value=beads)
        mock_client.update_status = AsyncMock()

        monkeypatch.setattr("choochoo.cli.load_config", lambda: Config())
        monkeypatch.setattr("choochoo.cli.BeadsClient", lambda _: mock_client)

        result = cli_runner.invoke(main, ["unblock", "b1"])
        assert result.exit_code == 0
        assert "Unblocked b1: Task One" in result.output
        assert "b2" not in result.output
        mock_client.update_status.assert_called_once_with("b1", "open")

    def test_unblock_nonexistent_id_warns(
        self, cli_runner: CliRunner, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A bead ID that is not blocked prints a warning and continues."""
        beads = [_make_bead_summary("b1", "Task One")]
        mock_client = MagicMock()
        mock_client.blocked_tasks = AsyncMock(return_value=beads)
        mock_client.update_status = AsyncMock()

        monkeypatch.setattr("choochoo.cli.load_config", lambda: Config())
        monkeypatch.setattr("choochoo.cli.BeadsClient", lambda _: mock_client)

        result = cli_runner.invoke(main, ["unblock", "nonexistent", "b1"])
        assert result.exit_code == 0
        assert "Warning: nonexistent is not a blocked task" in result.output
        assert "Unblocked b1: Task One" in result.output
        mock_client.update_status.assert_called_once_with("b1", "open")

    def test_unblock_no_ids_no_all_exits_with_error(
        self, cli_runner: CliRunner, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Invoking unblock with no IDs and no --all prints error."""
        monkeypatch.setattr("choochoo.cli.load_config", lambda: Config())
        monkeypatch.setattr("choochoo.cli.BeadsClient", lambda _: MagicMock())

        result = cli_runner.invoke(main, ["unblock"])
        assert result.exit_code != 0

    def test_unblock_uses_config_assignee(
        self, cli_runner: CliRunner, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Unblock uses the assignee from config when --assignee is not provided."""
        config = Config(assignee="custom-assignee")
        mock_client = MagicMock()
        mock_client.blocked_tasks = AsyncMock(return_value=[])
        monkeypatch.setattr("choochoo.cli.load_config", lambda: config)
        monkeypatch.setattr("choochoo.cli.BeadsClient", lambda _: mock_client)

        result = cli_runner.invoke(main, ["unblock", "--all"])
        assert result.exit_code == 0
        mock_client.blocked_tasks.assert_called_once_with("custom-assignee")

    def test_unblock_existing_but_not_blocked_warns(
        self, cli_runner: CliRunner, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A bead that exists but is not blocked prints a warning."""
        # Only "blocked-1" is blocked; "open-1" exists in the system but is not blocked.
        beads = [_make_bead_summary("blocked-1", "Blocked Task")]
        mock_client = MagicMock()
        mock_client.blocked_tasks = AsyncMock(return_value=beads)
        mock_client.update_status = AsyncMock()

        monkeypatch.setattr("choochoo.cli.load_config", lambda: Config())
        monkeypatch.setattr("choochoo.cli.BeadsClient", lambda _: mock_client)

        result = cli_runner.invoke(main, ["unblock", "open-1"])
        assert result.exit_code == 0
        assert "Warning: open-1 is not a blocked task" in result.output
        mock_client.update_status.assert_not_called()

    def test_unblock_assignee_flag_overrides_config(
        self, cli_runner: CliRunner, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """--assignee flag overrides the config assignee."""
        config = Config(assignee="config-assignee")
        mock_client = MagicMock()
        mock_client.blocked_tasks = AsyncMock(return_value=[])
        monkeypatch.setattr("choochoo.cli.load_config", lambda: config)
        monkeypatch.setattr("choochoo.cli.BeadsClient", lambda _: mock_client)

        result = cli_runner.invoke(main, ["unblock", "--all", "--assignee", "cli-assignee"])
        assert result.exit_code == 0
        mock_client.blocked_tasks.assert_called_once_with("cli-assignee")


# ---------------------------------------------------------------------------
# Integration tests using seeded SQLite database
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


def _create_and_seed_db(path: Path) -> None:
    """Create a beads DB with blocked and non-blocked tasks."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.executescript(_SCHEMA)
    conn.executemany(
        "INSERT INTO issues (id, title, status, assignee, priority, issue_type) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("blk-1", "Blocked one", "blocked", "ralph", 1, "task"),
            ("blk-2", "Blocked two", "blocked", "ralph", 2, "task"),
            ("open-1", "Open task", "open", "ralph", 0, "task"),
        ],
    )
    conn.executemany(
        "INSERT INTO blocked_issues_cache (issue_id) VALUES (?)",
        [("blk-1",), ("blk-2",)],
    )
    conn.commit()
    conn.close()


class TestUnblockIntegration:
    """Integration tests for unblock using a real SQLite database."""

    @pytest.fixture(autouse=True)
    def _setup_db(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Create a seeded DB and point the CLI at it."""
        self._db_path = tmp_path / ".beads" / "beads.db"
        _create_and_seed_db(self._db_path)
        monkeypatch.setattr("choochoo.cli.load_config", lambda: Config())
        # BeadsClient(".") looks for .beads/beads.db relative to cwd;
        # conftest already chdir's to tmp_path.

    def test_unblock_specific_blocked_bead(self, cli_runner: CliRunner) -> None:
        """Unblocking a specific blocked bead sets its status to open."""
        result = cli_runner.invoke(main, ["unblock", "blk-1"])
        assert result.exit_code == 0
        assert "Unblocked blk-1: Blocked one" in result.output

        conn = sqlite3.connect(str(self._db_path))
        row = conn.execute("SELECT status FROM issues WHERE id = 'blk-1'").fetchone()
        conn.close()
        assert row is not None
        assert row[0] == "open"

    def test_unblock_all_sets_all_blocked_to_open(self, cli_runner: CliRunner) -> None:
        """--all unblocks every blocked bead in the database."""
        result = cli_runner.invoke(main, ["unblock", "--all"])
        assert result.exit_code == 0
        assert "Unblocked blk-1" in result.output
        assert "Unblocked blk-2" in result.output

        conn = sqlite3.connect(str(self._db_path))
        rows = conn.execute(
            "SELECT id, status FROM issues WHERE id IN ('blk-1', 'blk-2')"
        ).fetchall()
        conn.close()
        statuses = {r[0]: r[1] for r in rows}
        assert statuses["blk-1"] == "open"
        assert statuses["blk-2"] == "open"

    def test_unblock_all_no_blocked_beads(self, cli_runner: CliRunner) -> None:
        """--all with no blocked beads shows informational message."""
        # Clear blocked status so no beads match the blocked query.
        conn = sqlite3.connect(str(self._db_path))
        conn.execute("UPDATE issues SET status = 'open' WHERE status = 'blocked'")
        conn.execute("DELETE FROM blocked_issues_cache")
        conn.commit()
        conn.close()

        result = cli_runner.invoke(main, ["unblock", "--all"])
        assert result.exit_code == 0
        assert "No blocked tasks found" in result.output

    def test_unblock_nonexistent_id(self, cli_runner: CliRunner) -> None:
        """Nonexistent bead ID produces a warning."""
        result = cli_runner.invoke(main, ["unblock", "does-not-exist"])
        assert result.exit_code == 0
        assert "Warning: does-not-exist is not a blocked task" in result.output

    def test_unblock_existing_but_not_blocked(self, cli_runner: CliRunner) -> None:
        """A bead that exists in the DB but is not blocked produces a warning."""
        result = cli_runner.invoke(main, ["unblock", "open-1"])
        assert result.exit_code == 0
        assert "Warning: open-1 is not a blocked task" in result.output
