"""RecoverCrash — detect orphaned worktrees, reconstruct compound state.

The ``--recover`` entry point.  Detects orphaned ``choochoo/*`` worktrees
and branches via ``git worktree list`` and ``git branch --list choochoo/*``.
Reconstructs compound state from in-progress molecules.

Alternative entry point to RunCompound.  Per Path 12: molecule already
claimed with ``assignee=ralph-choochoo``, worktree already exists, some
steps already closed.  Skips ``--claim``, proceeds to WorkMolecule launch.
Agent picks up remaining steps via ``bd ready --mol``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from choochoo.application.contracts.beads import BeadsProtocol
from choochoo.application.contracts.git import GitProtocol
from choochoo.domain.bead_detail import BeadDetail
from choochoo.domain.compound import Compound
from choochoo.exceptions import CompoundSelectionError, NoWorkAvailableError

logger = logging.getLogger(__name__)

_BRANCH_PREFIX = "choochoo/"


@dataclass(frozen=True)
class OrphanedWorktree:
    """An orphaned choochoo worktree detected on the filesystem.

    Attributes
    ----------
    branch:
        The ``choochoo/<mol-id>`` branch name.
    mol_id:
        The molecule root ID extracted from the branch name.
    worktree_path:
        The absolute path to the worktree directory.
    """

    branch: str
    mol_id: str
    worktree_path: Path


@dataclass(frozen=True)
class RecoverySelection:
    """Result of crash recovery compound reconstruction.

    Attributes
    ----------
    compound:
        The reconstructed compound (single molecule for recovery).
    molecule_detail:
        The in-progress molecule's bead detail.
    feature_branch:
        The detected feature branch name.
    skip_claim:
        Always ``True`` — molecule is already claimed.
    orphaned_worktrees:
        Orphaned worktrees detected during recovery scan.
    """

    compound: Compound
    molecule_detail: BeadDetail
    feature_branch: str
    skip_claim: bool
    orphaned_worktrees: list[OrphanedWorktree]


def detect_orphaned_worktrees(
    git: GitProtocol,
    repo_root: Path,
) -> list[OrphanedWorktree]:
    """Detect orphaned ``choochoo/*`` worktrees and branches.

    Scans ``git worktree list`` for worktree paths under
    ``<repo_root>/worktrees/`` and ``git branch --list choochoo/*`` for
    matching branches.  Returns entries where both the worktree directory
    and the branch exist.

    Parameters
    ----------
    git:
        The git protocol adapter.
    repo_root:
        The root of the main repository.

    Returns
    -------
    list[OrphanedWorktree]
        Detected orphaned worktrees with their branch and mol_id.
    """
    logger.debug("detect_orphaned_worktrees: repo_root=%s", repo_root)
    branches = set(git.list_branches("choochoo/*"))
    worktree_paths = git.list_worktrees()
    logger.debug(
        "Found %d choochoo/* branches, %d worktrees", len(branches), len(worktree_paths)
    )

    worktrees_dir = str(repo_root / ".choochoo" / "worktrees")

    orphans: list[OrphanedWorktree] = []

    for wt_path_str in worktree_paths:
        # Only consider worktrees under <repo_root>/worktrees/
        if not wt_path_str.startswith(worktrees_dir):
            continue

        wt_path = Path(wt_path_str)
        # Extract mol_id from worktree path: worktrees/<mol-id>
        mol_id = wt_path.name
        branch = f"{_BRANCH_PREFIX}{mol_id}"

        if branch in branches:
            orphans.append(
                OrphanedWorktree(
                    branch=branch,
                    mol_id=mol_id,
                    worktree_path=wt_path,
                )
            )

    logger.debug(
        "Detected %d orphaned worktrees: %s", len(orphans), [o.mol_id for o in orphans]
    )
    return orphans


async def reconstruct_compound(
    beads: BeadsProtocol,
    orphaned_worktrees: list[OrphanedWorktree],
    mol_id: str | None = None,
) -> BeadDetail:
    """Reconstruct compound state from in-progress molecules.

    Matches orphaned worktrees against in-progress molecules from the
    beads database.  If *mol_id* is provided, selects that specific
    molecule.  Otherwise, auto-selects when exactly one in-progress
    molecule matches an orphaned worktree.

    Parameters
    ----------
    beads:
        The beads protocol adapter.
    orphaned_worktrees:
        Orphaned worktrees detected by :func:`detect_orphaned_worktrees`.
    mol_id:
        Explicit molecule ID from CLI positional argument.

    Returns
    -------
    BeadDetail
        The in-progress molecule's bead detail.

    Raises
    ------
    NoWorkAvailableError
        When no in-progress molecules match orphaned worktrees.
    CompoundSelectionError
        When multiple in-progress molecules match and no *mol_id*
        was specified.
    """
    logger.debug(
        "reconstruct_compound: mol_id=%s, %d orphaned worktrees",
        mol_id,
        len(orphaned_worktrees),
    )
    if mol_id is not None:
        logger.debug("Explicit mol_id specified: %s", mol_id)
        return await beads.show(mol_id)

    # Get all in-progress molecules assigned to ralph-choochoo
    in_progress = await beads.find_in_progress_molecules()
    logger.debug("Found %d in-progress molecules", len(in_progress))

    if not in_progress:
        raise NoWorkAvailableError("No in-progress molecules found for crash recovery")

    # Filter to those with matching orphaned worktrees
    orphan_mol_ids = {o.mol_id for o in orphaned_worktrees}
    matched = [m for m in in_progress if m.bead_id in orphan_mol_ids]
    logger.debug("Matched %d in-progress molecules to orphaned worktrees", len(matched))

    if not matched:
        # Fall back to all in-progress molecules even without worktree match.
        # The worktree might have been pruned, but the molecule is still
        # recoverable via select_molecule_recover.
        logger.debug("No worktree match — falling back to all in-progress molecules")
        matched = in_progress

    if len(matched) == 1:
        logger.debug("Auto-selected molecule: %s", matched[0].bead_id)
        return matched[0]

    ids = [m.bead_id for m in matched]
    logger.debug("Ambiguous recovery: %s", ids)
    raise CompoundSelectionError(
        f"Multiple in-progress molecules found for crash recovery: "
        f"{', '.join(ids)}. Specify one via CLI positional argument."
    )


async def resolve_recovery_compound(
    beads: BeadsProtocol,
    cursor_mol_id: str,
) -> list[str]:
    """Resolve a recovery compound by following outgoing ``blocks`` deps.

    Identical to :func:`resolve_compound` in ``run_compound.py`` — follows
    the ``blocks`` dependency chain from the cursor molecule to build a
    linear chain of molecule root IDs.

    Parameters
    ----------
    beads:
        The beads protocol adapter.
    cursor_mol_id:
        The in-progress molecule root ID to start from.

    Returns
    -------
    list[str]
        Molecule root IDs in dependency order.

    Raises
    ------
    CompoundSelectionError
        If any molecule blocks more than one downstream molecule.
    """
    # Delegate to the shared resolve_compound logic
    from choochoo.application.features.run_compound import resolve_compound

    molecules, _details = await resolve_compound(beads, cursor_mol_id)
    return molecules


async def recover_crash(
    beads: BeadsProtocol,
    git: GitProtocol,
    *,
    repo_root: Path,
    mol_id: str | None = None,
) -> RecoverySelection:
    """Run the RecoverCrash workflow.

    Entry point for ``--recover``.  Detects orphaned worktrees, matches
    them against in-progress molecules, and reconstructs the compound
    state so the caller can proceed with WorkMolecule launch.

    Parameters
    ----------
    beads:
        The beads protocol adapter.
    git:
        The git protocol adapter.
    repo_root:
        The root of the main repository.
    mol_id:
        Explicit molecule ID from CLI positional argument.

    Returns
    -------
    RecoverySelection
        The reconstructed compound with metadata for resuming work.

    Raises
    ------
    CompoundSelectionError
        On detached HEAD, ambiguous molecule selection, or non-linear
        compound.
    NoWorkAvailableError
        When no recoverable molecules are found.
    """
    logger.debug("recover_crash: repo_root=%s, mol_id=%s", repo_root, mol_id)

    # Step 1: Detect feature branch
    branch = git.get_current_branch()
    if branch == "HEAD":
        raise CompoundSelectionError(
            "HEAD is detached. The runner must be on a named branch."
        )
    feature_branch = branch
    logger.debug("Feature branch: %s", feature_branch)

    # Step 2: Detect orphaned worktrees
    orphaned_worktrees = detect_orphaned_worktrees(git, repo_root)

    # Step 3: Reconstruct compound state from in-progress molecules
    molecule_detail = await reconstruct_compound(beads, orphaned_worktrees, mol_id)
    logger.debug("Recovered molecule: %s", molecule_detail.bead_id)

    # Step 4: Resolve the compound chain
    molecules = await resolve_recovery_compound(beads, molecule_detail.bead_id)
    compound = Compound(molecules=molecules)
    logger.debug("Recovery compound: %d molecules", len(molecules))

    return RecoverySelection(
        compound=compound,
        molecule_detail=molecule_detail,
        feature_branch=feature_branch,
        skip_claim=True,
        orphaned_worktrees=orphaned_worktrees,
    )
