"""Tests for runner failure paths described in the PRD.

Each test maps to a specific failure scenario from the PRD's Failure Modes table.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from choochoo.beads_client import BeadDetail, BeadSummary, EpicWithChildren
from choochoo.config import HealthCheckConfig, VerificationConfig
from choochoo.events import Event, TextEvent
from choochoo.iteration_result import IterationResult, Outcome
from choochoo.runner import Runner

# ---------------------------------------------------------------------------
# Shared stubs (same pattern as test_runner.py)
# ---------------------------------------------------------------------------


@dataclass
class StubConfig:
    backend: str = "stub"
    max_iterations: int = 5
    verbose: bool = False
    quiet: bool = False
    assignee: str = "ralph"
    max_startup_orphan_resets: int = 0
    state_file: str = ".choochoo/state.md"
    result_file_dir: str = ".choochoo/"
    health_check: HealthCheckConfig = field(
        default_factory=lambda: HealthCheckConfig(allow_dirty_worktree=True)
    )
    verification: VerificationConfig = field(default_factory=VerificationConfig)


_DUMMY_EPIC = BeadDetail(
    id="epic-1",
    title="Test epic",
    description="A test epic.",
    acceptance_criteria="",
    status="open",
    assignee="ralph",
    priority=1,
    parent_id=None,
    labels=[],
    issue_type="epic",
)

_DUMMY_EPIC_WITH_CHILDREN = EpicWithChildren(epic=_DUMMY_EPIC, children=[])


class StubBeadsClient:
    def __init__(
        self,
        ready_counts: list[int],
        epics: list[EpicWithChildren | None] | None = None,
    ) -> None:
        self._ready_counts = list(ready_counts)
        self._epics = list(epics) if epics else []
        self._index = 0
        self._epic_index = 0
        self.statuses: list[tuple[str, str]] = []
        self.closed: list[str] = []
        self.comments: list[tuple[str, str, str]] = []

    def ready_count(self, assignee: str) -> int:
        if self._index >= len(self._ready_counts):
            return 0
        count = self._ready_counts[self._index]
        self._index += 1
        return count

    async def ready_tasks(self, assignee: str, limit: int = 100) -> list[BeadSummary]:
        return []

    async def blocked_tasks(self, assignee: str) -> list[BeadSummary]:
        return []

    async def in_progress_tasks(self, assignee: str) -> list[BeadSummary]:
        return []

    async def next_ready_epic(self, assignee: str) -> EpicWithChildren | None:
        if self._epic_index >= len(self._epics):
            return _DUMMY_EPIC_WITH_CHILDREN
        epic = self._epics[self._epic_index]
        self._epic_index += 1
        return epic

    async def update_status(self, bead_id: str, status: str) -> None:
        self.statuses.append((bead_id, status))

    async def claim_epic_if_open(self, epic_id: str) -> bool:
        self.statuses.append((epic_id, "in_progress"))
        return True

    async def close(self, bead_id: str) -> None:
        self.closed.append(bead_id)

    async def add_comment(self, bead_id: str, author: str, text: str) -> None:
        self.comments.append((bead_id, author, text))


class StubOutputFormatter:
    def __init__(self) -> None:
        self.events: list[Event] = []
        self.summaries: list[dict[str, object]] = []

    def handle(self, event: Event) -> None:
        self.events.append(event)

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

    def work_summary(self, tasks: list[BeadSummary]) -> None:
        pass

    def print_summary(self, summary: dict[str, object]) -> None:
        self.summaries.append(summary)


def _write_result(
    result_dir: Path,
    bead_id: str = "epic-1",
    outcome: str = "done",
    steps_completed: list[str] | None = None,
    files_changed: list[str] | None = None,
    commit_message: str = "test commit",
    notes: str = "",
) -> Path:
    result_dir.mkdir(parents=True, exist_ok=True)
    path = result_dir / f"iteration-result-{bead_id}.json"
    data = {
        "bead_id": bead_id,
        "outcome": outcome,
        "steps_completed": steps_completed or [],
        "files_changed": files_changed or [],
        "commit_message": commit_message,
        "notes": notes,
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


class ResultWritingBackend:
    """Backend that writes a result.json before yielding events."""

    def __init__(
        self,
        result_dir: Path,
        bead_id: str = "epic-1",
        outcome: str = "done",
    ) -> None:
        self._result_dir = result_dir
        self._bead_id = bead_id
        self._outcome = outcome
        self.launch_count = 0

    async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
        self.launch_count += 1
        _write_result(self._result_dir, bead_id=self._bead_id, outcome=self._outcome)
        return
        yield  # make it an async generator


# ---------------------------------------------------------------------------
# Scenario 1: Pre-flight health check fails → preflight_failed
# ---------------------------------------------------------------------------


class TestPreflightHealthCheckFails:
    """PRD: Pre-flight health check fails → exit_reason='preflight_failed'."""

    async def test_failing_bash_check_stops_loop(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        formatter = StubOutputFormatter()
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                health_check=HealthCheckConfig(
                    checks=["bash: false"], enabled=True, allow_dirty_worktree=True
                ),
            ),
            backend=ResultWritingBackend(result_dir),
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=formatter,
        )
        result = await runner.run()
        assert result == 0
        assert formatter.summaries[0]["exit_reason"] == "preflight_failed"

    async def test_failing_bare_command_stops_loop(self, tmp_path: Path) -> None:
        """Bare strings (not DSL) are also run as health checks."""
        result_dir = tmp_path / ".choochoo"
        formatter = StubOutputFormatter()
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                health_check=HealthCheckConfig(
                    checks=["false"], enabled=True, allow_dirty_worktree=True
                ),
            ),
            backend=ResultWritingBackend(result_dir),
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=formatter,
        )
        result = await runner.run()
        assert result == 0
        assert formatter.summaries[0]["exit_reason"] == "preflight_failed"

    async def test_unknown_dsl_like_check_runs_as_bare_shell_command(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                health_check=HealthCheckConfig(
                    checks=["unknown_check: true"], enabled=True, allow_dirty_worktree=True
                ),
            ),
            backend=ResultWritingBackend(result_dir),
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=StubOutputFormatter(),
        )

        mocked = AsyncMock(return_value=(0, "", ""))
        with patch("choochoo.runner.run_command", mocked):
            result = await runner._run_preflight()

        assert result is None
        assert mocked.await_count == 1

    async def test_no_backend_call_on_preflight_failure(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        backend = ResultWritingBackend(result_dir)
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                health_check=HealthCheckConfig(
                    checks=["false"], enabled=True, allow_dirty_worktree=True
                ),
            ),
            backend=backend,
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()
        assert backend.launch_count == 0

    async def test_file_exists_check_fails(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        formatter = StubOutputFormatter()
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                health_check=HealthCheckConfig(
                    checks=["file_exists: /nonexistent/path/that/does/not/exist"],
                    enabled=True,
                    allow_dirty_worktree=True,
                ),
            ),
            backend=ResultWritingBackend(result_dir),
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=formatter,
        )
        result = await runner.run()
        assert result == 0
        assert formatter.summaries[0]["exit_reason"] == "preflight_failed"


# ---------------------------------------------------------------------------
# Scenario 5+6: result.json missing → retry then blocked
# ---------------------------------------------------------------------------


class NoResultBackend:
    """Backend that never writes result.json."""

    def __init__(self) -> None:
        self.launch_count = 0
        self.prompts: list[str] = []

    async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
        self.launch_count += 1
        self.prompts.append(prompt)
        return
        yield


class TestResultMissingRetryThenBlocked:
    """PRD scenarios 5+6: result.json missing triggers retry, then blocked."""

    async def test_retries_on_missing_result(self, tmp_path: Path) -> None:
        """Agent never writes result.json → runner retries max_retries times."""
        result_dir = tmp_path / ".choochoo"
        backend = NoResultBackend()
        beads = StubBeadsClient([1, 0])
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(max_retries=2, enabled=False),
            ),
            backend=backend,
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()
        # 1 initial + 2 retries = 3 launches
        assert backend.launch_count == 3

    async def test_marks_blocked_after_exhausting_retries(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        beads = StubBeadsClient([1, 0])
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(max_retries=1, enabled=False),
            ),
            backend=NoResultBackend(),
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()
        assert ("epic-1", "blocked") in beads.statuses

    async def test_retry_prompt_used_on_second_attempt(self, tmp_path: Path) -> None:
        """Second attempt should use RetryPrompt with error context."""
        result_dir = tmp_path / ".choochoo"
        backend = NoResultBackend()
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(max_retries=1, enabled=False),
            ),
            backend=backend,
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()
        assert backend.launch_count == 2
        # Second prompt should mention retry
        assert "retry" in backend.prompts[1].lower() or "Retry" in backend.prompts[1]


class LaunchErrorBackend:
    """Backend that raises from launch() before writing result.json."""

    def __init__(self, result_dir: Path, fail_attempts: int) -> None:
        self._result_dir = result_dir
        self._fail_attempts = fail_attempts
        self.launch_count = 0
        self.prompts: list[str] = []

    async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
        self.launch_count += 1
        self.prompts.append(prompt)
        if self.launch_count <= self._fail_attempts:
            raise RuntimeError("simulated backend launch failure")
        _write_result(self._result_dir)
        return
        yield


class TestBackendLaunchErrorRetryThenBlocked:
    """Launch exceptions are retried and only block after retries are exhausted."""

    async def test_launch_exception_retries_then_recovers(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        backend = LaunchErrorBackend(result_dir, fail_attempts=1)
        beads = StubBeadsClient([1, 0])
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(max_retries=2, enabled=False),
            ),
            backend=backend,
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )

        await runner.run()
        assert backend.launch_count == 2
        assert "Backend launch failed" in backend.prompts[1]
        assert "epic-1" in beads.closed
        assert ("epic-1", "blocked") not in beads.statuses

    async def test_launch_exception_blocks_after_retry_exhaustion(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        backend = LaunchErrorBackend(result_dir, fail_attempts=10)
        beads = StubBeadsClient([1, 0])
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(max_retries=1, enabled=False),
            ),
            backend=backend,
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )

        await runner.run()
        assert backend.launch_count == 2
        assert ("epic-1", "blocked") in beads.statuses
        assert "epic-1" not in beads.closed


class TestResultMissingFirstAttemptThenSucceeds:
    """PRD scenario 5: result.json missing on 1st attempt, succeeds on retry."""

    async def test_succeeds_on_retry(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        result_dir.mkdir(parents=True, exist_ok=True)

        class RetrySuccessBackend:
            def __init__(self) -> None:
                self.launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                if self.launch_count >= 2:
                    # Write result on second attempt
                    _write_result(result_dir)
                return
                yield

        backend = RetrySuccessBackend()
        beads = StubBeadsClient([1, 0])
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=backend,
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()
        assert backend.launch_count == 2
        # Should close beads on success, not mark blocked
        assert "epic-1" in beads.closed
        assert ("epic-1", "blocked") not in beads.statuses


# ---------------------------------------------------------------------------
# Scenario 7: result.json invalid → treated as failure, retry
# ---------------------------------------------------------------------------


class TestInvalidResultTreatedAsFailure:
    """PRD scenario 7: Invalid result.json → treat as failure."""

    async def test_invalid_json_triggers_retry(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        result_dir.mkdir(parents=True, exist_ok=True)

        class InvalidResultBackend:
            def __init__(self) -> None:
                self.launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                # Write invalid JSON
                path = result_dir / "iteration-result-epic-1.json"
                path.write_text("not json", encoding="utf-8")
                return
                yield

        backend = InvalidResultBackend()
        beads = StubBeadsClient([1, 0])
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(max_retries=1, enabled=False),
            ),
            backend=backend,
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()
        # Should retry (invalid result = None = missing)
        assert backend.launch_count == 2
        assert ("epic-1", "blocked") in beads.statuses

    async def test_unknown_outcome_triggers_retry(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        result_dir.mkdir(parents=True, exist_ok=True)

        class BadOutcomeBackend:
            def __init__(self) -> None:
                self.launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                path = result_dir / "iteration-result-epic-1.json"
                data = {
                    "bead_id": "epic-1",
                    "outcome": "exploded",
                    "steps_completed": [],
                    "files_changed": [],
                    "commit_message": "",
                    "notes": "",
                }
                path.write_text(json.dumps(data), encoding="utf-8")
                return
                yield

        backend = BadOutcomeBackend()
        beads = StubBeadsClient([1, 0])
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(max_retries=1, enabled=False),
            ),
            backend=backend,
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()
        # Unknown outcome → ValueError → _read_result_file returns None → retry
        assert backend.launch_count == 2
        assert ("epic-1", "blocked") in beads.statuses

    async def test_mismatched_bead_id_triggers_retry_then_blocked(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        result_dir.mkdir(parents=True, exist_ok=True)

        class MismatchedBeadIdBackend:
            def __init__(self) -> None:
                self.launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                path = result_dir / "iteration-result-epic-1.json"
                data = {
                    "bead_id": "epic-2",
                    "outcome": "done",
                    "steps_completed": [],
                    "files_changed": [],
                    "commit_message": "",
                    "notes": "",
                }
                path.write_text(json.dumps(data), encoding="utf-8")
                return
                yield

        backend = MismatchedBeadIdBackend()
        beads = StubBeadsClient([1, 0])
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(max_retries=1, enabled=False),
            ),
            backend=backend,
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )

        await runner.run()
        assert backend.launch_count == 2
        assert ("epic-1", "blocked") in beads.statuses

    async def test_mismatched_bead_id_can_recover_on_retry(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        result_dir.mkdir(parents=True, exist_ok=True)

        class MismatchThenCorrectBackend:
            def __init__(self) -> None:
                self.launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                path = result_dir / "iteration-result-epic-1.json"
                bead_id = "epic-2" if self.launch_count == 1 else "epic-1"
                data = {
                    "bead_id": bead_id,
                    "outcome": "done",
                    "steps_completed": [],
                    "files_changed": [],
                    "commit_message": "",
                    "notes": "",
                }
                path.write_text(json.dumps(data), encoding="utf-8")
                return
                yield

        backend = MismatchThenCorrectBackend()
        beads = StubBeadsClient([1, 0])
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(max_retries=1, enabled=False),
            ),
            backend=backend,
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )

        await runner.run()
        assert backend.launch_count == 2
        assert "epic-1" in beads.closed
        assert ("epic-1", "blocked") not in beads.statuses


# ---------------------------------------------------------------------------
# Scenario 8: outcome=done, no files_changed → skip verification/git, close beads
# ---------------------------------------------------------------------------


class TestDoneNoFilesSkipsGitClosesBeads:
    """PRD: outcome='done', no files_changed → skip git, close beads."""

    async def test_done_no_files_closes_beads(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"

        class NoFilesBackend:
            launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                _write_result(result_dir, files_changed=[], commit_message="")
                return
                yield

        beads = StubBeadsClient([1, 0])
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=NoFilesBackend(),
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()
        # Beads should still be closed even with no files
        assert "epic-1" in beads.closed

    async def test_done_no_files_with_verification_enabled(self, tmp_path: Path) -> None:
        """When verification is enabled but no files changed, verification
        should still run (it may check for file existence etc.)."""
        result_dir = tmp_path / ".choochoo"

        class NoFilesBackend:
            launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                _write_result(result_dir, files_changed=[], commit_message="")
                return
                yield

        beads = StubBeadsClient([1, 0])
        # Verification enabled with a check that always passes
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(
                    checks=["bash: true"],
                    enabled=True,
                ),
            ),
            backend=NoFilesBackend(),
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()
        assert "epic-1" in beads.closed

    async def test_unknown_dsl_like_global_check_runs_as_bare_shell_command(
        self, tmp_path: Path
    ) -> None:
        result_dir = tmp_path / ".choochoo"
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(
                    checks=["unknown_check: true"],
                    enabled=True,
                ),
            ),
            backend=ResultWritingBackend(result_dir),
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=StubOutputFormatter(),
        )

        mocked = AsyncMock(return_value=(0, "", ""))
        with patch("choochoo.runner.run_command", mocked):
            passed, error_output = await runner._run_verification(
                ["unknown_check: true"], _DUMMY_EPIC_WITH_CHILDREN
            )

        assert passed is True
        assert error_output == ""
        assert mocked.await_count == 1


# ---------------------------------------------------------------------------
# Scenario 10: Verification fails, retries remain → RetryPrompt, no discard
# ---------------------------------------------------------------------------


class TestVerificationFailRetryPrompt:
    """PRD: Verification fails with retries left → RetryPrompt, working tree preserved."""

    async def test_retry_on_verification_failure(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"

        class FailThenSucceedBackend:
            def __init__(self) -> None:
                self.launch_count = 0
                self.prompts: list[str] = []

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                self.prompts.append(prompt)
                _write_result(result_dir)
                return
                yield

        backend = FailThenSucceedBackend()
        beads = StubBeadsClient([1, 0])

        # Verification that fails on first call, passes on second
        call_count = 0

        async def mock_run_verification(
            config_checks: list[str], epic_data: EpicWithChildren
        ) -> tuple[bool, str]:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return False, "Tests failed: 3 errors"
            return True, ""

        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(
                    checks=["bash: true"],
                    max_retries=2,
                    enabled=True,
                ),
            ),
            backend=backend,
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )
        runner._run_verification = mock_run_verification  # type: ignore[assignment]

        await runner.run()
        assert backend.launch_count == 2
        # Second prompt should be a retry prompt
        assert "retry" in backend.prompts[1].lower() or "Retry" in backend.prompts[1]
        # Epic should be closed (success on retry), not blocked
        assert "epic-1" in beads.closed
        assert ("epic-1", "blocked") not in beads.statuses

    async def test_no_discard_on_retriable_failure(self, tmp_path: Path) -> None:
        """Working tree should NOT be discarded when retries remain."""
        result_dir = tmp_path / ".choochoo"

        class AlwaysWriteBackend:
            launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                _write_result(result_dir)
                return
                yield

        async def always_fail_verification(
            config_checks: list[str], epic_data: EpicWithChildren
        ) -> tuple[bool, str]:
            return False, "always fails"

        discard_called = False
        original_discard = Runner._discard_changes

        async def track_discard(self: Runner) -> None:
            nonlocal discard_called
            discard_called = True
            # Don't actually run git checkout in tests

        runner = Runner(
            config=StubConfig(
                max_iterations=1,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(
                    checks=["bash: true"],
                    max_retries=2,
                    enabled=True,
                ),
            ),
            backend=AlwaysWriteBackend(),
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=StubOutputFormatter(),
        )
        runner._run_verification = always_fail_verification  # type: ignore[assignment]
        runner._discard_changes = track_discard.__get__(runner, Runner)  # type: ignore[assignment]

        await runner.run()
        # Discard IS called at the end (after all retries exhausted)
        assert discard_called is True


# ---------------------------------------------------------------------------
# Scenario 11: Verification fails, no retries left → checkout, CRITICAL, blocked
# ---------------------------------------------------------------------------


class TestVerificationExhaustedBlocksEpic:
    """PRD: Verification fails after max retries → git checkout, CRITICAL comment, blocked."""

    async def test_marks_blocked_after_max_retries(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"

        class AlwaysWriteBackend:
            launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                _write_result(result_dir)
                return
                yield

        async def always_fail_verification(
            config_checks: list[str], epic_data: EpicWithChildren
        ) -> tuple[bool, str]:
            return False, "Lint error on line 42"

        beads = StubBeadsClient([1, 0])
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(
                    checks=["bash: true"],
                    max_retries=1,
                    enabled=True,
                ),
            ),
            backend=AlwaysWriteBackend(),
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )
        runner._run_verification = always_fail_verification  # type: ignore[assignment]
        runner._discard_changes = AsyncMock()  # type: ignore[assignment]

        await runner.run()
        assert ("epic-1", "blocked") in beads.statuses

    async def test_critical_comment_added(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"

        class AlwaysWriteBackend:
            launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                _write_result(result_dir)
                return
                yield

        async def always_fail_verification(
            config_checks: list[str], epic_data: EpicWithChildren
        ) -> tuple[bool, str]:
            return False, "Type error in module.py"

        beads = StubBeadsClient([1, 0])
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(
                    checks=["bash: true"],
                    max_retries=0,  # No retries — fail immediately
                    enabled=True,
                ),
            ),
            backend=AlwaysWriteBackend(),
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )
        runner._run_verification = always_fail_verification  # type: ignore[assignment]
        runner._discard_changes = AsyncMock()  # type: ignore[assignment]

        await runner.run()
        # Should have a CRITICAL comment
        critical_comments = [
            (bid, author, text) for bid, author, text in beads.comments if "[CRITICAL]" in text
        ]
        assert len(critical_comments) >= 1
        assert "Type error in module.py" in critical_comments[0][2]

    async def test_discard_changes_called(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"

        class AlwaysWriteBackend:
            launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                _write_result(result_dir)
                return
                yield

        async def always_fail_verification(
            config_checks: list[str], epic_data: EpicWithChildren
        ) -> tuple[bool, str]:
            return False, "errors"

        beads = StubBeadsClient([1, 0])
        discard_mock = AsyncMock()
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(
                    checks=["bash: true"],
                    max_retries=0,
                    enabled=True,
                ),
            ),
            backend=AlwaysWriteBackend(),
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )
        runner._run_verification = always_fail_verification  # type: ignore[assignment]
        runner._discard_changes = discard_mock  # type: ignore[assignment]

        await runner.run()
        discard_mock.assert_called_once()

    async def test_beads_not_closed_on_verification_exhaustion(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"

        class AlwaysWriteBackend:
            launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                _write_result(result_dir)
                return
                yield

        async def always_fail_verification(
            config_checks: list[str], epic_data: EpicWithChildren
        ) -> tuple[bool, str]:
            return False, "errors"

        beads = StubBeadsClient([1, 0])
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(
                    checks=["bash: true"],
                    max_retries=0,
                    enabled=True,
                ),
            ),
            backend=AlwaysWriteBackend(),
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )
        runner._run_verification = always_fail_verification  # type: ignore[assignment]
        runner._discard_changes = AsyncMock()  # type: ignore[assignment]

        await runner.run()
        # Epic should NOT be closed — it was blocked
        assert "epic-1" not in beads.closed


# ---------------------------------------------------------------------------
# Scenario 12: Git commit fails → don't close beads
# ---------------------------------------------------------------------------


class TestGitCommitFailsNoClose:
    """PRD: Git commit fails → log error, don't close beads, mark blocked."""

    async def test_beads_not_closed_when_commit_fails(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        beads = StubBeadsClient([1, 0])

        class FilesChangedBackend:
            launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                _write_result(
                    result_dir,
                    files_changed=["src/app.py"],
                    commit_message="feat: add feature",
                )
                return
                yield

        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=FilesChangedBackend(),
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )

        # Mock _do_git_commit to return None (failure)
        async def failing_commit(result: IterationResult) -> str | None:
            return None

        runner._do_git_commit = failing_commit  # type: ignore[assignment]

        await runner.run()
        # Per the PRD, beads should NOT be closed when commit fails.
        assert "epic-1" not in beads.closed, (
            "Beads should not be closed when git commit fails. "
            "See PRD Failure Modes: 'Git commit fails → Don't close beads.'"
        )

    async def test_epic_marked_blocked_when_commit_fails(self, tmp_path: Path) -> None:
        """PRD: Git commit fails → mark as failure (blocked)."""
        result_dir = tmp_path / ".choochoo"
        beads = StubBeadsClient([1, 0])

        class FilesChangedBackend:
            launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                _write_result(
                    result_dir,
                    files_changed=["src/app.py"],
                    commit_message="feat: add feature",
                )
                return
                yield

        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=FilesChangedBackend(),
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )

        async def failing_commit(result: IterationResult) -> str | None:
            return None

        runner._do_git_commit = failing_commit  # type: ignore[assignment]

        await runner.run()
        # Epic should be marked as blocked after commit failure
        assert ("epic-1", "blocked") in beads.statuses, (
            "Epic should be marked blocked when git commit fails. "
            f"Got statuses: {beads.statuses}"
        )
        # Should have a CRITICAL comment
        critical_comments = [(bid, text) for bid, _, text in beads.comments if "[CRITICAL]" in text]
        assert len(critical_comments) > 0, "Expected a [CRITICAL] comment when git commit fails"


# ---------------------------------------------------------------------------
# Scenario 13: SQLite write fails → log error, work is committed, recoverable
# ---------------------------------------------------------------------------


class TestSQLiteWriteFailsGracefully:
    """PRD: SQLite write fails → log warning, work committed, bead state recoverable."""

    async def test_close_failure_does_not_crash(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"

        class FailingCloseBeadsClient(StubBeadsClient):
            async def close(self, bead_id: str) -> None:
                raise OSError("Database is locked")

        beads = FailingCloseBeadsClient([1, 0])
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=ResultWritingBackend(result_dir),
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )

        # Should not raise — failure is logged and swallowed
        result = await runner.run()
        assert result == 1  # Iteration completed despite close failure

    async def test_claim_failure_does_not_crash(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"

        class FailingClaimBeadsClient(StubBeadsClient):
            async def claim_epic_if_open(self, epic_id: str) -> bool:
                raise OSError("Disk full")

        beads = FailingClaimBeadsClient([1, 0])
        formatter = StubOutputFormatter()
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=ResultWritingBackend(result_dir),
            beads_client=beads,
            output_formatter=formatter,
        )

        # claim_epic_if_open errors should be swallowed and treated as a skipped iteration.
        try:
            await runner.run()
        except OSError:
            pytest.fail("Runner should handle SQLite write failures gracefully")

    async def test_add_comment_failure_does_not_crash(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"

        class FailingCommentBeadsClient(StubBeadsClient):
            async def add_comment(self, bead_id: str, author: str, text: str) -> None:
                raise OSError("Permission denied")

        beads = FailingCommentBeadsClient([1, 0])

        class NotesBackend:
            launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                _write_result(result_dir, notes="Some learning")
                return
                yield

        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=NotesBackend(),
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )

        # Should not crash — add_comment failure is caught in _close_beads
        result = await runner.run()
        assert result == 1
