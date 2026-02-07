"""Core runner loop for Choo Choo Ralph.

V2: Runner-driven orchestration.  The runner handles task discovery,
prompt construction, verification, git commit, and beads lifecycle.
The agent's scope is: read context → implement → self-verify → write
result.json + state.md → exit.
"""

from __future__ import annotations

import logging
import signal
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from types import FrameType
from typing import Protocol, Union

from choochoo.backend import Backend
from choochoo.beads_client import BeadDetail, BeadSummary, EpicWithChildren
from choochoo.events import Event, ResultEvent, UsageEvent
from choochoo.iteration_result import IterationResult, Outcome
from choochoo.prompt import (
    ImplementationPrompt,
    IterationContext,
    Prompt,
    RetryPrompt,
    StepContext,
    TaskContext,
)
from choochoo.state_file import StateFile
from choochoo.subprocess_utils import run_command
from choochoo.verification import VerificationCheck, VerificationResult, parse_acceptance_criteria

# Type alias matching signal.getsignal() return type.
_SignalHandler = Union[Callable[[int, FrameType | None], None], int, None]

logger = logging.getLogger(__name__)

_RUNNER_INTERNAL_STATE_FILE = ".choochoo/state.md"
_RUNNER_INTERNAL_RESULT_PREFIX = ".choochoo/iteration-result-"


class Config(Protocol):
    """Configuration required by the runner."""

    @property
    def backend(self) -> str: ...

    @property
    def max_iterations(self) -> int: ...

    @property
    def verbose(self) -> bool: ...

    @property
    def quiet(self) -> bool: ...

    @property
    def assignee(self) -> str: ...

    @property
    def state_file(self) -> str: ...

    @property
    def result_file_dir(self) -> str: ...

    @property
    def max_startup_orphan_resets(self) -> int: ...

    @property
    def health_check(self) -> object: ...

    @property
    def verification(self) -> object: ...


class BeadsClientProtocol(Protocol):
    """Client for querying and writing bead (task) state."""

    def ready_count(self, assignee: str) -> int: ...

    async def ready_tasks(self, assignee: str, limit: int = 100) -> list[BeadSummary]: ...

    async def in_progress_tasks(self, assignee: str) -> list[BeadSummary]: ...

    async def blocked_tasks(self, assignee: str) -> list[BeadSummary]: ...

    async def next_ready_epic(self, assignee: str) -> EpicWithChildren | None: ...

    async def update_status(self, bead_id: str, status: str) -> None: ...

    async def claim_epic_if_open(self, epic_id: str) -> bool: ...

    async def close(self, bead_id: str) -> None: ...

    async def add_comment(self, bead_id: str, author: str, text: str) -> None: ...


class OutputFormatter(Protocol):
    """Consumes events for display."""

    def handle(self, event: Event) -> None: ...

    def warn(self, message: str) -> None: ...

    def preflight_status(self, passed: bool, reason: str = "") -> None: ...

    def task_info(self, epic_id: str, title: str, n_steps: int) -> None: ...

    def agent_start(self, attempt: int, max_attempts: int) -> None: ...

    def verification_start(self, n_checks: int) -> None: ...

    def verification_status(
        self, passed: bool, n_passed: int, n_total: int, errors: list[str] | None = None
    ) -> None: ...

    def commit_info(self, short_hash: str, message: str) -> None: ...

    def iteration_start(self, iteration: int) -> None: ...

    def iteration_end(
        self,
        iteration: int,
        outcome: str = "",
        epic_id: str = "",
        duration_ms: int = 0,
        cost_usd: float | None = None,
    ) -> None: ...

    def startup_message(self) -> None: ...

    def work_summary(self, tasks: list[BeadSummary]) -> None: ...

    def print_summary(self, summary: dict[str, object]) -> None: ...


class Runner:
    """Orchestrates the autonomous iteration loop.

    V2 flow per iteration:
    1. Pre-flight health check
    2. Query beads for next ready epic
    3. Claim epic → in_progress
    4. Build IterationContext (state.md, git HEAD, prompt)
    5. Launch agent with enriched prompt
    6. Read result.json
    7. Hard verification (with retry)
    8. Git commit
    9. Close beads
    10. Next iteration
    """

    def __init__(
        self,
        config: Config,
        backend: Backend,
        beads_client: BeadsClientProtocol,
        output_formatter: OutputFormatter,
        backend_args: list[str] | None = None,
        prompt: Prompt | None = None,
    ) -> None:
        self.config = config
        self.backend = backend
        self.beads_client = beads_client
        self.output_formatter = output_formatter
        self._backend_args = backend_args or []
        self._prompt = prompt or ImplementationPrompt()
        self._shutdown = False
        self._immediate_shutdown = False
        self._original_sigint: _SignalHandler = None
        self._original_sigterm: _SignalHandler = None

    def _handle_signal(self, signum: int, frame: FrameType | None) -> None:
        """Handle SIGINT/SIGTERM shutdown signals."""
        sig_name = signal.Signals(signum).name
        self._shutdown = True
        if signum == signal.SIGINT:
            # Ctrl+C should abort the whole run immediately, not just the agent subprocess.
            self._immediate_shutdown = True
            logger.info("Received %s, aborting run immediately", sig_name)
            return
        logger.info("Received %s, finishing current iteration before shutdown", sig_name)

    def _raise_if_immediate_shutdown(self) -> None:
        """Raise KeyboardInterrupt when an immediate shutdown was requested."""
        if self._immediate_shutdown:
            raise KeyboardInterrupt

    def _install_signal_handlers(self) -> None:
        self._original_sigint = signal.getsignal(signal.SIGINT)
        self._original_sigterm = signal.getsignal(signal.SIGTERM)
        signal.signal(signal.SIGINT, self._handle_signal)
        signal.signal(signal.SIGTERM, self._handle_signal)

    def _restore_signal_handlers(self) -> None:
        if self._original_sigint is not None:
            signal.signal(signal.SIGINT, self._original_sigint)
        if self._original_sigterm is not None:
            signal.signal(signal.SIGTERM, self._original_sigterm)

    def _startup_orphan_reset_limit(self) -> int:
        """Return the configured startup orphan reset limit (safe default: 0)."""
        raw_limit = getattr(self.config, "max_startup_orphan_resets", 0)
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            logger.warning(
                "Invalid max_startup_orphan_resets=%r; defaulting to 0 (disabled)",
                raw_limit,
            )
            return 0
        return max(limit, 0)

    async def run(self) -> int:
        """Execute the iteration loop.  Returns the number of iterations completed."""
        self._shutdown = False
        self._immediate_shutdown = False
        logger.debug(
            "Runner starting: max_iterations=%d, backend=%s, assignee=%s",
            self.config.max_iterations,
            self.config.backend,
            self.config.assignee,
        )
        self._install_signal_handlers()
        try:
            return await self._run_loop()
        finally:
            self._restore_signal_handlers()

    async def _run_loop(self) -> int:
        """Inner loop extracted for signal handler cleanup."""
        run_start = time.monotonic()
        return await self._run_loop_inner(run_start)

    async def _run_loop_inner(self, run_start: float) -> int:
        """Core loop logic with runner-driven orchestration."""
        # Detect orphaned in-progress work at startup.
        orphans = await self.beads_client.in_progress_tasks(self.config.assignee)
        if orphans:
            logger.warning(
                "Found %d orphaned in-progress task(s) from a previous run:",
                len(orphans),
            )
            ids = []
            for task in orphans:
                logger.warning("  - %s: %s", task.id, task.title)
                ids.append(task.id)
            self.output_formatter.warn(
                f"Found {len(orphans)} orphaned in-progress task(s): {', '.join(ids)}"
            )

            reset_limit = self._startup_orphan_reset_limit()
            if reset_limit <= 0:
                logger.info(
                    "Startup orphan recovery disabled; leaving %d task(s) in progress",
                    len(orphans),
                )
            else:
                to_reset = orphans[:reset_limit]
                reset_ids: list[str] = []
                for task in to_reset:
                    try:
                        await self.beads_client.update_status(task.id, "open")
                        reset_ids.append(task.id)
                        logger.info("Reset %s to open", task.id)
                    except Exception:
                        logger.warning("Failed to reset %s to open", task.id, exc_info=True)

                if reset_ids:
                    self.output_formatter.warn(
                        f"Reset {len(reset_ids)} orphaned in-progress task(s) to open: "
                        f"{', '.join(reset_ids)}"
                    )

                if len(orphans) > len(to_reset):
                    remaining_ids = [task.id for task in orphans[len(to_reset) :]]
                    self.output_formatter.warn(
                        f"Left {len(remaining_ids)} orphaned in-progress task(s) unchanged "
                        f"(startup recovery limit={reset_limit}): {', '.join(remaining_ids)}"
                    )

        # Warn about blocked tasks that may need attention.
        blocked = await self.beads_client.blocked_tasks(self.config.assignee)
        if blocked:
            logger.warning("Found %d blocked task(s):", len(blocked))
            ids = []
            for task in blocked:
                logger.warning("  - %s: %s", task.id, task.title)
                ids.append(task.id)
            self.output_formatter.warn(f"{len(blocked)} blocked task(s): {', '.join(ids)}")

        self.output_formatter.startup_message()

        # PRD: "State file missing at session start → Create empty state
        # file with current HEAD hash. Continue."
        state_path = Path(self.config.state_file)
        if not state_path.is_file():
            current_hash = self._get_current_commit_hash()
            if current_hash != "unknown":
                new_state = StateFile.create_empty(current_hash)
                new_state.write(state_path)
                logger.info("Created new state file at %s (commit %s)", state_path, current_hash)
                self.output_formatter.warn(
                    f"Created new state file at {state_path} (commit {current_hash[:8]})"
                )
            else:
                logger.warning("Cannot create state file: unable to determine current commit hash")

        # Show what work is available
        ready_tasks = await self.beads_client.ready_tasks(self.config.assignee)
        self.output_formatter.work_summary(ready_tasks)

        iteration = 0
        total_input_tokens = 0
        total_output_tokens = 0
        total_cost_usd: float | None = None
        exit_reason = "max_iterations"
        completed_tasks: list[str] = []
        failed_tasks: list[str] = []

        while iteration < self.config.max_iterations:
            self._raise_if_immediate_shutdown()
            if self._shutdown:
                logger.info("Graceful shutdown requested. Exiting.")
                exit_reason = "shutdown_signal"
                break

            # Step 1: Pre-flight health check (+ state staleness)
            preflight_fail = await self._run_preflight()
            if preflight_fail is not None:
                exit_reason, description = preflight_fail
                logger.error("Pre-flight failed: %s — %s", exit_reason, description)
                self.output_formatter.preflight_status(False, description)
                break

            # Step 2: Check for ready work
            ready = self.beads_client.ready_count(self.config.assignee)
            if ready == 0:
                logger.info("No ready work available. Done.")
                exit_reason = "no_work"
                break

            # Step 3: Query beads for next ready epic
            epic_data = await self.beads_client.next_ready_epic(self.config.assignee)
            if epic_data is None:
                logger.info("No ready epics found. Done.")
                exit_reason = "no_work"
                break

            logger.info(
                "Iteration %d: working on %s (%s)",
                iteration + 1,
                epic_data.epic.id,
                epic_data.epic.title,
            )
            self.output_formatter.iteration_start(iteration + 1)
            self.output_formatter.preflight_status(True)

            # Step 4: Claim epic
            try:
                claimed = await self.beads_client.claim_epic_if_open(epic_data.epic.id)
            except Exception:
                logger.warning(
                    "Failed to claim %s (claim_epic_if_open failed) — skipping",
                    epic_data.epic.id,
                    exc_info=True,
                )
                self.output_formatter.iteration_end(iteration + 1)
                iteration += 1
                continue
            if not claimed:
                logger.info(
                    "Lost claim race for %s; another runner already claimed it",
                    epic_data.epic.id,
                )
                self.output_formatter.warn(
                    f"Lost claim race for {epic_data.epic.id}; skipping this candidate"
                )
                self.output_formatter.iteration_end(iteration + 1)
                iteration += 1
                continue

            self.output_formatter.task_info(
                epic_data.epic.id, epic_data.epic.title, len(epic_data.children)
            )

            # Step 5: Build context and launch agent (with retry loop)
            iter_start = time.monotonic()
            iter_outcome = "success"

            accum = _TokenAccum(0, 0, 0)
            result = await self._run_iteration_with_retries(
                epic_data,
                iter_start,
                accum,
            )

            iter_duration_ms = int((time.monotonic() - iter_start) * 1000)

            if result is None or result.outcome != Outcome.DONE:
                iter_outcome = "failure"
                failed_tasks.append(epic_data.epic.id)
            else:
                completed_tasks.append(epic_data.epic.id)

            total_input_tokens += accum.input_tokens
            total_output_tokens += accum.output_tokens
            if accum.cost_usd is not None:
                total_cost_usd = (total_cost_usd or 0.0) + accum.cost_usd

            outcome_label = result.outcome.value if result else "failed"
            self.output_formatter.iteration_end(
                iteration + 1,
                outcome=outcome_label,
                epic_id=epic_data.epic.id,
                duration_ms=iter_duration_ms,
                cost_usd=accum.cost_usd,
            )
            iteration += 1

        if iteration >= self.config.max_iterations:
            logger.info("Reached max iterations (%d)", self.config.max_iterations)

        total_duration_ms = int((time.monotonic() - run_start) * 1000)

        # Query remaining work for the summary
        remaining = self.beads_client.ready_count(self.config.assignee)

        summary: dict[str, object] = {
            "total_iterations": iteration,
            "total_input_tokens": total_input_tokens,
            "total_output_tokens": total_output_tokens,
            "total_cost_usd": total_cost_usd,
            "total_duration_ms": total_duration_ms,
            "exit_reason": exit_reason,
            "completed_tasks": completed_tasks,
            "failed_tasks": failed_tasks,
            "remaining_tasks": remaining,
        }

        logger.debug("Run complete: %d iterations, exit_reason=%s", iteration, exit_reason)
        self.output_formatter.print_summary(summary)

        return iteration

    # -- Pre-flight -----------------------------------------------------------

    async def _run_preflight(self) -> tuple[str, str] | None:
        """Run health checks and state staleness check.

        Returns ``None`` if everything is healthy, or a ``(exit_reason,
        description)`` tuple on failure.
        """
        # State staleness check
        state = self._read_state_file()
        if state is not None:
            current_hash = self._get_current_commit_hash()
            if current_hash != "unknown" and state.commit_hash != current_hash:
                logger.error(
                    "State file is stale: state commit %s != HEAD %s",
                    state.commit_hash,
                    current_hash,
                )
                return (
                    "stale_state",
                    f"state.md records commit {state.commit_hash[:8]} "
                    f"but HEAD is {current_hash[:8]}",
                )
            else:
                logger.debug(
                    "State file OK: commit %s matches HEAD",
                    state.commit_hash[:8] if state.commit_hash != "unknown" else state.commit_hash,
                )

        # Clean worktree boundary for tracked files only
        # (ignore runner-internal transient files and untracked files).
        hc = self.config.health_check
        allow_dirty_worktree = bool(getattr(hc, "allow_dirty_worktree", False))
        if not allow_dirty_worktree:
            dirty_files = await self._get_non_transient_dirty_files()
            if dirty_files:
                logger.error("Pre-flight failed: modified tracked files: %s", dirty_files)
                shown = ", ".join(dirty_files[:3])
                if len(dirty_files) > 3:
                    shown += f", +{len(dirty_files) - 3} more"
                return (
                    "preflight_failed",
                    "modified tracked files detected (excluding .choochoo/state.md and "
                    f".choochoo/iteration-result-*): {shown}. "
                    "Commit, stash, or discard unrelated changes before running, "
                    "or set [health_check].allow_dirty_worktree = true to override.",
                )

        # Health check commands
        if not getattr(hc, "enabled", True):
            logger.debug("Preflight health checks disabled in config")
            return None

        checks: list[str] = getattr(hc, "checks", [])
        if not checks:
            logger.debug("No preflight health checks configured (empty [health_check].checks)")
            return None

        timeout: float = getattr(hc, "timeout", 120.0)
        logger.info("Running %d preflight health check(s)", len(checks))
        for check_str in checks:
            try:
                parsed = parse_acceptance_criteria(check_str, timeout=timeout)
            except ValueError as exc:
                logger.error("Invalid preflight check DSL: %s", check_str)
                return ("preflight_failed", f"Invalid health check DSL: {exc}")
            if not parsed:
                # Treat bare strings as Bash commands
                returncode, _, stderr = await run_command(
                    ["sh", "-c", check_str], cwd=".", timeout=timeout
                )
                if returncode != 0:
                    logger.error("Preflight check failed: %s\n%s", check_str, stderr)
                    return (
                        "preflight_failed",
                        f"{check_str}: {stderr.strip()}" if stderr else check_str,
                    )
            else:
                for check in parsed:
                    vr = await check.run(".")
                    if not vr.passed:
                        logger.error(
                            "Preflight check failed: %s — %s", check.describe(), vr.message
                        )
                        return ("preflight_failed", f"{check.describe()}: {vr.message}")
        return None

    # -- Iteration with retries -----------------------------------------------

    async def _run_iteration_with_retries(
        self,
        epic_data: EpicWithChildren,
        iter_start: float,
        _accum: _TokenAccum,
    ) -> IterationResult | None:
        """Run a single iteration, retrying on verification failure."""
        vc = self.config.verification
        max_retries = getattr(vc, "max_retries", 3)
        verification_enabled = getattr(vc, "enabled", True)
        verification_checks: list[str] = getattr(vc, "checks", [])

        logger.debug(
            "Verification config: enabled=%s, max_retries=%d, global_checks=%d (%s)",
            verification_enabled,
            max_retries,
            len(verification_checks),
            verification_checks or "none",
        )

        retry_attempt = 0
        retry_error_context: str | None = None
        files_from_previous: list[str] = []

        while retry_attempt <= max_retries:
            self._raise_if_immediate_shutdown()
            # Remove any stale result files before launching the agent
            self._cleanup_all_result_files()

            # Build the context
            ctx = self._build_iteration_context(
                epic_data,
                retry_attempt=retry_attempt,
                retry_error_context=retry_error_context,
                files_from_previous=files_from_previous,
            )

            # Choose prompt
            if retry_attempt > 0:
                prompt_text = RetryPrompt().build(ctx)
            else:
                prompt_text = self._prompt.build(ctx)

            # Launch agent
            self.output_formatter.agent_start(retry_attempt, max_retries + 1)
            try:
                async for event in self.backend.launch(prompt_text, ".", self._backend_args):
                    self._raise_if_immediate_shutdown()
                    self.output_formatter.handle(event)
                    if isinstance(event, UsageEvent):
                        _accum.input_tokens += event.input_tokens
                        _accum.output_tokens += event.output_tokens
                        _accum.cache_tokens += event.cache_read_tokens
                    elif isinstance(event, ResultEvent):
                        if event.total_cost_usd is not None:
                            _accum.cost_usd = (_accum.cost_usd or 0.0) + event.total_cost_usd
            except Exception as exc:
                launch_error = f"Backend launch failed: {exc}"
                logger.warning(
                    "%s (attempt %d/%d)",
                    launch_error,
                    retry_attempt + 1,
                    max_retries + 1,
                    exc_info=True,
                )
                self.output_formatter.warn(launch_error)
                if retry_attempt < max_retries:
                    retry_attempt += 1
                    retry_error_context = launch_error
                    continue
                self._raise_if_immediate_shutdown()
                await self._mark_blocked(epic_data, f"[CRITICAL] {launch_error}")
                return None
            self._raise_if_immediate_shutdown()

            # Read result.json
            result_path = IterationResult.result_path(
                self.config.result_file_dir, epic_data.epic.id
            )
            result = self._read_result_file(result_path)
            self._raise_if_immediate_shutdown()

            if result is None:
                logger.warning("Agent did not write result.json — treating as failure")
                self.output_formatter.warn("Agent did not write result.json")
                if retry_attempt < max_retries:
                    retry_attempt += 1
                    retry_error_context = "Agent did not write result.json"
                    continue
                self._raise_if_immediate_shutdown()
                await self._mark_blocked(epic_data)
                return None

            if result.bead_id != epic_data.epic.id:
                mismatch_msg = (
                    f"Result bead_id mismatch: expected {epic_data.epic.id!r}, "
                    f"got {result.bead_id!r}"
                )
                logger.warning("%s — treating as failure", mismatch_msg)
                self.output_formatter.warn(mismatch_msg)
                self._cleanup_result_file(result_path)
                if retry_attempt < max_retries:
                    retry_attempt += 1
                    retry_error_context = mismatch_msg
                    continue
                self._raise_if_immediate_shutdown()
                await self._mark_blocked(epic_data)
                return None

            # Handle blocked outcome — no retry
            if result.outcome == Outcome.BLOCKED:
                logger.info("Agent reported blocked for %s", epic_data.epic.id)
                self.output_formatter.warn(
                    f"Agent reported blocked for {epic_data.epic.id}: "
                    f"{result.notes or 'no reason given'}"
                )
                self._cleanup_result_file(result_path)
                self._raise_if_immediate_shutdown()
                await self._mark_blocked(epic_data, result.notes)
                return result

            # Handle done with no verification needed
            if result.outcome == Outcome.DONE and not verification_enabled:
                logger.info("Verification disabled — skipping for %s", epic_data.epic.id)
                # Clean up result file before commit so it doesn't get staged
                self._cleanup_result_file(result_path)
                if result.files_changed:
                    self._raise_if_immediate_shutdown()
                    commit_hash = await self._do_git_commit(result)
                    if commit_hash is None:
                        logger.error("Git commit failed — marking %s as blocked", epic_data.epic.id)
                        self.output_formatter.warn(f"Git commit failed for {epic_data.epic.id}")
                        self._raise_if_immediate_shutdown()
                        await self._mark_blocked(epic_data, "[CRITICAL] Git commit failed")
                        return result
                    self.output_formatter.commit_info(commit_hash[:8], result.commit_message or "")
                self._raise_if_immediate_shutdown()
                await self._close_beads(epic_data, result)
                return result

            # Run verification
            if result.outcome == Outcome.DONE and verification_enabled:
                logger.info(
                    "Running verification for %s (%d global check(s), acceptance_criteria=%s)",
                    epic_data.epic.id,
                    len(verification_checks),
                    (
                        repr(epic_data.epic.acceptance_criteria[:120])
                        if epic_data.epic.acceptance_criteria
                        else "empty"
                    ),
                )
                # Count checks for program output
                n_checks = len(verification_checks)
                ac = epic_data.epic.acceptance_criteria
                if ac:
                    try:
                        n_checks += len(
                            parse_acceptance_criteria(
                                ac,
                                timeout=getattr(self.config.verification, "timeout", 120.0),
                            )
                        )
                    except ValueError:
                        # Invalid DSL still counts as a failing verification check.
                        n_checks += 1
                self.output_formatter.verification_start(n_checks)

                passed, error_output = await self._run_verification(verification_checks, epic_data)
                self._raise_if_immediate_shutdown()
                if passed:
                    # Clean up result file before commit so it doesn't get staged
                    self._cleanup_result_file(result_path)
                    if result.files_changed:
                        self._raise_if_immediate_shutdown()
                        commit_hash = await self._do_git_commit(result)
                        if commit_hash is None:
                            logger.error(
                                "Git commit failed — marking %s as blocked", epic_data.epic.id
                            )
                            self.output_formatter.warn(f"Git commit failed for {epic_data.epic.id}")
                            self._raise_if_immediate_shutdown()
                            await self._mark_blocked(epic_data, "[CRITICAL] Git commit failed")
                            return result
                        self.output_formatter.commit_info(
                            commit_hash[:8], result.commit_message or ""
                        )
                    self._raise_if_immediate_shutdown()
                    await self._close_beads(epic_data, result)
                    return result

                # Verification failed
                logger.warning(
                    "Verification failed for %s (attempt %d/%d)",
                    epic_data.epic.id,
                    retry_attempt + 1,
                    max_retries + 1,
                )
                if retry_attempt < max_retries:
                    retry_attempt += 1
                    retry_error_context = error_output
                    files_from_previous = result.files_changed
                    # Clean up result file for retry
                    self._cleanup_result_file(result_path)
                    continue

                # Out of retries
                self.output_formatter.warn(
                    f"Verification failed {max_retries + 1} times for "
                    f"{epic_data.epic.id} — marking blocked, discarding changes"
                )
                self._raise_if_immediate_shutdown()
                await self._mark_blocked(
                    epic_data,
                    f"[CRITICAL] Failed verification after {max_retries + 1} attempts.\n{error_output}",
                )
                await self._discard_changes()
                self._cleanup_result_file(result_path)
                return None

            # NOT_DONE — partial progress, no retry
            if result.outcome == Outcome.NOT_DONE:
                logger.info("Agent reported partial progress for %s", epic_data.epic.id)
                # Clean up result file before commit so it doesn't get staged
                self._cleanup_result_file(result_path)
                if result.files_changed and result.commit_message:
                    self._raise_if_immediate_shutdown()
                    await self._do_git_commit(result)
                return result

            # Fallthrough — shouldn't happen
            break

        return None

    # -- Context building -----------------------------------------------------

    def _build_iteration_context(
        self,
        epic_data: EpicWithChildren,
        retry_attempt: int = 0,
        retry_error_context: str | None = None,
        files_from_previous: list[str] | None = None,
    ) -> IterationContext:
        """Build an IterationContext from epic data and runner state."""
        state = self._read_state_file()
        current_hash = self._get_current_commit_hash()

        steps = [
            StepContext(
                step_id=child.title.lower().replace(" ", "-"),
                bead_id=child.id,
                title=child.title,
                description=child.description,
                status=child.status,
            )
            for child in epic_data.children
        ]

        task = TaskContext(
            epic_id=epic_data.epic.id,
            epic_title=epic_data.epic.title,
            epic_description=epic_data.epic.description,
            acceptance_criteria=epic_data.epic.acceptance_criteria,
            category=epic_data.epic.issue_type,
            steps=steps,
        )

        result_file_path = str(
            IterationResult.result_path(self.config.result_file_dir, epic_data.epic.id)
        )

        return IterationContext(
            task=task,
            state=state,
            current_commit_hash=current_hash,
            retry_attempt=retry_attempt,
            retry_error_context=retry_error_context,
            files_from_previous=files_from_previous or [],
            result_file_path=result_file_path,
        )

    # -- State file -----------------------------------------------------------

    def _read_state_file(self) -> StateFile | None:
        """Read state.md, returning None if missing or invalid."""
        state_path = Path(self.config.state_file)
        try:
            return StateFile.read(state_path)
        except (ValueError, OSError) as exc:
            logger.warning("Failed to read state file: %s", exc)
            return None

    def _update_state_commit_hash(self, new_hash: str) -> None:
        """Update the commit hash in state.md after a successful commit."""
        state_path = Path(self.config.state_file)
        state = self._read_state_file()
        if state is not None:
            state.update_commit_hash(state_path, new_hash)

    # -- Result file ----------------------------------------------------------

    def _read_result_file(self, path: Path) -> IterationResult | None:
        """Parse result.json.  Returns None if missing/invalid."""
        try:
            return IterationResult.from_file(path)
        except ValueError as exc:
            logger.warning("Invalid result file: %s", exc)
            return None

    def _cleanup_result_file(self, path: Path) -> None:
        """Remove the result file after processing."""
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.debug("Failed to clean up result file: %s", path)

    def _cleanup_all_result_files(self) -> None:
        """Remove any stale iteration-result-*.json files from the result dir.

        Prevents leftover result files from previous runs bleeding into commits.
        """
        result_dir = Path(self.config.result_file_dir)
        if not result_dir.is_dir():
            return
        for f in result_dir.glob("iteration-result-*.json"):
            try:
                f.unlink()
                logger.debug("Cleaned up stale result file: %s", f)
            except OSError:
                logger.debug("Failed to clean up stale result file: %s", f)

    # -- Git ------------------------------------------------------------------

    @staticmethod
    def _split_git_paths(output: str) -> list[str]:
        """Split git output from name-only commands (newline or NUL-delimited)."""
        if not output:
            return []
        if "\0" in output:
            return [p for p in output.split("\0") if p]
        return [line for line in output.splitlines() if line]

    @staticmethod
    def _is_runner_internal_transient(path: str) -> bool:
        """True when path is a runner-internal .choochoo transient file."""
        return path == _RUNNER_INTERNAL_STATE_FILE or path.startswith(
            _RUNNER_INTERNAL_RESULT_PREFIX
        )

    async def _get_non_transient_dirty_files(self) -> list[str]:
        """Return dirty tracked files, excluding runner-internal transient files."""
        returncode, stdout, _ = await run_command(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=".",
        )
        if returncode != 0 or stdout.strip() != "true":
            logger.debug("Skipping clean-worktree preflight: not in a git worktree")
            return []

        # Include unstaged/staged tracked paths. Untracked files are allowed.
        commands = [
            ["git", "diff", "--name-only", "-z"],
            ["git", "diff", "--name-only", "--cached", "-z"],
        ]

        seen: set[str] = set()
        dirty: list[str] = []
        for cmd in commands:
            returncode_cmd, stdout_cmd, _ = await run_command(cmd, cwd=".")
            if returncode_cmd != 0:
                logger.debug("Skipping failed git dirty-file probe: %s", cmd)
                continue
            for path in self._split_git_paths(stdout_cmd):
                if path in seen or self._is_runner_internal_transient(path):
                    continue
                seen.add(path)
                dirty.append(path)

        return dirty

    def _get_current_commit_hash(self) -> str:
        """Return the current HEAD commit hash (sync, fast)."""
        import subprocess

        try:
            result = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            return result.stdout.strip() if result.returncode == 0 else "unknown"
        except Exception:
            return "unknown"

    async def _get_actual_changed_files(
        self,
        reported_files: list[str] | None = None,
    ) -> list[str]:
        """Return the list of files to stage for commit.

        Combines two sources:
        1. Tracked files with modifications (``git diff --name-only``).
        2. Untracked files that the agent reported in ``files_changed``,
           verified to actually exist on disk.

        Runner-internal files (state.md, iteration results) are excluded.
        """
        # 1. Tracked modifications / deletions
        returncode, stdout, _ = await run_command(["git", "diff", "--name-only"], cwd=".")
        tracked = [f for f in stdout.strip().splitlines() if f] if returncode == 0 else []

        # 2. Untracked files the agent says it created
        untracked: list[str] = []
        if reported_files:
            returncode2, stdout2, _ = await run_command(
                ["git", "ls-files", "--others", "--exclude-standard"],
                cwd=".",
            )
            if returncode2 == 0:
                git_untracked = set(stdout2.strip().splitlines())
                for f in reported_files:
                    if f in git_untracked:
                        untracked.append(f)

        # Combine, deduplicate, preserve order
        seen: set[str] = set()
        result: list[str] = []
        for f in tracked + untracked:
            if f in seen or self._is_runner_internal_transient(f):
                continue
            seen.add(f)
            result.append(f)
        return result

    async def _do_git_commit(self, result: IterationResult) -> str | None:
        """Stage changed files and commit as Ralph.

        Stages tracked modifications (from ``git diff``) plus any new
        untracked files that the agent reported in ``files_changed``.
        Logs a warning on mismatch between the two sources.
        """
        actual_files = await self._get_actual_changed_files(result.files_changed)

        if not actual_files:
            logger.debug("No files to commit")
            return None

        # Cross-check: compare agent's report vs actual changes
        reported = set(result.files_changed)
        actual = set(actual_files)
        unreported = actual - reported
        phantom = reported - actual
        if unreported:
            logger.warning(
                "Unreported files (in working tree but not in result.json): %s",
                sorted(unreported),
            )
        if phantom:
            logger.debug(
                "Phantom files (in result.json but not in working tree): %s",
                sorted(phantom),
            )

        # Stage actual changed files (git diff is source of truth)
        _git = [
            "git",
            "-c",
            "user.name=ralph-choochoo",
            "-c",
            "user.email=260075235+ralph-choochoo@users.noreply.github.com",
        ]
        add_cmd = _git + ["add", "--"] + actual_files
        returncode, _, stderr = await run_command(add_cmd, cwd=".")
        if returncode != 0:
            logger.error("git add failed: %s", stderr)
            return None

        # Commit as Ralph
        msg = result.commit_message or f"chore: iteration for {result.bead_id}"
        commit_cmd = _git + ["commit", "-m", msg]
        returncode, stdout, stderr = await run_command(commit_cmd, cwd=".")
        if returncode != 0:
            logger.error("git commit failed: %s", stderr)
            return None

        # Get new hash
        new_hash = self._get_current_commit_hash()
        self._update_state_commit_hash(new_hash)
        logger.info("Committed: %s", new_hash[:8])
        return new_hash

    async def _discard_changes(self) -> None:
        """Discard all working tree changes after max retries exhausted."""
        await run_command(["git", "checkout", "--", "."], cwd=".")
        # Also remove untracked files the agent may have created
        await run_command(["git", "clean", "-fd", "--exclude=.choochoo/"], cwd=".")
        logger.info("Discarded working tree changes")

    # -- Verification ---------------------------------------------------------

    async def _run_verification(
        self,
        config_checks: list[str],
        epic_data: EpicWithChildren,
    ) -> tuple[bool, str]:
        """Run verification checks.  Returns (passed, error_output)."""
        errors: list[str] = []
        total_checks = 0

        timeout: float = getattr(self.config.verification, "timeout", 120.0)

        # Run global checks from config
        for check_str in config_checks:
            try:
                parsed = parse_acceptance_criteria(check_str, timeout=timeout)
            except ValueError as exc:
                logger.error("Invalid verification check DSL: %s", check_str)
                total_checks += 1
                errors.append(f"Invalid verification check DSL: {exc}")
                break
            if not parsed:
                # Bare string → Bash command
                logger.debug("Running global check (bare command): %s", check_str)
                total_checks += 1
                returncode, stdout, stderr = await run_command(
                    ["sh", "-c", check_str], cwd=".", timeout=timeout
                )
                if returncode != 0:
                    errors.append(f"bash: {check_str}: {stderr or stdout}")
            else:
                for check in parsed:
                    logger.debug("Running global check: %s", check.describe())
                    total_checks += 1
                    vr = await check.run(".")
                    if not vr.passed:
                        errors.append(f"{check.describe()}: {vr.message}")

        # Run per-task checks from acceptance_criteria
        ac = epic_data.epic.acceptance_criteria
        if ac:
            if errors:
                logger.debug("Skipping acceptance_criteria checks due to earlier failures")
            else:
                try:
                    ac_checks = parse_acceptance_criteria(ac, timeout=timeout)
                except ValueError as exc:
                    logger.error("Invalid acceptance_criteria DSL on %s", epic_data.epic.id)
                    total_checks += 1
                    errors.append(f"Invalid acceptance_criteria DSL: {exc}")
                else:
                    if ac_checks:
                        logger.info(
                            "Parsed %d DSL check(s) from acceptance_criteria", len(ac_checks)
                        )
                    else:
                        logger.warning(
                            "acceptance_criteria is non-empty but yielded 0 DSL checks "
                            "(content may be plain text, not DSL): %s",
                            repr(ac[:200]),
                        )
                    for check in ac_checks:
                        logger.debug("Running per-task check: %s", check.describe())
                        total_checks += 1
                        vr = await check.run(".")
                        if not vr.passed:
                            errors.append(f"{check.describe()}: {vr.message}")
        else:
            logger.debug(
                "No acceptance_criteria on bead %s — no per-task checks to run",
                epic_data.epic.id,
            )

        if total_checks == 0:
            logger.warning(
                "Verification passed vacuously — 0 checks ran "
                "(no global checks configured, no acceptance_criteria on bead)"
            )

        n_passed = total_checks - len(errors)

        if errors:
            error_output = "\n".join(errors)
            logger.info("Verification FAILED: %d/%d check(s) failed", len(errors), total_checks)
            for err in errors:
                logger.info("  ↳ %s", err)
            self.output_formatter.verification_status(False, n_passed, total_checks, errors)
            return False, error_output

        if total_checks > 0:
            logger.info("Verification PASSED: %d check(s) all green", total_checks)
        self.output_formatter.verification_status(True, n_passed, total_checks)
        return True, ""

    # -- Beads lifecycle ------------------------------------------------------

    async def _close_beads(self, epic_data: EpicWithChildren, result: IterationResult) -> None:
        """Close all child step beads, add summary notes, then close the epic.

        In the v2 single-session model the agent completes all steps in one
        pass, so we close every child unconditionally rather than matching
        against ``steps_completed``.  If we move to a multi-session model
        where each step is a separate agent invocation, revisit this to
        close only the steps the agent actually completed.
        """
        for child in epic_data.children:
            try:
                await self.beads_client.close(child.id)
                logger.debug("Closed step %s", child.id)
            except Exception:
                logger.warning("Failed to close step %s", child.id, exc_info=True)

        # Add summary comment and close epic
        if result.notes:
            try:
                await self.beads_client.add_comment(
                    epic_data.epic.id, self.config.assignee, result.notes
                )
            except Exception:
                logger.warning("Failed to add comment to %s", epic_data.epic.id, exc_info=True)

        try:
            await self.beads_client.close(epic_data.epic.id)
            logger.info("Closed epic %s", epic_data.epic.id)
        except Exception:
            logger.warning("Failed to close epic %s", epic_data.epic.id, exc_info=True)

    async def _mark_blocked(self, epic_data: EpicWithChildren, comment: str | None = None) -> None:
        """Mark an epic as blocked after exhausting retries."""
        if comment:
            try:
                await self.beads_client.add_comment(
                    epic_data.epic.id, self.config.assignee, comment
                )
            except Exception:
                logger.warning(
                    "Failed to add blocked comment to %s", epic_data.epic.id, exc_info=True
                )

        try:
            await self.beads_client.update_status(epic_data.epic.id, "blocked")
            logger.info("Marked %s as blocked", epic_data.epic.id)
        except Exception:
            logger.warning("Failed to mark %s as blocked", epic_data.epic.id, exc_info=True)


class _TokenAccum:
    """Mutable accumulator for token counts across retry attempts."""

    def __init__(self, input_t: int, output_t: int, cache_t: int) -> None:
        self.input_tokens = input_t
        self.output_tokens = output_t
        self.cache_tokens = cache_t
        self.cost_usd: float | None = None
