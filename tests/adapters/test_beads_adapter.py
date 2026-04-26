"""Tests for BeadsAdapter — application-facing wrapper around BdClient.

All tests use mock-based approach with AsyncMock (no fake scripts or real
subprocesses).

Verifies that BeadsAdapter:
- satisfies BeadsProtocol via structural subtyping
- delegates to BdClient with correct arguments
- passes through return values from BdClient
- converts BdClientError to BeadsError (with cause chaining)
- converts claim failures (already claimed/assigned) to MoleculeAlreadyClaimedError
"""

from __future__ import annotations

from unittest.mock import AsyncMock, create_autospec

import pytest

from choochoo.adapters.beads import BeadsAdapter
from choochoo.adapters.beads_client import BdClient
from choochoo.application.contracts.beads import BeadsProtocol
from choochoo.domain.bead_detail import BeadDetail
from choochoo.domain.molecule import Molecule
from choochoo.domain.status import Status
from choochoo.domain.step import Step
from choochoo.exceptions import BdClientError, BeadsError, MoleculeAlreadyClaimedError

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


def _make_mock_client() -> BdClient:
    """Create a ``create_autospec`` of BdClient with all methods as AsyncMock."""
    return create_autospec(BdClient, instance=True)  # type: ignore[no-any-return]


def _make_adapter(mock_client: BdClient | None = None) -> tuple[BeadsAdapter, BdClient]:
    """Create a BeadsAdapter wrapping a mock BdClient.

    Returns both the adapter and the mock client for test assertions.
    """
    client = mock_client or _make_mock_client()
    adapter = BeadsAdapter(client)
    return adapter, client


def _sample_bead_detail(**overrides: object) -> BeadDetail:
    """Build a minimal BeadDetail for testing."""
    defaults: dict[str, object] = {
        "bead_id": "bead-1",
        "title": "Test Bead",
        "status": "open",
        "dependencies": [],
        "dependents": [],
    }
    defaults.update(overrides)
    return BeadDetail(**defaults)  # type: ignore[arg-type]


def _sample_molecule(**overrides: object) -> Molecule:
    """Build a minimal Molecule for testing."""
    defaults = {
        "root_id": "mol-1",
        "title": "Test Molecule",
        "status": Status.IN_PROGRESS,
        "assignee": "ralph-choochoo",
        "steps": [
            Step(step_id="s-1", title="Step 1", status=Status.OPEN),
            Step(
                step_id="s-2",
                title="Step 2",
                status=Status.CLOSED,
                close_reason="completed",
            ),
        ],
    }
    defaults.update(overrides)
    return Molecule(**defaults)  # type: ignore[arg-type]


def _bd_client_error(stderr: str = "error") -> BdClientError:
    """Create a BdClientError with the given stderr."""
    return BdClientError(command="test", exit_code=1, stderr=stderr)


# ------------------------------------------------------------------
# Protocol conformance
# ------------------------------------------------------------------


class TestProtocolConformance:
    def test_is_instance_of_beads_protocol(self) -> None:
        mock_client = _make_mock_client()
        adapter = BeadsAdapter(mock_client)
        assert isinstance(adapter, BeadsProtocol)


# ------------------------------------------------------------------
# Delegation — each method delegates to BdClient with correct args
# ------------------------------------------------------------------


class TestDelegation:
    @pytest.mark.asyncio
    async def test_ready_unassigned_delegates(self) -> None:
        adapter, client = _make_adapter()
        expected = [_sample_bead_detail()]
        client.ready_unassigned = AsyncMock(return_value=expected)  # type: ignore[method-assign]

        result = await adapter.ready_unassigned()

        client.ready_unassigned.assert_awaited_once_with(limit=None)
        assert result == expected

    @pytest.mark.asyncio
    async def test_ready_unassigned_passes_limit(self) -> None:
        adapter, client = _make_adapter()
        client.ready_unassigned = AsyncMock(return_value=[])  # type: ignore[method-assign]

        result = await adapter.ready_unassigned(limit=5)

        client.ready_unassigned.assert_awaited_once_with(limit=5)
        assert result == []

    @pytest.mark.asyncio
    async def test_show_delegates(self) -> None:
        adapter, client = _make_adapter()
        expected = _sample_bead_detail(bead_id="mol-abc", title="My Molecule")
        client.show = AsyncMock(return_value=expected)  # type: ignore[method-assign]

        result = await adapter.show("mol-abc")

        client.show.assert_awaited_once_with("mol-abc")
        assert result == expected
        assert result.bead_id == "mol-abc"
        assert result.title == "My Molecule"

    @pytest.mark.asyncio
    async def test_claim_delegates(self) -> None:
        adapter, client = _make_adapter()
        client.claim = AsyncMock(return_value=None)  # type: ignore[method-assign]

        await adapter.claim("mol-1")

        client.claim.assert_awaited_once_with("mol-1")

    @pytest.mark.asyncio
    async def test_update_status_delegates(self) -> None:
        adapter, client = _make_adapter()
        client.update_status = AsyncMock(return_value=None)  # type: ignore[method-assign]

        await adapter.update_status("step-1", Status.IN_PROGRESS)

        client.update_status.assert_awaited_once_with("step-1", Status.IN_PROGRESS)

    @pytest.mark.asyncio
    async def test_close_delegates(self) -> None:
        adapter, client = _make_adapter()
        client.close = AsyncMock(return_value=None)  # type: ignore[method-assign]

        await adapter.close("step-1", "completed")

        client.close.assert_awaited_once_with("step-1", "completed")

    @pytest.mark.asyncio
    async def test_ready_mol_delegates(self) -> None:
        adapter, client = _make_adapter()
        expected = [_sample_bead_detail(bead_id="step-1")]
        client.ready_mol = AsyncMock(return_value=expected)  # type: ignore[method-assign]

        result = await adapter.ready_mol("mol-abc")

        client.ready_mol.assert_awaited_once_with("mol-abc")
        assert result == expected

    @pytest.mark.asyncio
    async def test_comment_delegates(self) -> None:
        adapter, client = _make_adapter()
        client.comment = AsyncMock(return_value=None)  # type: ignore[method-assign]

        await adapter.comment("bead-1", "audit message")

        client.comment.assert_awaited_once_with("bead-1", "audit message")

    @pytest.mark.asyncio
    async def test_delete_delegates(self) -> None:
        adapter, client = _make_adapter()
        client.delete = AsyncMock(return_value=None)  # type: ignore[method-assign]

        await adapter.delete("bead-1")

        client.delete.assert_awaited_once_with("bead-1")

    @pytest.mark.asyncio
    async def test_dep_add_delegates(self) -> None:
        adapter, client = _make_adapter()
        client.dep_add = AsyncMock(return_value=None)  # type: ignore[method-assign]

        await adapter.dep_add("bead-a", "bead-b", "blocks")

        client.dep_add.assert_awaited_once_with("bead-a", "bead-b", "blocks")

    @pytest.mark.asyncio
    async def test_find_in_progress_molecules_delegates(self) -> None:
        adapter, client = _make_adapter()
        expected = [
            _sample_bead_detail(bead_id="mol-1"),
            _sample_bead_detail(bead_id="mol-2"),
        ]
        client.find_in_progress_molecules = AsyncMock(return_value=expected)  # type: ignore[method-assign]

        result = await adapter.find_in_progress_molecules()

        client.find_in_progress_molecules.assert_awaited_once_with()
        assert result == expected
        assert len(result) == 2

    @pytest.mark.asyncio
    async def test_find_in_progress_molecules_empty(self) -> None:
        adapter, client = _make_adapter()
        client.find_in_progress_molecules = AsyncMock(return_value=[])  # type: ignore[method-assign]

        result = await adapter.find_in_progress_molecules()

        assert result == []

    @pytest.mark.asyncio
    async def test_get_molecule_with_steps_delegates(self) -> None:
        adapter, client = _make_adapter()
        expected = _sample_molecule()
        client.get_molecule_with_steps = AsyncMock(return_value=expected)  # type: ignore[method-assign]

        result = await adapter.get_molecule_with_steps("mol-1")

        client.get_molecule_with_steps.assert_awaited_once_with("mol-1")
        assert result == expected
        assert isinstance(result, Molecule)
        assert result.root_id == "mol-1"
        assert len(result.steps) == 2


# ------------------------------------------------------------------
# Error mapping — BdClientError -> BeadsError for every method
# ------------------------------------------------------------------


class TestErrorMapping:
    """Verify all adapter methods convert BdClientError to BeadsError."""

    @pytest.mark.asyncio
    async def test_ready_unassigned_wraps_error(self) -> None:
        adapter, client = _make_adapter()
        client.ready_unassigned = AsyncMock(side_effect=_bd_client_error("db error"))  # type: ignore[method-assign]

        with pytest.raises(BeadsError) as exc_info:
            await adapter.ready_unassigned()
        assert isinstance(exc_info.value.__cause__, BdClientError)

    @pytest.mark.asyncio
    async def test_show_wraps_error(self) -> None:
        adapter, client = _make_adapter()
        client.show = AsyncMock(side_effect=_bd_client_error("not found"))  # type: ignore[method-assign]

        with pytest.raises(BeadsError) as exc_info:
            await adapter.show("bad-id")
        assert isinstance(exc_info.value.__cause__, BdClientError)

    @pytest.mark.asyncio
    async def test_claim_wraps_error(self) -> None:
        adapter, client = _make_adapter()
        client.claim = AsyncMock(side_effect=_bd_client_error("network timeout"))  # type: ignore[method-assign]

        with pytest.raises(BeadsError) as exc_info:
            await adapter.claim("mol-1")
        assert isinstance(exc_info.value.__cause__, BdClientError)

    @pytest.mark.asyncio
    async def test_update_status_wraps_error(self) -> None:
        adapter, client = _make_adapter()
        client.update_status = AsyncMock(side_effect=_bd_client_error("invalid status"))  # type: ignore[method-assign]

        with pytest.raises(BeadsError) as exc_info:
            await adapter.update_status("step-1", Status.BLOCKED)
        assert isinstance(exc_info.value.__cause__, BdClientError)

    @pytest.mark.asyncio
    async def test_close_wraps_error(self) -> None:
        adapter, client = _make_adapter()
        client.close = AsyncMock(side_effect=_bd_client_error("not closeable"))  # type: ignore[method-assign]

        with pytest.raises(BeadsError) as exc_info:
            await adapter.close("step-1", "reason")
        assert isinstance(exc_info.value.__cause__, BdClientError)

    @pytest.mark.asyncio
    async def test_ready_mol_wraps_error(self) -> None:
        adapter, client = _make_adapter()
        client.ready_mol = AsyncMock(side_effect=_bd_client_error("not found"))  # type: ignore[method-assign]

        with pytest.raises(BeadsError) as exc_info:
            await adapter.ready_mol("mol-bad")
        assert isinstance(exc_info.value.__cause__, BdClientError)

    @pytest.mark.asyncio
    async def test_comment_wraps_error(self) -> None:
        adapter, client = _make_adapter()
        client.comment = AsyncMock(side_effect=_bd_client_error("permission denied"))  # type: ignore[method-assign]

        with pytest.raises(BeadsError) as exc_info:
            await adapter.comment("bead-1", "msg")
        assert isinstance(exc_info.value.__cause__, BdClientError)

    @pytest.mark.asyncio
    async def test_delete_wraps_error(self) -> None:
        adapter, client = _make_adapter()
        client.delete = AsyncMock(side_effect=_bd_client_error("not found"))  # type: ignore[method-assign]

        with pytest.raises(BeadsError) as exc_info:
            await adapter.delete("bead-bad")
        assert isinstance(exc_info.value.__cause__, BdClientError)

    @pytest.mark.asyncio
    async def test_dep_add_wraps_error(self) -> None:
        adapter, client = _make_adapter()
        client.dep_add = AsyncMock(side_effect=_bd_client_error("invalid dep"))  # type: ignore[method-assign]

        with pytest.raises(BeadsError) as exc_info:
            await adapter.dep_add("bead-a", "bead-b", "blocks")
        assert isinstance(exc_info.value.__cause__, BdClientError)

    @pytest.mark.asyncio
    async def test_find_in_progress_molecules_wraps_error(self) -> None:
        adapter, client = _make_adapter()
        client.find_in_progress_molecules = AsyncMock(  # type: ignore[method-assign]
            side_effect=_bd_client_error("db error")
        )

        with pytest.raises(BeadsError) as exc_info:
            await adapter.find_in_progress_molecules()
        assert isinstance(exc_info.value.__cause__, BdClientError)

    @pytest.mark.asyncio
    async def test_get_molecule_with_steps_wraps_error(self) -> None:
        adapter, client = _make_adapter()
        client.get_molecule_with_steps = AsyncMock(  # type: ignore[method-assign]
            side_effect=_bd_client_error("not found")
        )

        with pytest.raises(BeadsError) as exc_info:
            await adapter.get_molecule_with_steps("bad")
        assert isinstance(exc_info.value.__cause__, BdClientError)


# ------------------------------------------------------------------
# Claim error detection — already claimed/assigned -> MoleculeAlreadyClaimedError
# ------------------------------------------------------------------


class TestClaimErrorDetection:
    @pytest.mark.asyncio
    async def test_already_claimed_raises_molecule_already_claimed(self) -> None:
        adapter, client = _make_adapter()
        client.claim = AsyncMock(side_effect=_bd_client_error("already claimed"))  # type: ignore[method-assign]

        with pytest.raises(MoleculeAlreadyClaimedError):
            await adapter.claim("mol-1")

    @pytest.mark.asyncio
    async def test_already_assigned_raises_molecule_already_claimed(self) -> None:
        adapter, client = _make_adapter()
        client.claim = AsyncMock(side_effect=_bd_client_error("already assigned"))  # type: ignore[method-assign]

        with pytest.raises(MoleculeAlreadyClaimedError):
            await adapter.claim("mol-1")

    @pytest.mark.asyncio
    async def test_case_insensitive_already_claimed(self) -> None:
        adapter, client = _make_adapter()
        client.claim = AsyncMock(  # type: ignore[method-assign]
            side_effect=_bd_client_error("Already Claimed by other")
        )

        with pytest.raises(MoleculeAlreadyClaimedError):
            await adapter.claim("mol-1")

    @pytest.mark.asyncio
    async def test_other_errors_raise_beads_error_not_molecule_already_claimed(
        self,
    ) -> None:
        """Generic errors should NOT be MoleculeAlreadyClaimedError."""
        adapter, client = _make_adapter()
        client.claim = AsyncMock(side_effect=_bd_client_error("network timeout"))  # type: ignore[method-assign]

        with pytest.raises(BeadsError) as exc_info:
            await adapter.claim("mol-1")
        assert not isinstance(exc_info.value, MoleculeAlreadyClaimedError)

    @pytest.mark.asyncio
    async def test_already_claimed_chains_cause(self) -> None:
        adapter, client = _make_adapter()
        client.claim = AsyncMock(side_effect=_bd_client_error("already claimed"))  # type: ignore[method-assign]

        with pytest.raises(MoleculeAlreadyClaimedError) as exc_info:
            await adapter.claim("mol-1")
        assert isinstance(exc_info.value.__cause__, BdClientError)

    @pytest.mark.asyncio
    async def test_already_assigned_chains_cause(self) -> None:
        adapter, client = _make_adapter()
        client.claim = AsyncMock(side_effect=_bd_client_error("already assigned"))  # type: ignore[method-assign]

        with pytest.raises(MoleculeAlreadyClaimedError) as exc_info:
            await adapter.claim("mol-1")
        assert isinstance(exc_info.value.__cause__, BdClientError)
