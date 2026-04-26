"""BeadsAdapter — application-facing adapter wrapping BdClient.

Implements :class:`BeadsProtocol` by delegating to :class:`BdClient` and
converting low-level :class:`BdClientError` into application-level
:class:`BeadsError` or :class:`MoleculeAlreadyClaimedError`.
"""

from __future__ import annotations

import logging
from pathlib import Path

from choochoo.adapters.beads_client import BdClient
from choochoo.domain.bead_detail import BeadDetail
from choochoo.domain.molecule import Molecule
from choochoo.domain.status import Status
from choochoo.exceptions import BdClientError, BeadsError, MoleculeAlreadyClaimedError

logger = logging.getLogger(__name__)


class BeadsAdapter:
    """Application-facing adapter for Beads DB operations.

    Wraps a :class:`BdClient` instance, catches :class:`BdClientError`,
    and re-raises as :class:`BeadsError` or :class:`MoleculeAlreadyClaimedError`.

    Parameters
    ----------
    client:
        The low-level ``BdClient`` to delegate to.
    """

    def __init__(self, client: BdClient) -> None:
        self._client = client

    async def ready_unassigned(self, limit: int | None = None) -> list[BeadDetail]:
        """Return unassigned, unblocked beads that are ready to be claimed."""
        try:
            return await self._client.ready_unassigned(limit=limit)
        except BdClientError as exc:
            raise BeadsError(str(exc)) from exc

    async def show(self, bead_id: str) -> BeadDetail:
        """Return full detail for a single bead."""
        try:
            return await self._client.show(bead_id)
        except BdClientError as exc:
            raise BeadsError(str(exc)) from exc

    async def claim(self, bead_id: str) -> None:
        """Atomically claim a bead.

        Raises :class:`MoleculeAlreadyClaimedError` if the CAS operation
        fails (bead already assigned), :class:`BeadsError` for other failures.
        """
        logger.debug("Claiming bead %s", bead_id)
        try:
            await self._client.claim(bead_id)
        except BdClientError as exc:
            if (
                "already claimed" in exc.stderr.lower()
                or "already assigned" in exc.stderr.lower()
            ):
                logger.debug("Bead %s already claimed: %s", bead_id, exc)
                raise MoleculeAlreadyClaimedError(str(exc)) from exc
            raise BeadsError(str(exc)) from exc

    async def update_status(self, bead_id: str, status: Status) -> None:
        """Update the status of a bead."""
        try:
            await self._client.update_status(bead_id, status)
        except BdClientError as exc:
            raise BeadsError(str(exc)) from exc

    async def close(self, bead_id: str, reason: str) -> None:
        """Close a bead with the given reason."""
        try:
            await self._client.close(bead_id, reason)
        except BdClientError as exc:
            raise BeadsError(str(exc)) from exc

    async def ready_mol(self, mol_id: str) -> list[BeadDetail]:
        """Return ready (unblocked) steps within a molecule."""
        try:
            return await self._client.ready_mol(mol_id)
        except BdClientError as exc:
            raise BeadsError(str(exc)) from exc

    async def comment(self, bead_id: str, text: str) -> None:
        """Add a comment to a bead's audit trail."""
        try:
            await self._client.comment(bead_id, text)
        except BdClientError as exc:
            raise BeadsError(str(exc)) from exc

    async def delete(self, bead_id: str) -> None:
        """Tombstone a bead."""
        try:
            await self._client.delete(bead_id)
        except BdClientError as exc:
            raise BeadsError(str(exc)) from exc

    async def dep_add(self, source: str, target: str, dep_type: str) -> None:
        """Add a dependency between two beads."""
        try:
            await self._client.dep_add(source, target, dep_type)
        except BdClientError as exc:
            raise BeadsError(str(exc)) from exc

    async def find_in_progress_molecules(self) -> list[BeadDetail]:
        """Find molecules currently in progress for recovery."""
        try:
            return await self._client.find_in_progress_molecules()
        except BdClientError as exc:
            raise BeadsError(str(exc)) from exc

    async def create_worktree(self, branch: str, path: Path) -> None:
        """Create a beads-aware worktree at *path* on a new branch."""
        try:
            await self._client.create_worktree(branch, path)
        except BdClientError as exc:
            raise BeadsError(str(exc)) from exc

    async def remove_worktree(self, path: Path) -> None:
        """Remove a beads-aware worktree at *path*."""
        try:
            await self._client.remove_worktree(path)
        except BdClientError as exc:
            raise BeadsError(str(exc)) from exc

    async def get_molecule_with_steps(self, mol_root_id: str) -> Molecule:
        """Hydrate a full Molecule domain object from the bead database."""
        try:
            return await self._client.get_molecule_with_steps(mol_root_id)
        except BdClientError as exc:
            raise BeadsError(str(exc)) from exc
