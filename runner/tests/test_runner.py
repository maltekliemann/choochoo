"""Tests for the runner loop."""

from __future__ import annotations

import json
import logging
import signal
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from choochoo.beads_client import BeadDetail, BeadSummary, EpicWithChildren
from choochoo.config import HealthCheckConfig, VerificationConfig
from choochoo.events import Event, ResultEvent, TextEvent, UsageEvent
from choochoo.iteration_result import IterationResult, Outcome
from choochoo.runner import Runner

# ---------------------------------------------------------------------------
# Stub config
# ---------------------------------------------------------------------------


@dataclass
class StubConfig:
    """Minimal Config implementation for tests."""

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


# ---------------------------------------------------------------------------
# Stub beads clients
# ---------------------------------------------------------------------------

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
    """BeadsClient that returns a controllable ready count."""

    def __init__(
        self,
        ready_counts: list[int],
        epics: list[EpicWithChildren | None] | None = None,
        claim_results: list[bool] | None = None,
    ) -> None:
        self._ready_counts = list(ready_counts)
        self._epics = list(epics) if epics else []
        self._claim_results = list(claim_results) if claim_results is not None else None
        self._index = 0
        self._epic_index = 0
        self.statuses: list[tuple[str, str]] = []
        self.claim_attempts: list[str] = []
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
            # Auto-return dummy epic if ready_count > 0
            return _DUMMY_EPIC_WITH_CHILDREN
        epic = self._epics[self._epic_index]
        self._epic_index += 1
        return epic

    async def update_status(self, bead_id: str, status: str) -> None:
        self.statuses.append((bead_id, status))

    async def claim_epic_if_open(self, epic_id: str) -> bool:
        self.claim_attempts.append(epic_id)
        if self._claim_results is not None:
            claimed = self._claim_results.pop(0) if self._claim_results else False
        else:
            claimed = True
        if claimed:
            self.statuses.append((epic_id, "in_progress"))
        return claimed

    async def close(self, bead_id: str) -> None:
        self.closed.append(bead_id)

    async def add_comment(self, bead_id: str, author: str, text: str) -> None:
        self.comments.append((bead_id, author, text))


class ShutdownBeadsClient:
    """BeadsClient that sets the runner's shutdown flag on in_progress_tasks."""

    def __init__(self, runner: Runner | None) -> None:
        self._runner = runner
        self.statuses: list[tuple[str, str]] = []
        self.closed: list[str] = []
        self.comments: list[tuple[str, str, str]] = []

    def ready_count(self, assignee: str) -> int:
        return 1

    async def ready_tasks(self, assignee: str, limit: int = 100) -> list[BeadSummary]:
        return []

    async def blocked_tasks(self, assignee: str) -> list[BeadSummary]:
        return []

    async def in_progress_tasks(self, assignee: str) -> list[BeadSummary]:
        if self._runner is not None:
            self._runner._shutdown = True
        return []

    async def next_ready_epic(self, assignee: str) -> EpicWithChildren | None:
        return _DUMMY_EPIC_WITH_CHILDREN

    async def update_status(self, bead_id: str, status: str) -> None:
        self.statuses.append((bead_id, status))

    async def claim_epic_if_open(self, epic_id: str) -> bool:
        self.statuses.append((epic_id, "in_progress"))
        return True

    async def close(self, bead_id: str) -> None:
        self.closed.append(bead_id)

    async def add_comment(self, bead_id: str, author: str, text: str) -> None:
        self.comments.append((bead_id, author, text))


class OrphanBeadsClient:
    """BeadsClient that returns orphaned in-progress tasks."""

    def __init__(
        self,
        orphans: list[BeadSummary],
        ready_counts: list[int] | None = None,
    ) -> None:
        self._orphans = orphans
        self._ready_counts = list(ready_counts) if ready_counts else [0]
        self._index = 0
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
        return self._orphans

    async def next_ready_epic(self, assignee: str) -> EpicWithChildren | None:
        return _DUMMY_EPIC_WITH_CHILDREN

    async def update_status(self, bead_id: str, status: str) -> None:
        self.statuses.append((bead_id, status))

    async def claim_epic_if_open(self, epic_id: str) -> bool:
        self.statuses.append((epic_id, "in_progress"))
        return True

    async def close(self, bead_id: str) -> None:
        self.closed.append(bead_id)

    async def add_comment(self, bead_id: str, author: str, text: str) -> None:
        self.comments.append((bead_id, author, text))


# ---------------------------------------------------------------------------
# Stub backend
# ---------------------------------------------------------------------------


class StubBackend:
    """Backend that yields a fixed sequence of events per iteration."""

    def __init__(self, events_per_iteration: list[list[Event]]) -> None:
        self._events = list(events_per_iteration)
        self._index = 0
        self.launch_count = 0

    async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
        self.launch_count += 1
        events = self._events[self._index] if self._index < len(self._events) else []
        self._index += 1
        for event in events:
            yield event


# ---------------------------------------------------------------------------
# Stub output formatter
# ---------------------------------------------------------------------------


class StubOutputFormatter:
    """OutputFormatter that records calls."""

    def __init__(self) -> None:
        self.events: list[Event] = []
        self.iteration_starts: list[int] = []
        self.iteration_ends: list[int] = []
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
        self.iteration_starts.append(iteration)

    def iteration_end(
        self,
        iteration: int,
        outcome: str = "",
        epic_id: str = "",
        duration_ms: int = 0,
        cost_usd: float | None = None,
    ) -> None:
        self.iteration_ends.append(iteration)

    def startup_message(self) -> None:
        pass

    def work_summary(self, tasks: list[BeadSummary]) -> None:
        pass

    def print_summary(self, summary: dict[str, object]) -> None:
        self.summaries.append(summary)


# ---------------------------------------------------------------------------
# Helper: write a result.json for the agent stub
# ---------------------------------------------------------------------------


def _write_result(
    result_dir: Path,
    bead_id: str = "epic-1",
    outcome: str = "done",
    steps_completed: list[str] | None = None,
    files_changed: list[str] | None = None,
    commit_message: str = "test commit",
    notes: str = "",
) -> Path:
    """Write a result JSON file and return its path."""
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


# ---------------------------------------------------------------------------
# Backend that writes result.json before yielding events
# ---------------------------------------------------------------------------


class ResultWritingBackend:
    """Backend that writes a result.json file before yielding events."""

    def __init__(
        self,
        result_dir: Path,
        bead_id: str = "epic-1",
        outcome: str = "done",
        events_per_iteration: list[list[Event]] | None = None,
    ) -> None:
        self._result_dir = result_dir
        self._bead_id = bead_id
        self._outcome = outcome
        self._events = list(events_per_iteration) if events_per_iteration else [[]]
        self._index = 0
        self.launch_count = 0

    async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
        self.launch_count += 1
        # Write result.json
        _write_result(self._result_dir, bead_id=self._bead_id, outcome=self._outcome)
        events = self._events[self._index] if self._index < len(self._events) else []
        self._index += 1
        for event in events:
            yield event


# ---------------------------------------------------------------------------
# Tests: exit reasons
# ---------------------------------------------------------------------------


class TestRunSummaryExitReasons:
    """Tests that the summary reports the correct exit reason."""

    async def test_exit_reason_no_work(self) -> None:
        formatter = StubOutputFormatter()
        runner = Runner(
            config=StubConfig(max_iterations=10),
            backend=StubBackend([]),
            beads_client=StubBeadsClient([0]),
            output_formatter=formatter,
        )
        result = await runner.run()
        assert result == 0
        assert len(formatter.summaries) == 1
        assert formatter.summaries[0]["exit_reason"] == "no_work"

    async def test_exit_reason_max_iterations(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        formatter = StubOutputFormatter()
        runner = Runner(
            config=StubConfig(
                max_iterations=2,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=ResultWritingBackend(result_dir),
            beads_client=StubBeadsClient([1, 1, 1]),
            output_formatter=formatter,
        )
        result = await runner.run()
        assert result == 2
        assert len(formatter.summaries) == 1
        assert formatter.summaries[0]["exit_reason"] == "max_iterations"

    async def test_exit_reason_shutdown_signal(self) -> None:
        formatter = StubOutputFormatter()
        runner = Runner(
            config=StubConfig(max_iterations=10),
            backend=StubBackend([]),
            beads_client=ShutdownBeadsClient(runner=None),
            output_formatter=formatter,
        )
        runner.beads_client._runner = runner  # type: ignore[union-attr]
        result = await runner.run()
        assert result == 0
        assert len(formatter.summaries) == 1
        assert formatter.summaries[0]["exit_reason"] == "shutdown_signal"


# ---------------------------------------------------------------------------
# Tests: iteration counting
# ---------------------------------------------------------------------------


class TestRunSummaryIterationCount:
    async def test_zero_iterations(self) -> None:
        formatter = StubOutputFormatter()
        runner = Runner(
            config=StubConfig(max_iterations=5),
            backend=StubBackend([]),
            beads_client=StubBeadsClient([0]),
            output_formatter=formatter,
        )
        await runner.run()
        assert len(formatter.summaries) == 1
        assert formatter.summaries[0]["total_iterations"] == 0

    async def test_multiple_iterations(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        formatter = StubOutputFormatter()
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=ResultWritingBackend(result_dir),
            beads_client=StubBeadsClient([1, 1, 1, 0]),
            output_formatter=formatter,
        )
        await runner.run()
        assert len(formatter.summaries) == 1
        assert formatter.summaries[0]["total_iterations"] == 3


# ---------------------------------------------------------------------------
# Tests: run summary cost aggregation
# ---------------------------------------------------------------------------


class TestRunSummaryTotalCost:
    async def test_total_cost_aggregates_per_iteration(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        formatter = StubOutputFormatter()
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=ResultWritingBackend(
                result_dir,
                events_per_iteration=[
                    [ResultEvent(success=True, duration_ms=1000, total_cost_usd=0.05)],
                    [ResultEvent(success=True, duration_ms=1000, total_cost_usd=0.07)],
                ],
            ),
            beads_client=StubBeadsClient([1, 1, 0]),
            output_formatter=formatter,
        )
        await runner.run()

        assert len(formatter.summaries) == 1
        total_cost_usd = formatter.summaries[0]["total_cost_usd"]
        assert isinstance(total_cost_usd, float)
        assert abs(total_cost_usd - 0.12) < 1e-9

    async def test_total_cost_remains_none_when_no_cost_emitted(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        formatter = StubOutputFormatter()
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=ResultWritingBackend(
                result_dir,
                events_per_iteration=[
                    [ResultEvent(success=True, duration_ms=1000, total_cost_usd=None)],
                    [TextEvent(text="no cost event")],
                ],
            ),
            beads_client=StubBeadsClient([1, 1, 0]),
            output_formatter=formatter,
        )
        await runner.run()

        assert len(formatter.summaries) == 1
        assert formatter.summaries[0]["total_cost_usd"] is None


# ---------------------------------------------------------------------------
# Tests: no ready work
# ---------------------------------------------------------------------------


class TestNoReadyWorkExitsImmediately:
    async def test_returns_zero_iterations(self) -> None:
        runner = Runner(
            config=StubConfig(max_iterations=10),
            backend=StubBackend([]),
            beads_client=StubBeadsClient([0]),
            output_formatter=StubOutputFormatter(),
        )
        result = await runner.run()
        assert result == 0

    async def test_backend_never_called(self) -> None:
        backend = StubBackend([])
        runner = Runner(
            config=StubConfig(max_iterations=10),
            backend=backend,
            beads_client=StubBeadsClient([0]),
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()
        assert backend.launch_count == 0

    async def test_no_iteration_callbacks(self) -> None:
        formatter = StubOutputFormatter()
        runner = Runner(
            config=StubConfig(max_iterations=10),
            backend=StubBackend([]),
            beads_client=StubBeadsClient([0]),
            output_formatter=formatter,
        )
        await runner.run()
        assert formatter.iteration_starts == []
        assert formatter.iteration_ends == []


# ---------------------------------------------------------------------------
# Tests: single iteration lifecycle
# ---------------------------------------------------------------------------


class TestSingleIterationCompletes:
    async def test_returns_one(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=ResultWritingBackend(result_dir),
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=StubOutputFormatter(),
        )
        result = await runner.run()
        assert result == 1

    async def test_iteration_callbacks_called(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        formatter = StubOutputFormatter()
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=ResultWritingBackend(result_dir),
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=formatter,
        )
        await runner.run()
        assert formatter.iteration_starts == [1]
        assert formatter.iteration_ends == [1]

    async def test_backend_called_once(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        backend = ResultWritingBackend(result_dir)
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=backend,
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()
        assert backend.launch_count == 1


# ---------------------------------------------------------------------------
# Tests: max iterations
# ---------------------------------------------------------------------------


class TestMaxIterationsStopsLoop:
    async def test_stops_at_max(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        runner = Runner(
            config=StubConfig(
                max_iterations=3,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=ResultWritingBackend(result_dir),
            beads_client=StubBeadsClient([1, 1, 1, 1]),
            output_formatter=StubOutputFormatter(),
        )
        result = await runner.run()
        assert result == 3

    async def test_iteration_callbacks_match_max(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        formatter = StubOutputFormatter()
        runner = Runner(
            config=StubConfig(
                max_iterations=3,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=ResultWritingBackend(result_dir),
            beads_client=StubBeadsClient([1, 1, 1, 1]),
            output_formatter=formatter,
        )
        await runner.run()
        assert formatter.iteration_starts == [1, 2, 3]
        assert formatter.iteration_ends == [1, 2, 3]


# ---------------------------------------------------------------------------
# Tests: signal handling
# ---------------------------------------------------------------------------


class TestSignalHandling:
    async def test_handle_signal_sets_shutdown(self) -> None:
        runner = Runner(
            config=StubConfig(),
            backend=StubBackend([]),
            beads_client=StubBeadsClient([0]),
            output_formatter=StubOutputFormatter(),
        )
        assert runner._shutdown is False
        runner._handle_signal(signal.SIGINT, None)
        assert runner._shutdown is True

    async def test_handle_signal_logs_message(self) -> None:
        runner = Runner(
            config=StubConfig(),
            backend=StubBackend([]),
            beads_client=StubBeadsClient([0]),
            output_formatter=StubOutputFormatter(),
        )
        logger_inst = logging.getLogger("choochoo.runner")
        with _capture_logs(logger_inst) as logs:
            runner._handle_signal(signal.SIGINT, None)
        assert any("SIGINT" in msg for msg in logs)

    async def test_shutdown_flag_stops_loop(self) -> None:
        runner = Runner(
            config=StubConfig(max_iterations=10),
            backend=StubBackend([]),
            beads_client=ShutdownBeadsClient(runner=None),
            output_formatter=StubOutputFormatter(),
        )
        runner.beads_client._runner = runner  # type: ignore[union-attr]
        result = await runner.run()
        assert result == 0

    async def test_signal_handlers_restored(self) -> None:
        original_sigint = signal.getsignal(signal.SIGINT)
        original_sigterm = signal.getsignal(signal.SIGTERM)
        runner = Runner(
            config=StubConfig(max_iterations=1),
            backend=StubBackend([]),
            beads_client=StubBeadsClient([0]),
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()
        assert signal.getsignal(signal.SIGINT) == original_sigint
        assert signal.getsignal(signal.SIGTERM) == original_sigterm


class TestImmediateInterruptBehavior:
    """SIGINT should abort the whole run without bead lifecycle writes."""

    async def test_interrupt_during_agent_does_not_block_or_close_bead(
        self, tmp_path: Path
    ) -> None:
        result_dir = tmp_path / ".choochoo"
        beads = StubBeadsClient([1, 0])
        formatter = StubOutputFormatter()
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(max_retries=2, enabled=False),
            ),
            backend=StubBackend([]),
            beads_client=beads,
            output_formatter=formatter,
        )

        class InterruptingBackend:
            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                runner._shutdown = True
                runner._immediate_shutdown = True
                return
                yield  # pragma: no cover

        runner.backend = InterruptingBackend()  # type: ignore[assignment]

        with pytest.raises(KeyboardInterrupt):
            await runner.run()

        assert ("epic-1", "blocked") not in beads.statuses
        assert "epic-1" not in beads.closed
        assert formatter.summaries == []


# ---------------------------------------------------------------------------
# Tests: orphan detection
# ---------------------------------------------------------------------------


class TestOrphanDetection:
    async def test_orphan_warning_logged(self) -> None:
        orphans = [
            BeadSummary(
                id="bead-001",
                title="Orphan task 1",
                status="in_progress",
                assignee="ralph",
                priority=1,
                parent_id=None,
                labels=[],
                issue_type="task",
            ),
        ]
        runner = Runner(
            config=StubConfig(),
            backend=StubBackend([]),
            beads_client=OrphanBeadsClient(orphans=orphans, ready_counts=[0]),
            output_formatter=StubOutputFormatter(),
        )
        logger_inst = logging.getLogger("choochoo.runner")
        with _capture_logs(logger_inst) as logs:
            await runner.run()
        orphan_msgs = [m for m in logs if "orphan" in m.lower()]
        assert len(orphan_msgs) >= 1

    async def test_orphan_count_in_warning(self) -> None:
        orphans = [
            BeadSummary(
                id=f"bead-{i:03d}",
                title=f"Orphan {i}",
                status="in_progress",
                assignee="ralph",
                priority=1,
                parent_id=None,
                labels=[],
                issue_type="task",
            )
            for i in range(3)
        ]
        runner = Runner(
            config=StubConfig(),
            backend=StubBackend([]),
            beads_client=OrphanBeadsClient(orphans=orphans, ready_counts=[0]),
            output_formatter=StubOutputFormatter(),
        )
        logger_inst = logging.getLogger("choochoo.runner")
        with _capture_logs(logger_inst) as logs:
            await runner.run()
        orphan_msgs = [m for m in logs if "orphan" in m.lower()]
        assert any("3" in msg for msg in orphan_msgs)

    async def test_no_warning_when_no_orphans(self) -> None:
        runner = Runner(
            config=StubConfig(),
            backend=StubBackend([]),
            beads_client=StubBeadsClient([0]),
            output_formatter=StubOutputFormatter(),
        )
        logger_inst = logging.getLogger("choochoo.runner")
        with _capture_logs(logger_inst) as logs:
            await runner.run()
        orphan_msgs = [m for m in logs if "orphan" in m.lower()]
        assert orphan_msgs == []

    async def test_orphans_not_reset_by_default(self) -> None:
        """Default startup policy should detect orphans but not reopen them."""
        orphans = [
            BeadSummary(
                id="bead-001",
                title="Orphan task 1",
                status="in_progress",
                assignee="ralph",
                priority=1,
                parent_id=None,
                labels=[],
                issue_type="task",
            ),
        ]
        beads = OrphanBeadsClient(orphans=orphans, ready_counts=[0])
        runner = Runner(
            config=StubConfig(),
            backend=StubBackend([]),
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()
        assert ("bead-001", "open") not in beads.statuses

    async def test_orphan_recovery_respects_configured_limit(self) -> None:
        """Configured startup recovery should reopen only up to the configured limit."""
        orphans = [
            BeadSummary(
                id="bead-001",
                title="Orphan task 1",
                status="in_progress",
                assignee="ralph",
                priority=1,
                parent_id=None,
                labels=[],
                issue_type="task",
            ),
            BeadSummary(
                id="bead-002",
                title="Orphan task 2",
                status="in_progress",
                assignee="ralph",
                priority=2,
                parent_id=None,
                labels=[],
                issue_type="task",
            ),
        ]
        beads = OrphanBeadsClient(orphans=orphans, ready_counts=[0])
        runner = Runner(
            config=StubConfig(max_startup_orphan_resets=1),
            backend=StubBackend([]),
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()
        assert beads.statuses.count(("bead-001", "open")) == 1
        assert ("bead-002", "open") not in beads.statuses


# ---------------------------------------------------------------------------
# Tests: epic claiming
# ---------------------------------------------------------------------------


class TestEpicClaiming:
    """Runner claims epics with claim-if-open semantics."""

    async def test_epic_claimed_on_iteration(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        beads = StubBeadsClient([1, 0])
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
        await runner.run()
        assert ("epic-1", "in_progress") in beads.statuses

    async def test_lost_claim_race_skips_epic(self) -> None:
        """If claim_epic_if_open returns False, runner skips the candidate cleanly."""
        beads = StubBeadsClient([1, 0], claim_results=[False])
        formatter = StubOutputFormatter()
        runner = Runner(
            config=StubConfig(max_iterations=2),
            backend=StubBackend([]),
            beads_client=beads,
            output_formatter=formatter,
        )
        iterations = await runner.run()
        assert iterations == 1
        assert beads.claim_attempts == ["epic-1"]
        assert ("epic-1", "in_progress") not in beads.statuses


# ---------------------------------------------------------------------------
# Tests: beads closing on success
# ---------------------------------------------------------------------------


class TestBeadsClosing:
    """Runner closes step beads and epic on successful iteration."""

    async def test_epic_closed_on_done(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        beads = StubBeadsClient([1, 0])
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
        await runner.run()
        assert "epic-1" in beads.closed

    async def test_child_steps_closed_on_done(self, tmp_path: Path) -> None:
        """All child step beads are closed unconditionally alongside the epic."""
        result_dir = tmp_path / ".choochoo"
        children = [
            BeadDetail(
                id="bearings-abc",
                title="Get bearings for Test epic",
                description="Read context.",
                acceptance_criteria="",
                status="open",
                assignee="ralph",
                priority=1,
                parent_id="epic-1",
                labels=["ralph-step", "bearings"],
                issue_type="task",
            ),
            BeadDetail(
                id="implement-def",
                title="Implement Test epic",
                description="Make changes.",
                acceptance_criteria="",
                status="open",
                assignee="ralph",
                priority=1,
                parent_id="epic-1",
                labels=["ralph-step", "implement"],
                issue_type="task",
            ),
            BeadDetail(
                id="verify-ghi",
                title="Verify Test epic",
                description="Run tests.",
                acceptance_criteria="",
                status="open",
                assignee="ralph",
                priority=1,
                parent_id="epic-1",
                labels=["ralph-step", "verify"],
                issue_type="task",
            ),
        ]
        epic_with_children = EpicWithChildren(epic=_DUMMY_EPIC, children=children)
        beads = StubBeadsClient([1, 0], epics=[epic_with_children])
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
        await runner.run()
        assert "bearings-abc" in beads.closed
        assert "implement-def" in beads.closed
        assert "verify-ghi" in beads.closed
        assert "epic-1" in beads.closed

    async def test_child_steps_closed_before_epic(self, tmp_path: Path) -> None:
        """Child beads are closed before the epic."""
        result_dir = tmp_path / ".choochoo"
        children = [
            BeadDetail(
                id="step-1",
                title="Step 1",
                description="A step.",
                acceptance_criteria="",
                status="open",
                assignee="ralph",
                priority=1,
                parent_id="epic-1",
                labels=[],
                issue_type="task",
            ),
        ]
        epic_with_children = EpicWithChildren(epic=_DUMMY_EPIC, children=children)
        beads = StubBeadsClient([1, 0], epics=[epic_with_children])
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
        await runner.run()
        # Children should appear before epic in the closed list
        step_idx = beads.closed.index("step-1")
        epic_idx = beads.closed.index("epic-1")
        assert (
            step_idx < epic_idx
        ), f"Child step should be closed before epic, got order: {beads.closed}"

    async def test_child_close_failure_does_not_block_epic(self, tmp_path: Path) -> None:
        """If closing a child step fails, the epic is still closed."""
        result_dir = tmp_path / ".choochoo"
        children = [
            BeadDetail(
                id="bad-step",
                title="Failing step",
                description="Will fail to close.",
                acceptance_criteria="",
                status="open",
                assignee="ralph",
                priority=1,
                parent_id="epic-1",
                labels=[],
                issue_type="task",
            ),
        ]
        epic_with_children = EpicWithChildren(epic=_DUMMY_EPIC, children=children)

        class FailChildCloseBeadsClient(StubBeadsClient):
            async def close(self, bead_id: str) -> None:
                if bead_id == "bad-step":
                    raise OSError("Database locked")
                await super().close(bead_id)

        beads = FailChildCloseBeadsClient([1, 0], epics=[epic_with_children])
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
        await runner.run()
        # Epic should still be closed despite child failure
        assert "epic-1" in beads.closed

    async def test_no_epic_in_next_ready_returns_no_work(self) -> None:
        """When next_ready_epic returns None, runner exits with no_work."""
        beads = StubBeadsClient([1], epics=[None])
        formatter = StubOutputFormatter()
        runner = Runner(
            config=StubConfig(max_iterations=5),
            backend=StubBackend([]),
            beads_client=beads,
            output_formatter=formatter,
        )
        result = await runner.run()
        assert result == 0
        assert formatter.summaries[0]["exit_reason"] == "no_work"


# ---------------------------------------------------------------------------
# Tests: blocked outcome
# ---------------------------------------------------------------------------


class TestBlockedOutcome:
    """When agent reports blocked, runner marks epic as blocked."""

    async def test_blocked_marks_epic(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        beads = StubBeadsClient([1, 0])
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=ResultWritingBackend(result_dir, outcome="blocked"),
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()
        assert ("epic-1", "blocked") in beads.statuses


# ---------------------------------------------------------------------------
# Tests: result file cleanup
# ---------------------------------------------------------------------------


class TestResultFileCleanup:
    """Result file is cleaned up after processing."""

    async def test_result_file_removed(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        runner = Runner(
            config=StubConfig(
                max_iterations=1,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=ResultWritingBackend(result_dir),
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()
        result_path = result_dir / "iteration-result-epic-1.json"
        assert not result_path.exists()

    async def test_result_file_deleted_before_commit_no_verification(self, tmp_path: Path) -> None:
        """DONE without verification: result file must be gone when _do_git_commit runs."""
        result_dir = tmp_path / ".choochoo"
        file_existed_during_commit: list[bool] = []

        class CommitSpyBackend:
            launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                _write_result(result_dir, files_changed=["app.py"])
                return
                yield

        beads = StubBeadsClient([1, 0])
        runner = Runner(
            config=StubConfig(
                max_iterations=1,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=CommitSpyBackend(),
            beads_client=beads,
            output_formatter=StubOutputFormatter(),
        )

        original_commit = runner._do_git_commit

        async def spy_commit(result: IterationResult) -> str | None:
            result_path = result_dir / f"iteration-result-{result.bead_id}.json"
            file_existed_during_commit.append(result_path.exists())
            return "fakehash"

        runner._do_git_commit = spy_commit  # type: ignore[assignment]
        await runner.run()

        assert len(file_existed_during_commit) == 1
        assert (
            file_existed_during_commit[0] is False
        ), "Result file should be deleted before _do_git_commit is called"

    async def test_result_file_deleted_before_commit_verification_passed(
        self, tmp_path: Path
    ) -> None:
        """DONE with verification passed: result file must be gone when _do_git_commit runs."""
        result_dir = tmp_path / ".choochoo"
        file_existed_during_commit: list[bool] = []

        class CommitSpyBackend:
            launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                _write_result(result_dir, files_changed=["app.py"])
                return
                yield

        async def pass_verification(
            config_checks: list[str], epic_data: EpicWithChildren
        ) -> tuple[bool, str]:
            return True, ""

        runner = Runner(
            config=StubConfig(
                max_iterations=1,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(checks=["bash: true"], enabled=True),
            ),
            backend=CommitSpyBackend(),
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=StubOutputFormatter(),
        )
        runner._run_verification = pass_verification  # type: ignore[assignment]

        async def spy_commit(result: IterationResult) -> str | None:
            result_path = result_dir / f"iteration-result-{result.bead_id}.json"
            file_existed_during_commit.append(result_path.exists())
            return "fakehash"

        runner._do_git_commit = spy_commit  # type: ignore[assignment]
        await runner.run()

        assert len(file_existed_during_commit) == 1
        assert (
            file_existed_during_commit[0] is False
        ), "Result file should be deleted before _do_git_commit is called (verification path)"

    async def test_result_file_deleted_before_commit_not_done(self, tmp_path: Path) -> None:
        """NOT_DONE with partial progress: result file must be gone when _do_git_commit runs."""
        result_dir = tmp_path / ".choochoo"
        file_existed_during_commit: list[bool] = []

        class NotDoneBackend:
            launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                _write_result(
                    result_dir,
                    outcome="not_done",
                    files_changed=["partial.py"],
                    commit_message="wip: partial progress",
                )
                return
                yield

        runner = Runner(
            config=StubConfig(
                max_iterations=1,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=NotDoneBackend(),
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=StubOutputFormatter(),
        )

        async def spy_commit(result: IterationResult) -> str | None:
            result_path = result_dir / f"iteration-result-{result.bead_id}.json"
            file_existed_during_commit.append(result_path.exists())
            return "fakehash"

        runner._do_git_commit = spy_commit  # type: ignore[assignment]
        await runner.run()

        assert len(file_existed_during_commit) == 1
        assert (
            file_existed_during_commit[0] is False
        ), "Result file should be deleted before _do_git_commit is called (NOT_DONE path)"

    async def test_result_file_deleted_on_blocked_outcome(self, tmp_path: Path) -> None:
        """BLOCKED outcome: result file should be cleaned up."""
        result_dir = tmp_path / ".choochoo"
        runner = Runner(
            config=StubConfig(
                max_iterations=1,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=ResultWritingBackend(result_dir, outcome="blocked"),
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()
        result_path = result_dir / "iteration-result-epic-1.json"
        assert not result_path.exists(), "Result file should be cleaned up on BLOCKED outcome"


class TestStaleResultFileCleanup:
    """Stale result files from previous runs are cleaned up before agent launch."""

    async def test_stale_files_removed_before_agent_launch(self, tmp_path: Path) -> None:
        """Leftover iteration-result-*.json files from other beads/runs are removed."""
        result_dir = tmp_path / ".choochoo"
        result_dir.mkdir(parents=True, exist_ok=True)

        # Plant stale result files from a different bead/run
        stale1 = result_dir / "iteration-result-old-bead-abc.json"
        stale2 = result_dir / "iteration-result-other-run-xyz.json"
        stale1.write_text('{"stale": true}')
        stale2.write_text('{"stale": true}')

        stale_existed_during_launch: list[bool] = []

        class SpyBackend:
            launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                # Check if stale files still exist when agent launches
                stale_existed_during_launch.append(stale1.exists() or stale2.exists())
                _write_result(result_dir)
                return
                yield

        runner = Runner(
            config=StubConfig(
                max_iterations=1,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=SpyBackend(),
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()

        assert len(stale_existed_during_launch) == 1
        assert (
            stale_existed_during_launch[0] is False
        ), "Stale result files should be removed before the agent launches"

    async def test_stale_files_removed_on_retry(self, tmp_path: Path) -> None:
        """Stale files are also cleaned before retry attempts."""
        result_dir = tmp_path / ".choochoo"
        result_dir.mkdir(parents=True, exist_ok=True)

        stale_existed_per_launch: list[bool] = []

        class PlantStaleOnRetryBackend:
            launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                stale = result_dir / "iteration-result-leaked-bead.json"
                stale_existed_per_launch.append(stale.exists())
                if self.launch_count == 1:
                    # First attempt: don't write result (triggers retry)
                    # But plant a stale file that simulates a leaked file
                    stale.write_text('{"leaked": true}')
                else:
                    # Second attempt: write valid result
                    _write_result(result_dir)
                return
                yield

        runner = Runner(
            config=StubConfig(
                max_iterations=1,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(max_retries=1, enabled=False),
            ),
            backend=PlantStaleOnRetryBackend(),
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()

        assert len(stale_existed_per_launch) == 2
        # The stale file planted by the first launch should be cleaned before the retry
        assert (
            stale_existed_per_launch[1] is False
        ), "Stale result files should be cleaned up before each retry attempt"

    async def test_non_result_files_preserved(self, tmp_path: Path) -> None:
        """Only iteration-result-*.json files are removed, not other files."""
        result_dir = tmp_path / ".choochoo"
        result_dir.mkdir(parents=True, exist_ok=True)

        # Plant a non-result file
        state_file = result_dir / "state.md"
        state_file.write_text("# State\n")
        other_file = result_dir / "config.toml"
        other_file.write_text("[runner]\n")

        runner = Runner(
            config=StubConfig(
                max_iterations=1,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=ResultWritingBackend(result_dir),
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=StubOutputFormatter(),
        )
        await runner.run()

        assert state_file.exists(), "state.md should not be removed by cleanup"
        assert other_file.exists(), "Non-result files should not be removed by cleanup"


# ---------------------------------------------------------------------------
# Tests: event forwarding
# ---------------------------------------------------------------------------


class TestEventConsumption:
    async def test_events_forwarded_to_formatter(self, tmp_path: Path) -> None:
        result_dir = tmp_path / ".choochoo"
        events = [TextEvent(text="hello")]

        class EventBackend:
            launch_count = 0

            async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
                self.launch_count += 1
                _write_result(result_dir)
                for e in events:
                    yield e

        formatter = StubOutputFormatter()
        runner = Runner(
            config=StubConfig(
                max_iterations=5,
                result_file_dir=str(result_dir),
                verification=VerificationConfig(enabled=False),
            ),
            backend=EventBackend(),  # type: ignore[arg-type]
            beads_client=StubBeadsClient([1, 0]),
            output_formatter=formatter,
        )
        await runner.run()
        assert len(formatter.events) == 1
        assert formatter.events[0] == TextEvent(text="hello")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

import contextlib
from typing import Generator


@contextlib.contextmanager
def _capture_logs(logger: logging.Logger) -> Generator[list[str], None, None]:
    """Capture log messages from a specific logger."""
    messages: list[str] = []
    handler = logging.Handler()
    handler.emit = lambda record: messages.append(handler.format(record))  # type: ignore[assignment]
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    original_level = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        yield messages
    finally:
        logger.removeHandler(handler)
        logger.setLevel(original_level)
