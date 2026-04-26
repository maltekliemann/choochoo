"""RunCompoundLoop — compound-level orchestration extracted from CLI.

Owns the full runner loop:
- Compound header display (hydrate molecules, call output.on_compound_start)
- Compound-level state tracking (worktree_paths, worktree_branches,
  mol_statuses, total_tokens, all_success)
- The molecule iteration while-loop
- Per-molecule: claim, worktree setup, precompact hook, agent env,
  session log creation
- Retry/vote inner loop: timeout wrapping, exit diagnosis routing,
  inspector dispatch, refinery dispatch, retry counting, vote counting
- Cleanup call
- Summary display
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from choochoo.application.contracts.backend import BackendProtocol
from choochoo.application.contracts.beads import BeadsProtocol
from choochoo.application.contracts.git import GitProtocol
from choochoo.application.contracts.output_formatter import OutputFormatterProtocol
from choochoo.application.contracts.shell import ShellProtocol
from choochoo.application.features.cleanup_compound import cleanup_compound
from choochoo.application.features.inspect_molecule import (
    inspect_molecule,
    inspect_vote,
)
from choochoo.application.features.refine_molecule import refine_molecule
from choochoo.application.features.run_compound import CompoundSelection
from choochoo.application.features.work_molecule import (
    AgentResult,
    SignalState,
    build_agent_env,
    configure_precompact_hook,
    handle_handoff,
    setup_worktree,
)
from choochoo.config import Config
from choochoo.domain.agent_session import TokenUsage
from choochoo.domain.exit_diagnosis import ExitDiagnosis
from choochoo.domain.inspector_result import (
    InspectorResult,
    Passed,
    Rejected,
    VerificationFailed,
    VoteRecorded,
)
from choochoo.domain.refinery_result import Merged, RebaseConflict
from choochoo.domain.status import Status
from choochoo.exceptions import ChooChooError
from choochoo.logging import session_log_path

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CompoundResult:
    """Result of running a compound through the runner loop.

    Attributes
    ----------
    success:
        True if all molecules completed successfully.
    statuses:
        Mapping of molecule ID to final status string.
    total_tokens:
        Accumulated token usage across all molecules.
    total_duration:
        Wall-clock duration for the entire compound.
    """

    success: bool
    statuses: dict[str, str] = field(default_factory=dict)
    total_tokens: TokenUsage = field(
        default_factory=lambda: TokenUsage(
            input_tokens=0,
            output_tokens=0,
            cache_read_tokens=0,
            cache_write_tokens=0,
            cost_usd=0.0,
        )
    )
    total_duration: float = 0.0


def _zero_token_usage() -> TokenUsage:
    """Return a zero-valued TokenUsage."""
    return TokenUsage(
        input_tokens=0,
        output_tokens=0,
        cache_read_tokens=0,
        cache_write_tokens=0,
        cost_usd=0.0,
    )


async def run_compound_loop(
    *,
    beads: BeadsProtocol,
    git: GitProtocol,
    shell: ShellProtocol,
    backend: BackendProtocol,
    output: OutputFormatterProtocol,
    selection: CompoundSelection,
    config: Config,
    signal_state: SignalState,
    log_dir: Path,
    agent_args: list[str] | None,
) -> CompoundResult:
    """Run the compound through the full runner loop.

    This is the core orchestration function extracted from the CLI layer.
    It iterates through molecules, manages retry/vote counters, routes
    exit diagnoses, calls inspector/refinery, tracks token accumulation,
    and handles timeouts.

    Parameters
    ----------
    beads:
        Beads protocol adapter for molecule state management.
    git:
        Git protocol adapter for worktree operations.
    shell:
        Shell protocol adapter for verification command execution.
    backend:
        Backend protocol adapter for agent subprocess management.
    output:
        Output formatter for display callbacks.
    selection:
        The compound selection result from ``select_compound()``.
    config:
        Application configuration.
    signal_state:
        Shared signal state for handoff/shutdown handling.
    log_dir:
        Resolved log directory for session logs.
    agent_args:
        Extra CLI arguments forwarded to the agent backend.

    Returns
    -------
    CompoundResult
        The result of running the compound (success/failure, statuses,
        total tokens, total duration).
    """
    compound_obj = selection.compound
    mol_ids = compound_obj.molecules
    logger.debug("Starting compound loop: %d molecules", len(mol_ids))

    # Count steps from pre-fetched molecule details (avoids re-fetching).
    total_steps = 0
    for mid in mol_ids:
        mol_detail = selection.molecule_details.get(mid)
        if mol_detail is not None:
            total_steps += mol_detail.step_count
    logger.debug("Total steps across compound: %d", total_steps)
    output.on_compound_start(mol_ids, total_steps, log_dir)

    # Track state for cleanup
    child_pids: set[int] = set()
    worktree_paths: dict[str, Path] = {}
    worktree_branches: dict[str, str] = {}
    mol_statuses: dict[str, str] = {}
    total_tokens = _zero_token_usage()
    compound_start = time.monotonic()
    all_success = True

    # Process each molecule in the compound
    mol_index = -1
    while compound_obj.current_molecule is not None:
        mol_id = compound_obj.current_molecule
        mol = await beads.get_molecule_with_steps(mol_id)
        mol_index += 1
        logger.debug(
            "Processing molecule %d/%d: %s (%s, %d steps)",
            mol_index + 1,
            len(mol_ids),
            mol_id,
            mol.title,
            len(mol.steps),
        )

        output.on_molecule_start(
            index=mol_index,
            total=len(mol_ids),
            mol_id=mol_id,
            title=mol.title,
            step_count=len(mol.steps),
            description=mol.description,
        )

        mol_start = time.monotonic()

        # Claim the molecule (unless recovering the first molecule).
        if selection.skip_claim and mol_index == 0:
            logger.debug("Skipping claim for %s (recovery mode)", mol_id)
        else:
            logger.debug("Claiming molecule %s", mol_id)
            await beads.claim(mol_id)

        # Get the repo root from the git adapter's cwd
        repo_root = Path.cwd()

        # Setup worktree
        wt_path = await setup_worktree(
            git,
            beads,
            mol_id,
            repo_root,
            recover=config.recover,
        )
        wt_branch = f"choochoo/{mol_id}"
        worktree_paths[mol_id] = wt_path
        worktree_branches[mol_id] = wt_branch
        output.on_worktree_created(wt_path, wt_branch)

        # Configure precompact hook
        configure_precompact_hook(config.backend, wt_path, os.getpid())

        # Build agent environment
        agent_env = build_agent_env()

        # --- Retry loop: agent launch → inspect → retry on failure/block vote ---
        retry_count = 0
        vote_count = 0
        mol_done = False
        mol_failed = False

        while not mol_done and not mol_failed:
            # Create session log file
            log_path = session_log_path(log_dir, mol_id)
            output.on_agent_started(pid=os.getpid(), log_path=log_path)

            # Run agent with handoff support (with optional timeout)
            handoff_coro = handle_handoff(
                backend=backend,
                beads=beads,
                output=output,
                mol_id=mol_id,
                worktree_path=wt_path,
                env=agent_env,
                extra_args=agent_args,
                signal_state=signal_state,
                base_log_dir=log_dir,
                log_path=log_path,
            )

            try:
                if config.timeout is not None and config.timeout > 0:
                    agent_result: AgentResult = await asyncio.wait_for(
                        handoff_coro, timeout=float(config.timeout)
                    )
                else:
                    agent_result = await handoff_coro
            except asyncio.TimeoutError:
                # Agent exceeded --timeout: kill and diagnose as TIMEOUT
                backend.kill()
                molecule = await beads.get_molecule_with_steps(mol_id)
                agent_result = AgentResult(
                    diagnosis=ExitDiagnosis.TIMEOUT,
                    molecule=molecule,
                    exit_code=0,
                    duration_seconds=float(config.timeout or 0),
                    token_usage=_zero_token_usage(),
                    steps_closed_this_session=[],
                )

            total_tokens = total_tokens + agent_result.token_usage
            logger.debug(
                "Agent result: diagnosis=%s, exit_code=%s, duration=%.1fs",
                agent_result.diagnosis.name,
                agent_result.exit_code,
                agent_result.duration_seconds,
            )

            # Build diagnosis detail and notify output
            diagnosis = agent_result.diagnosis
            _diag_details = {
                ExitDiagnosis.TIMEOUT: f"after {config.timeout}s",
                ExitDiagnosis.CRASH: f"exit code {agent_result.exit_code}",
                ExitDiagnosis.UNEXPECTED_EXIT: (
                    f"{sum(1 for s in agent_result.molecule.steps if s.status.value != 'closed')}"  # noqa: E501
                    " steps remaining"
                ),
            }
            diag_detail = _diag_details.get(diagnosis, "")
            if diagnosis is not ExitDiagnosis.HANDOFF:
                output.on_exit_diagnosis(diagnosis, diag_detail)

            # Route based on exit diagnosis
            if diagnosis is ExitDiagnosis.COMPLETION:
                if not config.verification.enabled:
                    # Verification disabled — treat as Passed, skip to Refinery
                    inspector_result: InspectorResult = Passed()
                else:
                    # All steps closed — run Inspector
                    inspector_result = await inspect_molecule(
                        shell=shell,
                        beads=beads,
                        mol_id=mol_id,
                        worktree_path=wt_path,
                        global_checks=config.verification.checks,
                        acceptance_criteria=mol.acceptance_criteria,
                        steps_closed_this_session=agent_result.steps_closed_this_session,
                        retry_count=retry_count,
                        timeout=config.verification.timeout,
                    )
                output.on_inspector_result(inspector_result)

                if isinstance(inspector_result, Passed):
                    # Verification passed — run Refinery (merge)
                    refinery_result = await refine_molecule(
                        git=git,
                        beads=beads,
                        output=output,
                        mol_id=mol_id,
                        worktree_branch=wt_branch,
                        worktree_path=wt_path,
                        keep_worktrees=config.keep_worktrees,
                        never_keep_worktrees=config.never_keep_worktrees,
                    )

                    if isinstance(refinery_result, Merged):
                        mol_statuses[mol_id] = "done"
                        mol_duration = time.monotonic() - mol_start
                        output.on_molecule_end(mol_id, "done", mol_duration)
                        compound_obj.advance_cursor()
                        mol_done = True
                    else:
                        # Rebase or merge conflict — compound stops.
                        # bd auto-closes the molecule when all steps close;
                        # re-open it so the user can resolve and re-run.
                        await beads.update_status(mol_id, Status.IN_PROGRESS)
                        mol_statuses[mol_id] = "failed"
                        all_success = False
                        mol_duration = time.monotonic() - mol_start
                        if isinstance(refinery_result, RebaseConflict):
                            reason = "rebase conflict"
                        else:
                            reason = "merge conflict"
                        output.on_molecule_end(
                            mol_id,
                            "failed",
                            mol_duration,
                            reason=reason,
                        )
                        mol_failed = True
                elif isinstance(inspector_result, VerificationFailed):
                    # Verification failed — retry if under max_retries
                    retry_count += 1
                    if retry_count >= config.verification.max_retries:
                        # Max retries exhausted — reject molecule.
                        # bd auto-closes the molecule when all steps close;
                        # re-open it so the user can resolve and re-run.
                        await beads.update_status(mol_id, Status.IN_PROGRESS)
                        await beads.comment(
                            mol_id,
                            f"Inspector: REJECTED after {retry_count} retries "
                            f"(max_retries={config.verification.max_retries}).",
                        )
                        output.on_inspector_result(Rejected(retry_count=retry_count))
                        mol_statuses[mol_id] = "failed"
                        all_success = False
                        mol_duration = time.monotonic() - mol_start
                        output.on_molecule_end(
                            mol_id,
                            "failed",
                            mol_duration,
                            reason=f"rejected after {retry_count} retries",
                        )
                        mol_failed = True
                    else:
                        # Retry: re-fetch molecule state and loop back
                        mol = await beads.get_molecule_with_steps(mol_id)
                        continue
                else:
                    # Rejected or vote threshold — compound stops
                    mol_statuses[mol_id] = "failed"
                    all_success = False
                    mol_duration = time.monotonic() - mol_start
                    output.on_molecule_end(
                        mol_id,
                        "failed",
                        mol_duration,
                        reason="rejected",
                    )
                    mol_failed = True
            elif diagnosis is ExitDiagnosis.BLOCKED:
                # Agent marked step(s) as blocked/deferred — run vote handling
                vote_count += 1
                retry_count += 1
                vote_result = await inspect_vote(
                    beads=beads,
                    mol_id=mol_id,
                    molecule=agent_result.molecule,
                    vote_count=vote_count,
                    threshold=config.block_threshold,
                    retry_count=retry_count,
                    max_retries=config.max_retries,
                )
                output.on_inspector_result(vote_result)

                if isinstance(vote_result, VoteRecorded):
                    # Vote recorded, below threshold — retry with fresh agent
                    output.on_block_vote(vote_count, config.block_threshold)
                    mol = await beads.get_molecule_with_steps(mol_id)
                    continue
                elif isinstance(vote_result, Rejected):
                    # bd auto-closes the molecule when all steps close;
                    # re-open it so the user can resolve and re-run.
                    await beads.update_status(mol_id, Status.IN_PROGRESS)
                    mol_statuses[mol_id] = "failed"
                    all_success = False
                    mol_duration = time.monotonic() - mol_start
                    output.on_molecule_end(
                        mol_id,
                        "failed",
                        mol_duration,
                        reason=f"rejected after {retry_count} retries",
                    )
                    mol_failed = True
                else:
                    # VoteThresholdReached — compound stops
                    mol_statuses[mol_id] = "failed"
                    all_success = False
                    mol_duration = time.monotonic() - mol_start
                    output.on_molecule_end(
                        mol_id,
                        "failed",
                        mol_duration,
                        reason="vote threshold reached",
                    )
                    mol_failed = True
            elif diagnosis is ExitDiagnosis.TIMEOUT:
                mol_statuses[mol_id] = "failed"
                all_success = False
                mol_duration = time.monotonic() - mol_start
                output.on_molecule_end(
                    mol_id,
                    "failed",
                    mol_duration,
                    reason="timed out",
                )
                mol_failed = True
            elif diagnosis is ExitDiagnosis.CRASH:
                mol_statuses[mol_id] = "failed"
                all_success = False
                mol_duration = time.monotonic() - mol_start
                output.on_molecule_end(
                    mol_id,
                    "failed",
                    mol_duration,
                    reason=f"agent crashed (exit {agent_result.exit_code})",
                )
                mol_failed = True
            else:
                # UNEXPECTED_EXIT — compound stops
                mol_statuses[mol_id] = "failed"
                all_success = False
                mol_duration = time.monotonic() - mol_start
                output.on_molecule_end(
                    mol_id,
                    "failed",
                    mol_duration,
                    reason="unexpected exit",
                )
                mol_failed = True

        if mol_failed:
            break

    # Cleanup
    await cleanup_compound(
        beads=beads,
        git=git,
        output=output,
        molecule_ids=mol_ids,
        child_pids=child_pids,
        success=all_success,
        never_keep_worktrees=config.never_keep_worktrees,
        worktree_paths=worktree_paths,
        worktree_branches=worktree_branches,
    )

    # Summary
    total_duration = time.monotonic() - compound_start
    total_cost = total_tokens.cost_usd
    output.on_compound_summary(
        statuses=mol_statuses,
        total_duration=total_duration,
        total_tokens=total_tokens,
        total_cost=total_cost,
    )

    if not all_success:
        raise ChooChooError("Compound failed")

    return CompoundResult(
        success=all_success,
        statuses=mol_statuses,
        total_tokens=total_tokens,
        total_duration=total_duration,
    )
