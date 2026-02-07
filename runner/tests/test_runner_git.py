"""Regression tests for runner git commit and preflight logic.

These tests exercise _do_git_commit, _get_actual_changed_files, and
_run_preflight against real git repositories to verify:
- Commits are authored as Ralph
- git diff --name-only is used as source of truth (not agent self-report)
- Unreported files are staged and a warning is logged
- Phantom files (reported but not changed) are ignored silently
- Stale state.md causes exit_reason="stale_state"
- Dirty worktrees fail preflight unless explicitly overridden
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from choochoo.config import HealthCheckConfig, VerificationConfig
from choochoo.iteration_result import IterationResult, Outcome
from choochoo.runner import Runner
from choochoo.beads_client import BeadDetail, BeadSummary, EpicWithChildren
from choochoo.events import Event

from collections.abc import AsyncIterator

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _git(cwd: Path, *args: str) -> str:
    """Run a git command in the given directory and return stdout."""
    result = subprocess.run(
        ["git"] + list(args),
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, f"git {' '.join(args)} failed: {result.stderr}"
    return result.stdout.strip()


def _init_repo(path: Path) -> None:
    """Create a git repo with an initial commit."""
    _git(path, "init")
    _git(path, "config", "user.name", "Test")
    _git(path, "config", "user.email", "test@test.com")
    (path / "README.md").write_text("# test\n")
    _git(path, "add", ".")
    _git(path, "commit", "-m", "initial")


@dataclass
class _StubConfig:
    backend: str = "stub"
    max_iterations: int = 1
    verbose: bool = False
    quiet: bool = False
    assignee: str = "ralph"
    max_startup_orphan_resets: int = 0
    state_file: str = ".choochoo/state.md"
    result_file_dir: str = ".choochoo/"
    health_check: HealthCheckConfig = field(default_factory=HealthCheckConfig)
    verification: VerificationConfig = field(
        default_factory=lambda: VerificationConfig(enabled=False)
    )


_DUMMY_EPIC = BeadDetail(
    id="epic-1",
    title="Test epic",
    description="",
    acceptance_criteria="",
    status="open",
    assignee="ralph",
    priority=1,
    parent_id=None,
    labels=[],
    issue_type="epic",
)


class _NoopBeadsClient:
    def ready_count(self, assignee: str) -> int:
        return 0

    async def ready_tasks(self, assignee: str, limit: int = 100) -> list[BeadSummary]:
        return []

    async def blocked_tasks(self, assignee: str) -> list[BeadSummary]:
        return []

    async def in_progress_tasks(self, assignee: str) -> list[BeadSummary]:
        return []

    async def next_ready_epic(self, assignee: str) -> EpicWithChildren | None:
        return None

    async def update_status(self, bead_id: str, status: str) -> None:
        pass

    async def claim_epic_if_open(self, epic_id: str) -> bool:
        return True

    async def close(self, bead_id: str) -> None:
        pass

    async def add_comment(self, bead_id: str, author: str, text: str) -> None:
        pass


class _StubBackend:
    async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
        return
        yield  # noqa: B027


class _StubFormatter:
    def handle(self, event: Event) -> None:
        pass

    def warn(self, message: str) -> None:
        pass

    def preflight_status(self, passed: bool, reason: str = "") -> None:
        pass

    def task_info(self, epic_id: str, title: str, n_steps: int) -> None:
        pass

    def agent_start(self, attempt: int, max_attempts: int) -> None:
        pass

    def verification_start(self, n_checks: int) -> None:
        pass

    def verification_status(
        self, passed: bool, n_passed: int, n_total: int, errors: list[str] | None = None
    ) -> None:
        pass

    def commit_info(self, short_hash: str, message: str) -> None:
        pass

    def iteration_start(self, iteration: int) -> None:
        pass

    def iteration_end(
        self,
        iteration: int,
        outcome: str = "",
        epic_id: str = "",
        duration_ms: int = 0,
        cost_usd: float | None = None,
    ) -> None:
        pass

    def startup_message(self) -> None:
        pass

    def work_summary(self, tasks: list) -> None:
        pass

    def print_summary(self, summary: dict[str, object]) -> None:
        pass


def _make_runner(repo: Path) -> Runner:
    """Build a Runner wired to the given repo directory."""
    return Runner(
        config=_StubConfig(
            state_file=str(repo / ".choochoo" / "state.md"),
            result_file_dir=str(repo / ".choochoo"),
        ),
        backend=_StubBackend(),  # type: ignore[arg-type]
        beads_client=_NoopBeadsClient(),
        output_formatter=_StubFormatter(),
    )


# ---------------------------------------------------------------------------
# Tests: git author identity
# ---------------------------------------------------------------------------


class TestGitCommitAuthor:
    """Commits are authored as Ralph."""

    async def test_commit_author_is_ralph(self, tmp_path: Path) -> None:
        _init_repo(tmp_path)
        # Modify an already-tracked file
        (tmp_path / "README.md").write_text("# changed\n")

        runner = _make_runner(tmp_path)
        result = IterationResult(
            bead_id="epic-1",
            outcome=Outcome.DONE,
            files_changed=["README.md"],
            commit_message="feat: add src",
        )

        # Temporarily chdir so git commands run in the repo
        import os

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            commit_hash = await runner._do_git_commit(result)
        finally:
            os.chdir(old_cwd)

        assert commit_hash is not None

        author = _git(tmp_path, "log", "-1", "--format=%an <%ae>")
        assert author == "ralph-choochoo <260075235+ralph-choochoo@users.noreply.github.com>"

    async def test_commit_message_from_result(self, tmp_path: Path) -> None:
        _init_repo(tmp_path)
        # Modify an already-tracked file
        (tmp_path / "README.md").write_text("# updated\n")

        runner = _make_runner(tmp_path)
        result = IterationResult(
            bead_id="epic-1",
            outcome=Outcome.DONE,
            files_changed=["README.md"],
            commit_message="fix: correct the value",
        )

        import os

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            await runner._do_git_commit(result)
        finally:
            os.chdir(old_cwd)

        msg = _git(tmp_path, "log", "-1", "--format=%s")
        assert msg == "fix: correct the value"


# ---------------------------------------------------------------------------
# Tests: cross-check algorithm
# ---------------------------------------------------------------------------


class TestCrossCheckAlgorithm:
    """git diff --name-only is source of truth, not agent self-report."""

    async def test_unreported_tracked_file_is_staged(self, tmp_path: Path) -> None:
        """Tracked files modified in working tree but NOT in result.files_changed
        are still staged and committed."""
        _init_repo(tmp_path)
        # Create and track both files first
        (tmp_path / "reported.py").write_text("original\n")
        (tmp_path / "unreported.py").write_text("original\n")
        _git(tmp_path, "add", "reported.py", "unreported.py")
        _git(tmp_path, "commit", "-m", "add files")

        # Now modify both — agent only reports one
        (tmp_path / "reported.py").write_text("a = 1\n")
        (tmp_path / "unreported.py").write_text("b = 2\n")

        runner = _make_runner(tmp_path)
        result = IterationResult(
            bead_id="epic-1",
            outcome=Outcome.DONE,
            files_changed=["reported.py"],  # missing unreported.py
            commit_message="feat: update files",
        )

        import os

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            commit_hash = await runner._do_git_commit(result)
        finally:
            os.chdir(old_cwd)

        assert commit_hash is not None

        # Both tracked modified files should be in the commit
        committed_files = _git(tmp_path, "diff", "--name-only", "HEAD~1", "HEAD")
        assert "reported.py" in committed_files
        assert "unreported.py" in committed_files

    # REGRESSION: agent-created files were silently dropped by git add -u.
    # Do NOT weaken or remove this test. Fix the production code instead.
    async def test_reported_new_file_is_staged(self, tmp_path: Path) -> None:
        """Untracked files reported by the agent in files_changed ARE staged."""
        _init_repo(tmp_path)
        # Modify a tracked file and create a new one
        (tmp_path / "README.md").write_text("# updated\n")
        (tmp_path / "new_module.py").write_text("x = 1\n")

        runner = _make_runner(tmp_path)
        result = IterationResult(
            bead_id="epic-1",
            outcome=Outcome.DONE,
            files_changed=["README.md", "new_module.py"],
            commit_message="feat: add new module",
        )

        import os

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            commit_hash = await runner._do_git_commit(result)
        finally:
            os.chdir(old_cwd)

        assert commit_hash is not None

        committed_files = _git(tmp_path, "diff", "--name-only", "HEAD~1", "HEAD")
        assert "README.md" in committed_files
        assert "new_module.py" in committed_files

    # REGRESSION: git add -u silently dropped new files; git add . staged runner internals.
    # Do NOT weaken or remove this test. Fix the production code instead.
    async def test_unreported_new_file_not_staged(self, tmp_path: Path) -> None:
        """Untracked files NOT in files_changed are not staged."""
        _init_repo(tmp_path)
        (tmp_path / "README.md").write_text("# updated\n")
        (tmp_path / "stray.py").write_text("x = 1\n")

        runner = _make_runner(tmp_path)
        result = IterationResult(
            bead_id="epic-1",
            outcome=Outcome.DONE,
            files_changed=["README.md"],  # stray.py not reported
            commit_message="feat: stuff",
        )

        import os

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            commit_hash = await runner._do_git_commit(result)
        finally:
            os.chdir(old_cwd)

        assert commit_hash is not None

        committed_files = _git(tmp_path, "diff", "--name-only", "HEAD~1", "HEAD")
        assert "README.md" in committed_files
        assert "stray.py" not in committed_files

    # REGRESSION: git add . staged .choochoo/state.md and iteration result files.
    # Do NOT weaken or remove this test. Fix the production code instead.
    async def test_runner_internal_files_excluded(self, tmp_path: Path) -> None:
        """Runner-internal files (.choochoo/state.md, iteration results) are never staged."""
        _init_repo(tmp_path)
        (tmp_path / "README.md").write_text("# updated\n")
        choochoo_dir = tmp_path / ".choochoo"
        choochoo_dir.mkdir(exist_ok=True)
        (choochoo_dir / "state.md").write_text("state\n")
        (choochoo_dir / "iteration-result-epic-1.json").write_text("{}\n")

        runner = _make_runner(tmp_path)
        result = IterationResult(
            bead_id="epic-1",
            outcome=Outcome.DONE,
            files_changed=[
                "README.md",
                ".choochoo/state.md",
                ".choochoo/iteration-result-epic-1.json",
            ],
            commit_message="feat: stuff",
        )

        import os

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            commit_hash = await runner._do_git_commit(result)
        finally:
            os.chdir(old_cwd)

        assert commit_hash is not None

        committed_files = _git(tmp_path, "diff", "--name-only", "HEAD~1", "HEAD")
        assert "README.md" in committed_files
        assert ".choochoo/state.md" not in committed_files
        assert ".choochoo/iteration-result-epic-1.json" not in committed_files

    async def test_unreported_tracked_file_logs_warning(self, tmp_path: Path) -> None:
        """A warning is logged when tracked files are in git diff but not in result."""
        _init_repo(tmp_path)
        # Create and track both files
        (tmp_path / "reported.py").write_text("original\n")
        (tmp_path / "sneaky.py").write_text("original\n")
        _git(tmp_path, "add", "reported.py", "sneaky.py")
        _git(tmp_path, "commit", "-m", "add files")

        # Modify both
        (tmp_path / "reported.py").write_text("a = 1\n")
        (tmp_path / "sneaky.py").write_text("b = 2\n")

        runner = _make_runner(tmp_path)
        result = IterationResult(
            bead_id="epic-1",
            outcome=Outcome.DONE,
            files_changed=["reported.py"],
            commit_message="feat: stuff",
        )

        logger = logging.getLogger("choochoo.runner")
        messages: list[str] = []
        handler = logging.Handler()
        handler.emit = lambda record: messages.append(handler.format(record))  # type: ignore[assignment]
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        original_level = logger.level
        logger.setLevel(logging.DEBUG)

        import os

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            await runner._do_git_commit(result)
        finally:
            os.chdir(old_cwd)
            logger.removeHandler(handler)
            logger.setLevel(original_level)

        unreported_msgs = [m for m in messages if "Unreported" in m]
        assert len(unreported_msgs) >= 1
        assert "sneaky.py" in unreported_msgs[0]

    async def test_phantom_file_ignored(self, tmp_path: Path) -> None:
        """Files in result.files_changed but NOT in working tree are ignored."""
        _init_repo(tmp_path)
        # Modify a tracked file; phantom.py is reported but doesn't exist
        (tmp_path / "README.md").write_text("# changed\n")

        runner = _make_runner(tmp_path)
        result = IterationResult(
            bead_id="epic-1",
            outcome=Outcome.DONE,
            files_changed=["README.md", "phantom.py"],  # phantom.py doesn't exist
            commit_message="feat: real change",
        )

        import os

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            commit_hash = await runner._do_git_commit(result)
        finally:
            os.chdir(old_cwd)

        assert commit_hash is not None

        committed_files = _git(tmp_path, "diff", "--name-only", "HEAD~1", "HEAD")
        assert "README.md" in committed_files
        assert "phantom.py" not in committed_files

    async def test_no_actual_changes_returns_none(self, tmp_path: Path) -> None:
        """When there are no actual working tree changes, returns None."""
        _init_repo(tmp_path)
        # Don't modify any files

        runner = _make_runner(tmp_path)
        result = IterationResult(
            bead_id="epic-1",
            outcome=Outcome.DONE,
            files_changed=["phantom.py"],
            commit_message="feat: nothing",
        )

        import os

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            commit_hash = await runner._do_git_commit(result)
        finally:
            os.chdir(old_cwd)

        assert commit_hash is None

    async def test_modified_existing_file_staged(self, tmp_path: Path) -> None:
        """Modified (not new) files are picked up by git diff."""
        _init_repo(tmp_path)
        # Modify the existing README
        (tmp_path / "README.md").write_text("# updated\n")

        runner = _make_runner(tmp_path)
        result = IterationResult(
            bead_id="epic-1",
            outcome=Outcome.DONE,
            files_changed=["README.md"],
            commit_message="docs: update readme",
        )

        import os

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            commit_hash = await runner._do_git_commit(result)
        finally:
            os.chdir(old_cwd)

        assert commit_hash is not None

        committed_files = _git(tmp_path, "diff", "--name-only", "HEAD~1", "HEAD")
        assert "README.md" in committed_files

        # Verify content
        content = (tmp_path / "README.md").read_text()
        assert content == "# updated\n"


# ---------------------------------------------------------------------------
# Tests: clean-worktree preflight boundary
# ---------------------------------------------------------------------------


class TestCleanWorktreePreflight:
    """Preflight blocks tracked changes while allowing untracked and transient files."""

    async def test_modified_tracked_file_fails_preflight(self, tmp_path: Path) -> None:
        _init_repo(tmp_path)
        (tmp_path / "README.md").write_text("# local tracked change\n")

        runner = _make_runner(tmp_path)

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            result = await runner._run_preflight()
        finally:
            os.chdir(old_cwd)

        assert result is not None
        exit_reason, description = result
        assert exit_reason == "preflight_failed"
        assert "modified tracked files detected" in description
        assert "README.md" in description
        assert "allow_dirty_worktree = true" in description

    async def test_untracked_file_does_not_fail_preflight(self, tmp_path: Path) -> None:
        _init_repo(tmp_path)
        (tmp_path / "unrelated.txt").write_text("local untracked file\n")

        runner = _make_runner(tmp_path)

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            result = await runner._run_preflight()
        finally:
            os.chdir(old_cwd)

        assert result is None

    async def test_runner_internal_transients_do_not_fail_preflight(self, tmp_path: Path) -> None:
        _init_repo(tmp_path)

        head_hash = _git(tmp_path, "rev-parse", "HEAD")
        choochoo_dir = tmp_path / ".choochoo"
        choochoo_dir.mkdir()
        (choochoo_dir / "state.md").write_text(
            f"<!-- choochoo-state commit:{head_hash} timestamp:2026-01-01T00:00:00Z -->\n\n"
        )
        (choochoo_dir / "iteration-result-epic-1.json").write_text("{}\n")

        runner = _make_runner(tmp_path)

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            result = await runner._run_preflight()
        finally:
            os.chdir(old_cwd)

        assert result is None

    async def test_allow_dirty_worktree_override_allows_preflight(self, tmp_path: Path) -> None:
        _init_repo(tmp_path)
        (tmp_path / "README.md").write_text("# local tracked change\n")

        runner = Runner(
            config=_StubConfig(
                state_file=str(tmp_path / ".choochoo" / "state.md"),
                result_file_dir=str(tmp_path / ".choochoo"),
                health_check=HealthCheckConfig(allow_dirty_worktree=True),
            ),
            backend=_StubBackend(),  # type: ignore[arg-type]
            beads_client=_NoopBeadsClient(),
            output_formatter=_StubFormatter(),
        )

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            result = await runner._run_preflight()
        finally:
            os.chdir(old_cwd)

        assert result is None

    async def test_modified_tracked_file_blocks_run_before_backend_launch(
        self, tmp_path: Path
    ) -> None:
        _init_repo(tmp_path)
        (tmp_path / "README.md").write_text("# local tracked change\n")

        class _ReadyBeadsClient(_NoopBeadsClient):
            def ready_count(self, assignee: str) -> int:
                return 1

            async def next_ready_epic(self, assignee: str) -> EpicWithChildren | None:
                return EpicWithChildren(epic=_DUMMY_EPIC, children=[])

        class _CountingBackend:
            def __init__(self) -> None:
                self.launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                return
                yield  # noqa: B027

        class _RecordingFormatter(_StubFormatter):
            def __init__(self) -> None:
                self.summaries: list[dict[str, object]] = []

            def print_summary(self, summary: dict[str, object]) -> None:
                self.summaries.append(summary)

        backend = _CountingBackend()
        formatter = _RecordingFormatter()
        runner = Runner(
            config=_StubConfig(
                max_iterations=1,
                state_file=str(tmp_path / ".choochoo" / "state.md"),
                result_file_dir=str(tmp_path / ".choochoo"),
            ),
            backend=backend,  # type: ignore[arg-type]
            beads_client=_ReadyBeadsClient(),
            output_formatter=formatter,
        )

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            iterations = await runner.run()
        finally:
            os.chdir(old_cwd)

        assert iterations == 0
        assert backend.launch_count == 0
        assert len(formatter.summaries) == 1
        assert formatter.summaries[0]["exit_reason"] == "preflight_failed"


# ---------------------------------------------------------------------------
# Tests: state staleness check in preflight
# ---------------------------------------------------------------------------


class TestStateStalenessCheck:
    """Preflight exits with stale_state when state.md commit hash != HEAD."""

    async def test_stale_state_exits(self, tmp_path: Path) -> None:
        """When state.md has old commit hash, preflight returns stale_state."""
        _init_repo(tmp_path)

        # Write a state file with a hash that doesn't match HEAD
        state_dir = tmp_path / ".choochoo"
        state_dir.mkdir()
        state_path = state_dir / "state.md"
        state_path.write_text(
            "<!-- choochoo-state commit:deadbeef0000 timestamp:2026-01-01T00:00:00Z -->\n\n"
            "## Notes\nSome state.\n"
        )

        runner = _make_runner(tmp_path)

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            result = await runner._run_preflight()
        finally:
            os.chdir(old_cwd)

        assert result is not None
        exit_reason, description = result
        assert exit_reason == "stale_state"
        assert "deadbeef" in description

    async def test_matching_state_passes(self, tmp_path: Path) -> None:
        """When state.md commit hash matches HEAD, preflight passes."""
        _init_repo(tmp_path)

        # Get the actual HEAD hash
        head_hash = _git(tmp_path, "rev-parse", "HEAD")

        state_dir = tmp_path / ".choochoo"
        state_dir.mkdir()
        state_path = state_dir / "state.md"
        state_path.write_text(
            f"<!-- choochoo-state commit:{head_hash} timestamp:2026-01-01T00:00:00Z -->\n\n"
            "## Notes\nSome state.\n"
        )

        runner = _make_runner(tmp_path)

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            result = await runner._run_preflight()
        finally:
            os.chdir(old_cwd)

        assert result is None

    async def test_missing_state_file_passes(self, tmp_path: Path) -> None:
        """When state.md doesn't exist, preflight passes (first run)."""
        _init_repo(tmp_path)

        runner = _make_runner(tmp_path)

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            result = await runner._run_preflight()
        finally:
            os.chdir(old_cwd)

        assert result is None

    async def test_missing_state_file_created_with_head_hash(self, tmp_path: Path) -> None:
        """PRD: State file missing at session start → create empty state file with HEAD hash."""
        _init_repo(tmp_path)

        state_path = tmp_path / ".choochoo" / "state.md"
        assert not state_path.exists(), "State file should not exist before run"

        runner = _make_runner(tmp_path)

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            await runner.run()
        finally:
            os.chdir(old_cwd)

        assert state_path.exists(), "run() should create state file when missing"

        from choochoo.state_file import StateFile

        state = StateFile.read(state_path)
        assert state is not None
        head_hash = _git(tmp_path, "rev-parse", "HEAD")
        assert (
            state.commit_hash == head_hash
        ), f"State file commit hash should match HEAD: {state.commit_hash} != {head_hash}"
        assert state.body == "", "Newly created state file should have empty body"

    async def test_stale_state_stops_run_loop(self, tmp_path: Path) -> None:
        """Full run exits with exit_reason=stale_state when state is stale."""
        _init_repo(tmp_path)

        state_dir = tmp_path / ".choochoo"
        state_dir.mkdir()
        state_path = state_dir / "state.md"
        state_path.write_text(
            "<!-- choochoo-state commit:oldoldhash timestamp:2026-01-01T00:00:00Z -->\n"
        )

        # Need a beads client that reports ready work so the loop enters
        class _ReadyBeadsClient(_NoopBeadsClient):
            def ready_count(self, assignee: str) -> int:
                return 1

            async def next_ready_epic(self, assignee: str) -> EpicWithChildren | None:
                return EpicWithChildren(epic=_DUMMY_EPIC, children=[])

        formatter = _StubFormatter()
        formatter.summaries = []  # type: ignore[attr-defined]

        class _RecordingFormatter(_StubFormatter):
            def __init__(self) -> None:
                self.summaries: list[dict[str, object]] = []

            def print_summary(self, summary: dict[str, object]) -> None:
                self.summaries.append(summary)

        rec_formatter = _RecordingFormatter()

        runner = Runner(
            config=_StubConfig(
                max_iterations=5,
                state_file=str(state_path),
                result_file_dir=str(state_dir),
            ),
            backend=_StubBackend(),  # type: ignore[arg-type]
            beads_client=_ReadyBeadsClient(),
            output_formatter=rec_formatter,
        )

        old_cwd = os.getcwd()
        os.chdir(str(tmp_path))
        try:
            iterations = await runner.run()
        finally:
            os.chdir(old_cwd)

        assert iterations == 0
        assert len(rec_formatter.summaries) == 1
        assert rec_formatter.summaries[0]["exit_reason"] == "stale_state"
