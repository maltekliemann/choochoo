"""RefineMolecule — merge gate, bead closure, and worktree cleanup.

Handles the Refinery workflow after Inspector verification passes:

- **Merge gate**: ``git merge --ff-only <worktree-branch>`` from the main
  repo (cwd = main repo, NOT the worktree).  Target = feature branch
  detected at startup.
- **On success**: close molecule root via ``bd close --reason merged``,
  remove worktree via ``bd worktree remove --force``, delete branch via
  ``git branch -d``.
- **On conflict (non-ff)**: FATAL — stop compound, leave worktree in
  place, molecule root stays ``in_progress`` (NOT closed).
- **Flags**: ``--keep-worktrees`` skips worktree/branch cleanup;
  ``--never-keep-worktrees`` removes even on failure.
"""

from __future__ import annotations

import logging
from pathlib import Path

from choochoo.application.contracts.beads import BeadsProtocol
from choochoo.application.contracts.git import GitProtocol
from choochoo.application.contracts.output_formatter import OutputFormatterProtocol
from choochoo.domain.refinery_result import (
    MergeConflict,
    Merged,
    RebaseConflict,
    RefineryResult,
)
from choochoo.exceptions import BeadsError, MergeConflictError, RebaseConflictError

logger = logging.getLogger(__name__)


async def refine_molecule(
    *,
    git: GitProtocol,
    beads: BeadsProtocol,
    output: OutputFormatterProtocol,
    mol_id: str,
    worktree_branch: str,
    worktree_path: Path,
    keep_worktrees: bool = False,
    never_keep_worktrees: bool = False,
) -> RefineryResult:
    """Run the Refinery workflow: merge, close bead, cleanup worktree.

    Parameters
    ----------
    git:
        The git adapter for merge and worktree operations.
        Must be configured with ``cwd`` pointing to the **main** repo
        (NOT the worktree).
    beads:
        The beads adapter for closing the molecule root.
    output:
        The output formatter for display callbacks.
    mol_id:
        The molecule root bead ID.
    worktree_branch:
        The branch name used by the worktree (e.g. ``choochoo/<mol_id>``).
    worktree_path:
        The filesystem path to the worktree directory.
    keep_worktrees:
        If ``True``, skip worktree and branch cleanup on success.
    never_keep_worktrees:
        If ``True``, remove worktree and branch even on merge failure.

    Returns
    -------
    RefineryResult
        ``Merged(commit_sha)`` on success, ``MergeConflict(error)`` on
        fast-forward failure.
    """
    logger.debug(
        "refine_molecule: mol_id=%s, branch=%s, worktree=%s, keep=%s, never_keep=%s",
        mol_id,
        worktree_branch,
        worktree_path,
        keep_worktrees,
        never_keep_worktrees,
    )
    # --- Trivial rebase (bring worktree branch up to date) ---
    try:
        logger.debug("Attempting trivial rebase of %s", worktree_branch)
        git.try_trivial_rebase(worktree_branch, worktree_path)
    except RebaseConflictError as exc:
        logger.debug("Rebase conflict: %s", exc)
        result: RefineryResult = RebaseConflict(error=str(exc))
        output.on_refinery_result(result)

        if never_keep_worktrees:
            await beads.remove_worktree(worktree_path)
            output.on_worktree_removed(worktree_path)
            git.delete_branch(worktree_branch)
            logger.debug("Removed worktree despite failure (never_keep_worktrees)")
        else:
            output.on_worktree_preserved(worktree_path)
            logger.debug("Preserving worktree at %s for inspection", worktree_path)

        return result

    # --- Merge gate ---
    try:
        logger.debug("Attempting ff-only merge of %s", worktree_branch)
        git.merge_ff_only(worktree_branch)
    except MergeConflictError as exc:
        logger.debug("Merge conflict: %s", exc)
        result = MergeConflict(error=str(exc))
        output.on_refinery_result(result)

        # --never-keep-worktrees: remove even on failure
        if never_keep_worktrees:
            await beads.remove_worktree(worktree_path)
            output.on_worktree_removed(worktree_path)
            git.delete_branch(worktree_branch)
            logger.debug("Removed worktree despite failure (never_keep_worktrees)")
        else:
            output.on_worktree_preserved(worktree_path)
            logger.debug("Preserving worktree at %s for inspection", worktree_path)

        return result

    # --- Success path ---
    commit_sha = git.get_head_sha()
    logger.debug("Merge succeeded: commit %s", commit_sha)
    result = Merged(commit_sha=commit_sha)
    output.on_refinery_result(result)

    # Close molecule root bead
    await beads.close(mol_id, "merged")
    output.on_molecule_closed(mol_id, "merged")
    logger.debug("Closed molecule %s (reason: merged)", mol_id)

    # Worktree and branch cleanup (unless --keep-worktrees)
    if not keep_worktrees:
        try:
            await beads.remove_worktree(worktree_path)
            output.on_worktree_removed(worktree_path)
            git.delete_branch(worktree_branch)
            logger.debug(
                "Cleaned up worktree %s and branch %s", worktree_path, worktree_branch
            )
        except BeadsError as exc:
            logger.error("Failed to remove worktree %s: %s", worktree_path, exc)
            output.on_worktree_cleanup_failed(worktree_path, worktree_branch, str(exc))
    else:
        logger.debug("Keeping worktree (--keep-worktrees)")

    return result
