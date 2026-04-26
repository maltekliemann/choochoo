"""WorkMolecule — worktree setup, agent launch, exit diagnosis, and handoff.

Handles:
- Git worktree creation at ``worktrees/<mol-id>`` with branch
  ``choochoo/<mol-id>``.
- Recovery: if worktree already exists AND molecule is in_progress,
  skip creation.  If worktree exists but molecule is NOT in_progress,
  raise ``WorktreeError``.
- PreCompact hook configuration per backend type:
  - Claude: writes ``.claude/settings.local.json`` with ``PreCompact``
    hook running ``kill -USR1 <CHOOCHOO_RUNNER_PID>``.
  - Cursor: writes ``.cursor/settings.local.json`` with ``preCompact``
    hook (camelCase).
  - Codex: no hook system — skip.
  - Mock: handoff simulated via config — skip.
- Environment injection: ``CHOOCHOO_RUNNER_PID=os.getpid()`` set in
  the agent subprocess environment dict.
- Agent launch: launches the agent via BackendProtocol, streams events
  to OutputFormatter, tracks steps closed by this session.
- Exit diagnosis: on exit, hydrates molecule state via
  ``get_molecule_with_steps()`` and runs ``diagnose_exit()`` to
  classify the outcome.
- HandleHandoff: kill-relaunch cycle on SIGUSR1 handoff diagnosis.
  Kills current agent (SIGTERM→SIGKILL grace period), relaunches
  fresh agent with same mol root ID in same worktree.  No Inspector
  on handoff.  Unlimited handoffs.  Each handoff creates a new NDJSON
  log file (new UUID).
- Signal handling: SIGINT/SIGTERM handled by infrastructure (main.py).
  SIGUSR1 installed on the event loop by main.py.
  Codex backend: ignore SIGUSR1.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from choochoo.application.contracts.backend import BackendProtocol
from choochoo.application.contracts.beads import BeadsProtocol
from choochoo.application.contracts.git import GitProtocol
from choochoo.application.contracts.output_formatter import OutputFormatterProtocol
from choochoo.domain.agent_session import TokenUsage
from choochoo.domain.events import (
    ResultEvent,
    TextEvent,
    ThinkingEvent,
    ToolResultEvent,
    ToolUseEvent,
    UsageEvent,
)
from choochoo.domain.exit_diagnosis import ExitDiagnosis, diagnose_exit
from choochoo.domain.molecule import Molecule
from choochoo.domain.status import Status
from choochoo.exceptions import WorktreeError
from choochoo.logging import session_log_path

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AgentResult:
    """Result of a single agent invocation with exit diagnosis.

    Attributes
    ----------
    diagnosis:
        The classified exit outcome (Completion, Handoff, Blocked, etc.).
    molecule:
        The hydrated molecule state after the agent exited.
    exit_code:
        The agent process exit code (from ResultEvent.is_success: 0 or 1).
    duration_seconds:
        Wall-clock duration of the agent session.
    token_usage:
        Accumulated token usage across all events in this session.
    steps_closed_this_session:
        Step IDs that were closed during this session (for Inspector
        step reopening on failure).
    """

    diagnosis: ExitDiagnosis
    molecule: Molecule
    exit_code: int
    duration_seconds: float
    token_usage: TokenUsage
    steps_closed_this_session: list[str] = field(default_factory=list)


async def setup_worktree(
    git: GitProtocol,
    beads: BeadsProtocol,
    mol_id: str,
    repo_root: Path,
    *,
    recover: bool = False,
) -> Path:
    """Create a git worktree for the molecule.

    Creates ``worktrees/<mol_id>`` with branch ``choochoo/<mol_id>``.

    Parameters
    ----------
    git:
        The git protocol adapter.
    mol_id:
        The molecule root ID (used for branch and directory naming).
    repo_root:
        The root of the repository (worktree parent).
    recover:
        If ``True``, skip creation when the worktree already exists
        (molecule is in_progress).  If ``False`` and the worktree
        already exists, raise ``WorktreeError``.

    Returns
    -------
    Path
        The absolute path to the created (or existing) worktree.

    Raises
    ------
    WorktreeError
        If the worktree already exists and ``recover`` is ``False``.
    """
    worktree_path = repo_root / ".choochoo" / "worktrees" / mol_id
    branch = f"choochoo/{mol_id}"
    logger.debug(
        "setup_worktree: mol_id=%s, path=%s, branch=%s, recover=%s",
        mol_id,
        worktree_path,
        branch,
        recover,
    )

    if git.worktree_exists(worktree_path):
        if recover:
            if git.worktree_is_healthy(worktree_path):
                logger.debug(
                    "Worktree exists, recover=True — reusing %s", worktree_path
                )
                return worktree_path

            # Corrupted worktree (e.g. force-killed session) — bd can't
            # remove it because .git is missing, so use git-level cleanup.
            logger.debug(
                "Worktree at %s is corrupted — force removing",
                worktree_path,
            )
            git.force_remove_worktree(worktree_path)
            # Fall through to create below
        else:
            logger.debug(
                "Worktree exists at %s but recover=False — raising WorktreeError",
                worktree_path,
            )
            raise WorktreeError(
                f"Worktree already exists at {worktree_path}. "
                f"Run with --recover to reuse the existing worktree, "
                f"or remove it manually: git worktree remove {worktree_path}"
            )

    # Prune stale worktree references (e.g. from manually deleted directories
    # or worktrees at old paths) so git doesn't block branch checkout.
    git.prune_worktrees()

    await beads.create_worktree(branch, worktree_path)
    logger.debug("Created worktree at %s (branch: %s)", worktree_path, branch)
    return worktree_path


def configure_precompact_hook(
    backend_type: str,
    worktree_path: Path,
    runner_pid: int,
) -> Path | None:
    """Write the PreCompact hook configuration for the given backend.

    Parameters
    ----------
    backend_type:
        One of ``"claude"``, ``"cursor"``, ``"codex"``, or ``"mock"``.
    worktree_path:
        The worktree directory where hook config is written.
    runner_pid:
        The runner PID to send SIGUSR1 to.

    Returns
    -------
    Path | None
        The path to the written settings file, or ``None`` if the
        backend has no hook system.
    """
    kill_command = f"kill -USR1 {runner_pid}"
    logger.debug(
        "configure_precompact_hook: backend=%s, worktree=%s, pid=%d",
        backend_type,
        worktree_path,
        runner_pid,
    )

    if backend_type == "claude":
        settings_dir = worktree_path / ".claude"
        settings_dir.mkdir(parents=True, exist_ok=True)
        settings_path = settings_dir / "settings.local.json"
        hook_entry = {
            "matcher": "",
            "hooks": [{"type": "command", "command": kill_command}],
        }
        settings = {"hooks": {"PreCompact": [hook_entry]}}
        settings_path.write_text(json.dumps(settings, indent=2) + "\n")
        logger.debug("Wrote PreCompact hook to %s", settings_path)
        return settings_path

    if backend_type == "cursor":
        settings_dir = worktree_path / ".cursor"
        settings_dir.mkdir(parents=True, exist_ok=True)
        settings_path = settings_dir / "settings.local.json"
        hook_entry = {
            "matcher": "",
            "hooks": [{"type": "command", "command": kill_command}],
        }
        settings = {"hooks": {"preCompact": [hook_entry]}}
        settings_path.write_text(json.dumps(settings, indent=2) + "\n")
        logger.debug("Wrote preCompact hook to %s", settings_path)
        return settings_path

    # Codex and Mock have no hook system
    logger.debug("No hook system for backend %s — skipping", backend_type)
    return None


def build_agent_env(runner_pid: int | None = None) -> dict[str, str]:
    """Build the environment dict for the agent subprocess.

    Sets ``CHOOCHOO_RUNNER_PID`` to the current process PID (or the
    given *runner_pid* for testing).

    Parameters
    ----------
    runner_pid:
        Override PID for testing.  Defaults to ``os.getpid()``.

    Returns
    -------
    dict[str, str]
        Environment variables to merge into the subprocess environment.
    """
    pid = runner_pid if runner_pid is not None else os.getpid()
    return {"CHOOCHOO_RUNNER_PID": str(pid)}


def _zero_usage() -> TokenUsage:
    """Return a zero-valued TokenUsage for accumulation."""
    return TokenUsage(
        input_tokens=0,
        output_tokens=0,
        cache_read_tokens=0,
        cache_write_tokens=0,
        cost_usd=0.0,
    )


async def run_agent(
    *,
    backend: BackendProtocol,
    beads: BeadsProtocol,
    output: OutputFormatterProtocol,
    mol_id: str,
    worktree_path: Path,
    env: dict[str, str] | None = None,
    extra_args: list[str] | None = None,
    sigusr1_received: bool = False,
    timeout_flag: bool = False,
    log_path: Path | None = None,
) -> AgentResult:
    """Launch the agent, stream events, and diagnose the exit.

    Parameters
    ----------
    backend:
        The backend adapter to launch the agent.
    beads:
        The beads adapter for molecule state hydration.
    output:
        The output formatter for streaming events to the user.
    mol_id:
        The molecule root bead ID — used as the agent prompt (plain
        string, not JSON).
    worktree_path:
        Working directory for the agent subprocess.
    env:
        Extra environment variables for the agent subprocess.
    extra_args:
        Additional CLI arguments for the agent.
    sigusr1_received:
        Whether a SIGUSR1 was received during this session (set by
        the caller's signal handler).
    timeout_flag:
        Whether a timeout occurred during this session.

    Returns
    -------
    AgentResult
        The diagnosis, hydrated molecule, token usage, and step
        tracking information.
    """
    logger.debug(
        "run_agent: mol_id=%s, worktree=%s, sigusr1=%s, timeout=%s",
        mol_id,
        worktree_path,
        sigusr1_received,
        timeout_flag,
    )
    token_usage = _zero_usage()
    exit_code = 0
    got_result_event = False
    duration_seconds = 0.0
    steps_closed: list[str] = []

    start_time = time.monotonic()

    prompt = json.dumps(
        {"mol_id": mol_id, "instruction": f"Execute this molecule: {mol_id}"}
    )
    async for event in backend.launch(
        prompt,
        worktree_path,
        env=env,
        extra_args=extra_args,
        log_path=log_path,
    ):
        if isinstance(event, TextEvent):
            logger.debug("Agent text: %s", event.text)
            output.on_text_event(event.text)
        elif isinstance(event, ThinkingEvent):
            logger.debug("Agent thinking: %s", event.text)
            output.on_thinking_event(event.text)
        elif isinstance(event, ToolUseEvent):
            logger.debug("Agent tool_use: %s %s", event.tool_name, event.tool_input)
            output.on_tool_use(event.tool_name, event.tool_input)
            # Track step closures — the agent closes steps via tool calls
            # whose tool_name is "close_step" and tool_input is JSON
            # with a "step_id" field.
            if event.tool_name == "close_step":
                try:
                    payload = json.loads(event.tool_input)
                    step_id = payload.get("step_id")
                    if step_id is not None:
                        steps_closed.append(step_id)
                except (json.JSONDecodeError, TypeError):
                    pass
        elif isinstance(event, ToolResultEvent):
            if event.is_error:
                logger.debug("Agent tool_result (error): %s", event.output)
            output.on_tool_result(event.output, event.is_error)
        elif isinstance(event, UsageEvent):
            token_usage = token_usage + TokenUsage(
                input_tokens=event.input_tokens,
                output_tokens=event.output_tokens,
                cache_read_tokens=event.cache_read_tokens,
                cache_write_tokens=event.cache_write_tokens,
                cost_usd=0.0,
            )
        elif isinstance(event, ResultEvent):
            got_result_event = True
            exit_code = 0 if event.is_success else 1
            duration_seconds = event.duration_seconds
            token_usage = token_usage + TokenUsage(
                input_tokens=0,
                output_tokens=0,
                cache_read_tokens=0,
                cache_write_tokens=0,
                cost_usd=event.cost_usd,
            )

    # Use wall-clock duration as fallback if no ResultEvent was received
    if duration_seconds == 0.0:
        duration_seconds = time.monotonic() - start_time
        logger.debug(
            "No ResultEvent received, using wall-clock duration: %.1fs",
            duration_seconds,
        )

    # Fallback: use backend's actual return code when no ResultEvent was
    # received (e.g. agent crashed immediately with bad CLI flags).
    # Only override when there was no ResultEvent — if the agent reported
    # success via ResultEvent, trust that over the process exit code.
    backend_stderr = ""
    if not got_result_event and backend.last_return_code is not None:
        if backend.last_return_code != 0:
            exit_code = backend.last_return_code
            backend_stderr = backend.last_stderr.strip()
            logger.debug("No ResultEvent — using backend return code: %d", exit_code)

    # Hydrate molecule state from beads DB (NOT bd ready --mol)
    molecule = await beads.get_molecule_with_steps(mol_id)

    # Count closed steps for exit summary
    closed_count = sum(1 for s in molecule.steps if s.status is Status.CLOSED)

    # Notify output formatter
    output.on_agent_exited(
        duration=duration_seconds,
        exit_code=exit_code,
        steps_closed=closed_count,
        steps_total=len(molecule.steps),
        token_usage=token_usage,
        error=backend_stderr,
    )

    # Run exit diagnosis
    diagnosis = diagnose_exit(
        sigusr1_received=sigusr1_received,
        exit_code=exit_code,
        timeout_flag=timeout_flag,
        molecule=molecule,
    )
    logger.debug(
        "Agent exit: diagnosis=%s, exit_code=%d, duration=%.1fs, "
        "closed=%d/%d, steps_this_session=%s",
        diagnosis.name,
        exit_code,
        duration_seconds,
        closed_count,
        len(molecule.steps),
        steps_closed,
    )

    return AgentResult(
        diagnosis=diagnosis,
        molecule=molecule,
        exit_code=exit_code,
        duration_seconds=duration_seconds,
        token_usage=token_usage,
        steps_closed_this_session=steps_closed,
    )


@dataclass
class SignalState:
    """Mutable state shared between signal handlers and the event loop.

    Attributes
    ----------
    sigusr1_received:
        Set to ``True`` when SIGUSR1 is received.  The event loop
        checks this flag after the agent exits to decide on handoff.
    shutdown_requested:
        Set to ``True`` when SIGINT/SIGTERM is received.
    """

    sigusr1_received: bool = False
    shutdown_requested: bool = False


async def handle_handoff(
    *,
    backend: BackendProtocol,
    beads: BeadsProtocol,
    output: OutputFormatterProtocol,
    mol_id: str,
    worktree_path: Path,
    env: dict[str, str] | None = None,
    extra_args: list[str] | None = None,
    signal_state: SignalState,
    base_log_dir: Path,
    timeout_flag: bool = False,
    on_new_session: Callable[[], None] | None = None,
    log_path: Path | None = None,
) -> AgentResult:
    """Run the agent with unlimited handoff support.

    This is the top-level handoff loop:

    1. Launch the agent via :func:`run_agent`.
    2. If exit diagnosis is ``HANDOFF``:
       a. Kill the current agent (backend.kill()).
       b. Notify output formatter (``on_handoff``).
       c. Reset the SIGUSR1 flag.
       d. Create a new log directory (new UUID).
       e. Invoke *on_new_session* callback (e.g. to create a session
          log file for the new agent invocation).
       f. Relaunch the agent in the **same** worktree.
       g. No Inspector on handoff.
    3. For any other diagnosis, return the result.

    On ``KeyboardInterrupt`` (ctrl+c / SIGTERM): the interrupt propagates
    up to the synchronous ``run()`` frame in ``main.py``, which kills
    the backend and exits with code 130.

    Parameters
    ----------
    backend:
        The backend adapter to launch the agent.
    beads:
        The beads adapter for molecule state hydration.
    output:
        The output formatter for streaming events to the user.
    mol_id:
        The molecule root bead ID.
    worktree_path:
        Working directory for the agent subprocess.
    env:
        Extra environment variables for the agent subprocess.
    extra_args:
        Additional CLI arguments for the agent.
    signal_state:
        The shared signal state (mutated by signal handlers).
    base_log_dir:
        Base directory for log files.  Each handoff creates a new
        UUID sub-directory under this path.
    timeout_flag:
        Whether a timeout occurred during this session.
    on_new_session:
        Optional callback invoked at the start of each handoff session.
        Used by the caller to create a new session log file.

    Returns
    -------
    AgentResult
        The final diagnosis and molecule state after all handoffs
        (or after graceful shutdown).
    """
    logger.debug("handle_handoff: mol_id=%s, worktree=%s", mol_id, worktree_path)
    handoff_count = 0
    while True:
        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id=mol_id,
            worktree_path=worktree_path,
            env=env,
            extra_args=extra_args,
            sigusr1_received=signal_state.sigusr1_received,
            timeout_flag=timeout_flag,
            log_path=log_path,
        )

        # Re-diagnose using live signal state.  The SIGUSR1 flag may
        # have been set asynchronously during the agent run (after
        # run_agent captured the bool snapshot).
        if (
            signal_state.sigusr1_received
            and result.diagnosis is not ExitDiagnosis.HANDOFF
        ):
            live_diagnosis = diagnose_exit(
                sigusr1_received=True,
                exit_code=result.exit_code,
                timeout_flag=timeout_flag,
                molecule=result.molecule,
            )
            if live_diagnosis is ExitDiagnosis.HANDOFF:
                result = AgentResult(
                    diagnosis=live_diagnosis,
                    molecule=result.molecule,
                    exit_code=result.exit_code,
                    duration_seconds=result.duration_seconds,
                    token_usage=result.token_usage,
                    steps_closed_this_session=result.steps_closed_this_session,
                )

        if result.diagnosis is not ExitDiagnosis.HANDOFF:
            logger.debug(
                "handle_handoff: final diagnosis=%s after %d handoffs",
                result.diagnosis.name,
                handoff_count,
            )
            return result

        # --- Handoff path ---
        handoff_count += 1
        logger.debug("Handoff #%d — killing agent and relaunching", handoff_count)
        # Kill the current agent process
        backend.kill()

        # Count remaining steps for on_handoff notification
        closed_count = sum(
            1 for s in result.molecule.steps if s.status is Status.CLOSED
        )
        remaining = len(result.molecule.steps) - closed_count

        # Notify output formatter
        output.on_handoff(
            duration=result.duration_seconds,
            steps_closed=closed_count,
            steps_remaining=remaining,
            token_usage=result.token_usage,
        )

        # Reset SIGUSR1 flag for next iteration
        signal_state.sigusr1_received = False

        # Create new log path for the next agent session
        log_path = session_log_path(base_log_dir, mol_id)

        # Notify caller (e.g. to update UI with new session)
        if on_new_session is not None:
            on_new_session()
