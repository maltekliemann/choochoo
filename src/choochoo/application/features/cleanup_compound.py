"""CleanupCompound — orphan PID kill, tombstoning, and worktree retention.

Handles post-compound cleanup:

- **Orphan PID kill**: send SIGTERM to tracked child PIDs, wait a grace
  period (5 s), then SIGKILL any survivors.  Guards against stale PIDs
  via ``ProcessLookupError``/``OSError``.
- **Full success (all molecules merged)**: tombstone every molecule's root
  bead AND step beads via ``bd delete``.  Steps are discovered by
  hydrating each molecule via ``beads.get_molecule_with_steps``.
- **Failure (at least one molecule not merged)**: leave worktrees/branches
  in place unless ``--never-keep-worktrees``.  Molecule root stays
  ``in_progress``; closed step beads remain closed.  Downstream blocked.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
from pathlib import Path

from choochoo.application.contracts.beads import BeadsProtocol
from choochoo.application.contracts.git import GitProtocol
from choochoo.application.contracts.output_formatter import OutputFormatterProtocol

logger = logging.getLogger(__name__)

_KILL_GRACE: float = 5.0


# ------------------------------------------------------------------
# Orphan PID kill
# ------------------------------------------------------------------


async def kill_orphan_pids(
    pids: set[int],
    *,
    grace: float = _KILL_GRACE,
) -> None:
    """Kill tracked child PIDs: SIGTERM → wait *grace* seconds → SIGKILL.

    Handles stale PIDs gracefully (catches ``ProcessLookupError`` and
    ``OSError``).  Safe to call even when *pids* is empty.
    """
    if not pids:
        return

    logger.debug("Killing %d orphan PIDs: %s", len(pids), pids)

    # Phase 1: SIGTERM all
    alive: set[int] = set()
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
            alive.add(pid)
        except (ProcessLookupError, OSError):
            logger.debug("PID %d already gone", pid)

    if not alive:
        return

    # Phase 2: wait grace period, then SIGKILL survivors
    logger.debug("Waiting %.1fs grace period for %d PIDs", grace, len(alive))
    await asyncio.sleep(grace)

    for pid in alive:
        try:
            os.kill(pid, signal.SIGKILL)
            logger.debug("SIGKILL sent to PID %d", pid)
        except (ProcessLookupError, OSError):
            pass  # exited during grace period


# ------------------------------------------------------------------
# Tombstoning
# ------------------------------------------------------------------


async def tombstone_molecule(
    *,
    beads: BeadsProtocol,
    mol_id: str,
) -> int:
    """Tombstone a molecule's root bead and all its step beads.

    Returns the count of beads deleted (root + steps).
    """
    molecule = await beads.get_molecule_with_steps(mol_id)
    count = 0

    # Delete step beads first, then root
    for step in molecule.steps:
        await beads.delete(step.step_id)
        count += 1

    await beads.delete(mol_id)
    count += 1

    logger.debug("Tombstoned molecule %s: %d beads deleted", mol_id, count)
    return count


async def tombstone_compound(
    *,
    beads: BeadsProtocol,
    molecule_ids: list[str],
) -> int:
    """Tombstone all molecules in a compound (root + step beads).

    Returns the total count of beads deleted across all molecules.
    """
    total = 0
    for mol_id in molecule_ids:
        total += await tombstone_molecule(beads=beads, mol_id=mol_id)
    return total


# ------------------------------------------------------------------
# Full cleanup workflow
# ------------------------------------------------------------------


async def cleanup_compound(
    *,
    beads: BeadsProtocol,
    git: GitProtocol,
    output: OutputFormatterProtocol,
    molecule_ids: list[str],
    child_pids: set[int],
    success: bool,
    never_keep_worktrees: bool = False,
    worktree_paths: dict[str, Path] | None = None,
    worktree_branches: dict[str, str] | None = None,
) -> int:
    """Run the Cleanup workflow after a compound finishes.

    Parameters
    ----------
    beads:
        Beads adapter for tombstoning beads.
    git:
        Git adapter for worktree/branch removal.
    output:
        Output formatter for display callbacks.
    molecule_ids:
        Root IDs of all molecules in the compound.
    child_pids:
        Set of tracked agent subprocess PIDs to kill.
    success:
        ``True`` when every molecule was merged successfully.
    never_keep_worktrees:
        If ``True``, remove worktrees/branches even on failure.
    worktree_paths:
        Mapping of molecule root ID → worktree Path (for failure cleanup).
    worktree_branches:
        Mapping of molecule root ID → branch name (for failure cleanup).

    Returns
    -------
    int
        The number of beads tombstoned (0 on failure unless
        ``never_keep_worktrees`` triggers worktree removal).
    """
    logger.debug(
        "cleanup_compound: %d molecules, %d PIDs, success=%s, never_keep=%s",
        len(molecule_ids),
        len(child_pids),
        success,
        never_keep_worktrees,
    )
    wt_paths = worktree_paths or {}
    wt_branches = worktree_branches or {}

    # --- Phase 1: Kill orphaned agent subprocesses ---
    await kill_orphan_pids(child_pids)

    # --- Phase 2: Tombstone or preserve ---
    tombstoned = 0

    if success:
        # Full success: tombstone all molecules (root + step beads)
        logger.debug("Full success — tombstoning all molecules")
        tombstoned = await tombstone_compound(
            beads=beads,
            molecule_ids=molecule_ids,
        )
    else:
        # Failure: leave molecule roots in_progress, closed steps stay closed.
        # Worktrees/branches stay in place UNLESS --never-keep-worktrees.
        logger.debug("Failure path — molecules left in_progress")
        if never_keep_worktrees:
            logger.debug("never_keep_worktrees — removing worktrees despite failure")
            for mol_id in molecule_ids:
                wt_path = wt_paths.get(mol_id)
                wt_branch = wt_branches.get(mol_id)
                if wt_path is not None:
                    await beads.remove_worktree(wt_path)
                    output.on_worktree_removed(wt_path)
                if wt_branch is not None:
                    git.delete_branch(wt_branch)

    output.on_cleanup(tombstoned)
    logger.debug("Cleanup complete: %d beads tombstoned", tombstoned)

    return tombstoned
