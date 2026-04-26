"""BeadsProtocol — contract for the Beads DB adapter.

Defines the interface the application layer uses to interact with the
Beads database.  Adapters implement this protocol via structural
subtyping (no explicit inheritance required).
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from choochoo.domain.bead_detail import BeadDetail
from choochoo.domain.molecule import Molecule
from choochoo.domain.status import Status


@runtime_checkable
class BeadsProtocol(Protocol):
    """Contract for all runner-relevant Beads DB operations."""

    async def ready_unassigned(self, limit: int | None = None) -> list[BeadDetail]:
        """Return unassigned, unblocked beads that are ready to be claimed.

        Maps to ``bd ready --unassigned [--limit N] --json``.
        """
        ...

    async def show(self, bead_id: str) -> BeadDetail:
        """Return full detail for a single bead, including dependencies and dependents.

        Maps to ``bd show <id> --json``.
        """
        ...

    async def claim(self, bead_id: str) -> None:
        """Atomically claim a bead (sets assignee + status to in_progress).

        Maps to ``bd update <id> --claim``.
        """
        ...

    async def update_status(self, bead_id: str, status: Status) -> None:
        """Update the status of a bead.

        Maps to ``bd update <id> --status <status>``.
        """
        ...

    async def close(self, bead_id: str, reason: str) -> None:
        """Close a bead with the given reason.

        Maps to ``bd close <id> --reason "..."``.
        """
        ...

    async def ready_mol(self, mol_id: str) -> list[BeadDetail]:
        """Return ready (unblocked) steps within a molecule.

        Maps to ``bd ready --mol <mol-id> --json``.
        """
        ...

    async def comment(self, bead_id: str, text: str) -> None:
        """Add a comment to a bead's audit trail.

        Maps to ``bd comment <id> "..."``.
        """
        ...

    async def delete(self, bead_id: str) -> None:
        """Tombstone a bead (cleanup on full success).

        Maps to ``bd delete <id>``.
        """
        ...

    async def dep_add(self, source: str, target: str, dep_type: str) -> None:
        """Add a dependency between two beads.

        Maps to ``bd dep add <source> <target> --type <dep_type>``.
        """
        ...

    async def find_in_progress_molecules(self) -> list[BeadDetail]:
        """Find molecules that are currently in progress (for ``--recover`` mode).

        Returns molecules with ``status = in_progress`` and
        ``assignee = ralph-choochoo`` so the runner can resume after a crash.
        """
        ...

    async def create_worktree(self, branch: str, path: Path) -> None:
        """Create a beads-aware worktree at *path* on a new branch *branch*.

        Maps to ``bd worktree create <path> --branch <branch>``.
        """
        ...

    async def remove_worktree(self, path: Path) -> None:
        """Remove a beads-aware worktree at *path*.

        Maps to ``bd worktree remove <path> --force``.
        """
        ...

    async def get_molecule_with_steps(self, mol_root_id: str) -> Molecule:
        """Hydrate a full Molecule domain object from the bead database.

        Fetches the root bead and all child step beads, assembling them
        into a ``Molecule`` with its ``steps`` list populated in
        dependency order.
        """
        ...
