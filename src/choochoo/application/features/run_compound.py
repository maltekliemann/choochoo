"""RunCompound — compound selection and top-level orchestration entry point.

Handles:
- Normal mode: query ``bd ready --unassigned`` for candidate molecules.
  Auto-selects when exactly one candidate, errors on ambiguity, exits
  cleanly when no work is available (Path 17).
- Recovery mode (``--recover``): query ``find_in_progress_molecules()``
  for molecules with ``status=in_progress``, ``assignee=ralph-choochoo``.
  Skips claim since molecule is already in_progress.
- Feature branch detection at startup via ``git get_current_branch()``.
  Errors if HEAD is detached.
- Compound resolution: follows outgoing ``blocks`` dependency chain from
  the cursor molecule to build a linear chain of molecule root IDs.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from choochoo.application.contracts.beads import BeadsProtocol
from choochoo.application.contracts.git import GitProtocol
from choochoo.domain.bead_detail import BeadDetail
from choochoo.domain.compound import Compound
from choochoo.exceptions import CompoundSelectionError, NoWorkAvailableError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CompoundSelection:
    """Result of compound selection.

    Attributes
    ----------
    compound:
        The compound to work on (single molecule for now).
    molecule_detail:
        The selected molecule's bead detail.
    feature_branch:
        The detected feature branch name.
    skip_claim:
        If True, skip the claim step (recovery mode — molecule already in_progress).
    molecule_details:
        Mapping of molecule root ID → BeadDetail fetched during compound
        resolution.  Used to count steps without additional subprocess
        calls.
    """

    compound: Compound
    molecule_detail: BeadDetail
    feature_branch: str
    skip_claim: bool
    molecule_details: dict[str, BeadDetail]


def detect_feature_branch(git: GitProtocol) -> str:
    """Detect the current feature branch from HEAD.

    Raises
    ------
    CompoundSelectionError
        If HEAD is detached (``git rev-parse --abbrev-ref HEAD`` returns
        ``"HEAD"``).
    """
    branch = git.get_current_branch()
    logger.debug("Current branch: %s", branch)
    if branch == "HEAD":
        raise CompoundSelectionError(
            "HEAD is detached. The runner must be on a named branch."
        )
    return branch


async def select_molecule_normal(
    beads: BeadsProtocol,
    mol_id: str | None = None,
) -> BeadDetail:
    """Select a molecule in normal (non-recover) mode.

    Parameters
    ----------
    beads:
        The beads protocol adapter.
    mol_id:
        Explicit molecule ID from CLI positional argument.
        If provided, fetches that specific molecule via ``show()``.
        If ``None``, queries ``ready_unassigned()`` for auto-selection.

    Returns
    -------
    BeadDetail
        The selected molecule's bead detail.

    Raises
    ------
    NoWorkAvailableError
        When no unassigned molecules are available (Path 17).
    CompoundSelectionError
        When multiple candidates exist and no ``mol_id`` was specified.
    """
    if mol_id is not None:
        logger.debug("Explicit mol_id=%s, fetching via show()", mol_id)
        return await beads.show(mol_id)

    logger.debug("Querying ready_unassigned()")
    candidates = await beads.ready_unassigned()
    logger.debug("Found %d candidate(s)", len(candidates))

    if len(candidates) == 0:
        raise NoWorkAvailableError("No work available. Pour molecules first?")

    if len(candidates) == 1:
        logger.debug("Auto-selected molecule: %s", candidates[0].bead_id)
        return candidates[0]

    ids = [c.bead_id for c in candidates]
    raise CompoundSelectionError(
        f"Multiple molecules available: {', '.join(ids)}. "
        "Specify one via CLI positional argument."
    )


async def select_molecule_recover(
    beads: BeadsProtocol,
    mol_id: str | None = None,
) -> BeadDetail:
    """Select a molecule in recovery mode.

    Parameters
    ----------
    beads:
        The beads protocol adapter.
    mol_id:
        Explicit molecule ID from CLI positional argument.
        If ``None``, queries ``find_in_progress_molecules()`` for
        auto-selection.

    Returns
    -------
    BeadDetail
        The selected molecule's bead detail.

    Raises
    ------
    NoWorkAvailableError
        When no in-progress molecules are found.
    CompoundSelectionError
        When multiple in-progress molecules exist and no ``mol_id``
        was specified.
    """
    if mol_id is not None:
        logger.debug("Recovery: explicit mol_id=%s, fetching via show()", mol_id)
        return await beads.show(mol_id)

    logger.debug("Recovery: querying find_in_progress_molecules()")
    candidates = await beads.find_in_progress_molecules()
    logger.debug("Recovery: found %d in-progress molecule(s)", len(candidates))

    if len(candidates) == 0:
        raise NoWorkAvailableError(
            "No in-progress molecules found for recovery. "
            "Run without --recover to pick up the next ready molecule."
        )

    if len(candidates) == 1:
        logger.debug("Recovery: auto-selected molecule: %s", candidates[0].bead_id)
        return candidates[0]

    ids = [c.bead_id for c in candidates]
    raise CompoundSelectionError(
        f"Multiple in-progress molecules found: {', '.join(ids)}. "
        "Specify one via CLI positional argument."
    )


async def resolve_compound(
    beads: BeadsProtocol,
    cursor_mol_id: str,
    on_molecule_loaded: Callable[[int, str, str], None] | None = None,
) -> tuple[list[str], dict[str, BeadDetail]]:
    """Resolve a linear compound by following outgoing ``blocks`` dependencies.

    Starting from *cursor_mol_id*, repeatedly calls ``beads.show()`` and
    inspects the **dependents** list for entries with
    ``dependency_type == "blocks"``.  Each hop appends the downstream
    molecule to the chain.

    Parameters
    ----------
    beads:
        The beads protocol adapter.
    cursor_mol_id:
        The molecule root ID to start from (the cursor position).
    on_molecule_loaded:
        Optional callback ``(index, mol_id, title)`` invoked as each
        molecule is discovered, enabling progressive display.

    Returns
    -------
    tuple[list[str], dict[str, BeadDetail]]
        Molecule root IDs in dependency order (starting with
        *cursor_mol_id*) and a dict mapping each molecule ID to its
        :class:`BeadDetail` (already fetched during resolution).

    Raises
    ------
    CompoundSelectionError
        If any molecule in the chain blocks more than one downstream
        molecule (non-linear compound).
    """
    logger.debug("Resolving compound from cursor=%s", cursor_mol_id)
    chain: list[str] = [cursor_mol_id]
    details: dict[str, BeadDetail] = {}
    current_id = cursor_mol_id
    detail = await beads.show(current_id)
    details[current_id] = detail
    logger.debug("Loaded molecule 0: %s (%s)", current_id, detail.title)
    if on_molecule_loaded is not None:
        on_molecule_loaded(0, current_id, detail.title)

    while True:
        downstream = [
            dep.bead_id for dep in detail.dependents if dep.dependency_type == "blocks"
        ]

        if len(downstream) == 0:
            break

        if len(downstream) > 1:
            raise CompoundSelectionError(
                f"Molecule {current_id} blocks multiple molecules: "
                f"{', '.join(downstream)}. Non-linear compounds are not supported."
            )

        next_id = downstream[0]
        chain.append(next_id)
        detail = await beads.show(next_id)
        details[next_id] = detail
        logger.debug(
            "Loaded molecule %d: %s (%s)",
            len(chain) - 1,
            next_id,
            detail.title,
        )
        if on_molecule_loaded is not None:
            on_molecule_loaded(len(chain) - 1, next_id, detail.title)
        current_id = next_id

    logger.debug("Compound resolved: %d molecules", len(chain))
    return chain, details


async def select_compound(
    beads: BeadsProtocol,
    git: GitProtocol,
    *,
    recover: bool = False,
    mol_id: str | None = None,
    on_molecule_loaded: Callable[[int, str, str], None] | None = None,
) -> CompoundSelection:
    """Select a compound to work on.

    Orchestrates feature branch detection, molecule selection, and
    compound construction.

    Parameters
    ----------
    beads:
        The beads protocol adapter.
    git:
        The git protocol adapter.
    recover:
        If True, use recovery mode (find in-progress molecules).
    mol_id:
        Explicit molecule ID from CLI positional argument.
    on_molecule_loaded:
        Optional callback ``(index, mol_id, title)`` invoked as each
        molecule is discovered during compound resolution.

    Returns
    -------
    CompoundSelection
        The selected compound with metadata.

    Raises
    ------
    CompoundSelectionError
        On detached HEAD or ambiguous molecule selection.
    NoWorkAvailableError
        When no work is available (Path 17).
    """
    logger.debug("select_compound recover=%s mol_id=%s", recover, mol_id)
    feature_branch = detect_feature_branch(git)

    if recover:
        detail = await select_molecule_recover(beads, mol_id)
        skip_claim = True
    else:
        detail = await select_molecule_normal(beads, mol_id)
        skip_claim = False

    molecules, molecule_details = await resolve_compound(
        beads,
        detail.bead_id,
        on_molecule_loaded=on_molecule_loaded,
    )
    compound = Compound(molecules=molecules)

    return CompoundSelection(
        compound=compound,
        molecule_detail=detail,
        feature_branch=feature_branch,
        skip_claim=skip_claim,
        molecule_details=molecule_details,
    )
