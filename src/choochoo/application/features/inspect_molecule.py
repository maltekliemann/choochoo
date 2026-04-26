"""InspectMolecule — verification command execution, vote handling, and step reopening.

Handles:
- **Verification mode** (``inspect_molecule``):
  Verification commands from TWO sources concatenated:
  1. Global checks from runner config (list of command strings).
  2. Per-bead checks parsed from molecule root ``acceptance_criteria``.
  Each command executed via ``sh -c`` with ``cwd=worktree_root``.
  Fail-fast: stops on first non-zero exit, captures stdout+stderr.
  On pass: returns ``Passed`` (caller dispatches to Refinery).
  On failure: reopens ONLY steps closed during THIS agent session
  (tracked by ``AgentResult.steps_closed_this_session``).  Steps
  closed by previous agents (before handoff) remain closed.
  Injects error output into root bead comments via ``bd comment``.

- **Vote handling mode** (``inspect_vote``):
  Invoked when ``ExitDiagnosis`` is BLOCKED.  Trusts routing — does NOT
  re-check close_reasons.  Block votes accumulated per molecule across
  all retry sessions (in-memory counter, shared for blocked AND deferred).
  votes < threshold → reopen blocked/deferred steps, retry with fresh agent.
  votes >= threshold → accepted as genuinely stuck, compound stops.
  After ``max_retries`` → ``Rejected``.
  Audit trail: writes all decisions into bead comments.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from choochoo.application.contracts.beads import BeadsProtocol
from choochoo.application.contracts.shell import ShellProtocol
from choochoo.domain.inspector_result import (
    InspectorResult,
    Passed,
    Rejected,
    VerificationFailed,
    VoteRecorded,
    VoteThresholdReached,
)
from choochoo.domain.molecule import Molecule
from choochoo.domain.status import Status
from choochoo.domain.verification_command import VerificationCommand
from choochoo.domain.verification_result import (
    VerificationCommandFailed,
    VerificationPassed,
    VerificationResult,
)

logger = logging.getLogger(__name__)


async def run_verification(
    *,
    shell: ShellProtocol,
    commands: list[VerificationCommand],
    worktree_path: Path,
    timeout: float | None = None,
) -> VerificationResult:
    """Execute verification commands sequentially, fail on first non-zero exit.

    Each command is run via ``sh -c <command>`` with *worktree_path* as the
    working directory.

    Parameters
    ----------
    shell:
        The shell adapter for subprocess execution.
    commands:
        Ordered list of verification commands to run.
    worktree_path:
        Working directory for each command (the worktree root).
    timeout:
        Per-command timeout in seconds.  ``None`` means no timeout.

    Returns
    -------
    VerificationResult
        ``VerificationPassed`` if all commands succeed, or
        ``VerificationCommandFailed`` on the first failure.
    """
    logger.debug("run_verification: %d commands in %s", len(commands), worktree_path)
    for cmd in commands:
        logger.debug("Running verification: %s", cmd.command)
        try:
            exit_code, stdout, stderr = await asyncio.wait_for(
                shell.run_command_capture(
                    "sh",
                    args=["-c", cmd.command],
                    cwd=worktree_path,
                ),
                timeout=timeout,
            )
        except asyncio.TimeoutError:
            logger.debug(
                "Verification TIMED OUT: %r after %ss",
                cmd.command,
                timeout,
            )
            return VerificationCommandFailed(
                command=cmd.command,
                exit_code=-1,
                stdout="",
                stderr=f"timed out after {timeout}s",
            )
        if exit_code != 0:
            logger.debug(
                "Verification FAILED: %r exit_code=%d",
                cmd.command,
                exit_code,
            )
            return VerificationCommandFailed(
                command=cmd.command,
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr,
            )
        logger.debug("Verification passed: %s", cmd.command)
    return VerificationPassed()


async def _reopen_session_steps(
    *,
    beads: BeadsProtocol,
    step_ids: list[str],
) -> None:
    """Reopen steps that were closed during this agent session.

    Only reopens steps that are currently CLOSED.  Steps in other states
    (e.g. already reopened by a concurrent process) are silently skipped.

    Parameters
    ----------
    beads:
        The beads adapter for status updates.
    step_ids:
        Step IDs closed during this agent session.
    """
    logger.debug("Reopening %d session steps: %s", len(step_ids), step_ids)
    for step_id in step_ids:
        await beads.update_status(step_id, Status.OPEN)


async def inspect_molecule(
    *,
    shell: ShellProtocol,
    beads: BeadsProtocol,
    mol_id: str,
    worktree_path: Path,
    global_checks: list[str],
    acceptance_criteria: str,
    steps_closed_this_session: list[str],
    retry_count: int = 0,
    timeout: float | None = None,
) -> InspectorResult:
    """Run Inspector verification mode on a molecule.

    Verification commands are assembled from two sources:

    1. **Global checks** — from the runner configuration
       ``[verification] checks`` section (list of command strings).
    2. **Per-bead checks** — parsed from the molecule root's
       ``acceptance_criteria`` field.

    Commands from both sources are concatenated (global first, then
    per-bead) and executed sequentially via ``sh -c`` with the worktree
    root as the working directory.

    Parameters
    ----------
    shell:
        The shell adapter for subprocess execution.
    beads:
        The beads adapter for step reopening and comments.
    mol_id:
        The molecule root bead ID.
    worktree_path:
        The worktree root directory (cwd for verification commands).
    global_checks:
        Global verification commands from runner config.
    acceptance_criteria:
        The molecule root's acceptance_criteria text (parsed into
        per-bead verification commands).
    steps_closed_this_session:
        Step IDs closed during this agent session.  On failure, only
        these steps are reopened — steps closed by previous agents
        remain closed.
    retry_count:
        The current retry count (passed through to the result).
    timeout:
        Per-command timeout in seconds.  ``None`` means no timeout.

    Returns
    -------
    InspectorResult
        ``Passed`` if all commands succeed, or ``VerificationFailed``
        with error details and retry count on the first failure.
    """
    logger.debug(
        "inspect_molecule: mol_id=%s, global_checks=%d, retry=%d, "
        "steps_closed_this_session=%s",
        mol_id,
        len(global_checks),
        retry_count,
        steps_closed_this_session,
    )
    # Build the concatenated command list: global first, then per-bead
    commands: list[VerificationCommand] = [
        VerificationCommand(command=c) for c in global_checks
    ]
    commands.extend(VerificationCommand.parse(acceptance_criteria))

    # If no commands to run, verification passes trivially
    if not commands:
        logger.debug("No verification commands — trivial pass")
        return Passed()

    result = await run_verification(
        shell=shell,
        commands=commands,
        worktree_path=worktree_path,
        timeout=timeout,
    )

    if isinstance(result, VerificationPassed):
        logger.debug("All %d verification commands passed", len(commands))
        return Passed()

    # --- Failure path ---
    assert isinstance(result, VerificationCommandFailed)

    # Build error message for comment injection
    error_lines: list[str] = [
        f"Verification failed: {result.command!r} exited with code {result.exit_code}",
    ]
    if result.stdout.strip():
        error_lines.append(f"stdout:\n{result.stdout.strip()}")
    if result.stderr.strip():
        error_lines.append(f"stderr:\n{result.stderr.strip()}")
    error_text = "\n".join(error_lines)

    # Inject error output into root bead comments
    await beads.comment(mol_id, error_text)

    # Reopen steps closed during THIS session only
    await _reopen_session_steps(
        beads=beads,
        step_ids=steps_closed_this_session,
    )

    return VerificationFailed(
        errors=[error_text],
        retry_count=retry_count,
    )


async def _reopen_blocked_deferred_steps(
    *,
    beads: BeadsProtocol,
    molecule: Molecule,
) -> list[str]:
    """Reopen steps that are blocked or deferred back to open.

    Returns the list of step IDs that were reopened.

    Parameters
    ----------
    beads:
        The beads adapter for status updates.
    molecule:
        The molecule with hydrated steps.
    """
    reopened: list[str] = []
    for step in molecule.steps:
        if step.status in (Status.BLOCKED, Status.DEFERRED):
            await beads.update_status(step.step_id, Status.OPEN)
            reopened.append(step.step_id)
    return reopened


async def inspect_vote(
    *,
    beads: BeadsProtocol,
    mol_id: str,
    molecule: Molecule,
    vote_count: int,
    threshold: int,
    retry_count: int,
    max_retries: int,
) -> InspectorResult:
    """Run Inspector vote handling mode on a blocked/deferred molecule.

    Called when ``ExitDiagnosis`` is BLOCKED.  Trusts the routing — does
    NOT re-check close_reasons or step statuses.  The caller has already
    determined that the molecule is blocked/deferred.

    Vote handling logic:

    1. If ``retry_count >= max_retries`` → ``Rejected`` (exhausted retries).
    2. If ``vote_count >= threshold`` → ``VoteThresholdReached`` (genuinely stuck).
    3. Otherwise → reopen blocked/deferred steps, return ``VoteRecorded``.

    All decisions are written to the bead audit trail via ``bd comment``.

    Parameters
    ----------
    beads:
        The beads adapter for step reopening and comments.
    mol_id:
        The molecule root bead ID.
    molecule:
        The hydrated molecule with current step states.
    vote_count:
        The current vote count (already incremented by caller).
    threshold:
        The vote threshold at which the molecule is accepted as stuck.
    retry_count:
        The current retry count for this molecule.
    max_retries:
        The maximum number of retries before rejection.

    Returns
    -------
    InspectorResult
        ``Rejected`` if retries exhausted, ``VoteThresholdReached`` if
        vote threshold met, or ``VoteRecorded`` if vote recorded and
        steps reopened for retry.
    """
    logger.debug(
        "inspect_vote: mol_id=%s, vote=%d/%d, retry=%d/%d",
        mol_id,
        vote_count,
        threshold,
        retry_count,
        max_retries,
    )
    # --- Path 1: retries exhausted → Rejected ---
    if retry_count >= max_retries:
        comment = (
            f"Inspector: REJECTED after {retry_count} retries "
            f"(max_retries={max_retries}). "
            f"Block vote count: {vote_count}/{threshold}."
        )
        await beads.comment(mol_id, comment)
        logger.debug("Vote: REJECTED after %d retries", retry_count)
        return Rejected(retry_count=retry_count)

    # --- Path 2: vote threshold reached → genuinely stuck ---
    if vote_count >= threshold:
        comment = (
            f"Inspector: vote threshold reached "
            f"({vote_count}/{threshold}). "
            f"Molecule accepted as genuinely stuck. "
            f"Retry count: {retry_count}."
        )
        await beads.comment(mol_id, comment)
        logger.debug("Vote: threshold reached (%d/%d)", vote_count, threshold)
        return VoteThresholdReached(vote_count=vote_count)

    # --- Path 3: vote recorded, reopen and retry ---
    reopened = await _reopen_blocked_deferred_steps(
        beads=beads,
        molecule=molecule,
    )
    comment = (
        f"Inspector: block vote recorded "
        f"({vote_count}/{threshold}). "
        f"Reopened steps: {reopened}. "
        f"Retry count: {retry_count}."
    )
    await beads.comment(mol_id, comment)
    logger.debug("Vote: recorded (%d/%d), reopened %s", vote_count, threshold, reopened)
    return VoteRecorded(vote_count=vote_count, threshold=threshold)
