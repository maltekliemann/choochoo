"""Integration tests for BdClient against a real ``bd`` binary.

Each test operates on a real beads database in a temp directory.
Requires ``bd`` and ``git`` on PATH.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from choochoo.adapters.beads_client.client import BdClient
from choochoo.domain.bead_detail import BeadDetail
from choochoo.domain.molecule import Molecule
from choochoo.domain.status import Status
from choochoo.domain.step import Step
from choochoo.exceptions import BdClientError
from tests.integration.conftest import (
    pour_molecule,
    requires_bd,
    requires_git,
)

pytestmark = [requires_bd, requires_git, pytest.mark.integration]


# ---------------------------------------------------------------------------
# _run
# ---------------------------------------------------------------------------


class TestRun:
    @pytest.mark.asyncio
    async def test_returns_parsed_json(self, bd_repo: Path) -> None:
        client = BdClient(cwd=bd_repo)
        # bd ready with no beads should return an empty list
        result = await client._run("ready", "--type", "epic")
        assert isinstance(result, list)

    @pytest.mark.asyncio
    async def test_raises_on_invalid_command(self, bd_repo: Path) -> None:
        client = BdClient(cwd=bd_repo)
        with pytest.raises(BdClientError):
            await client._run("not-a-real-command")


# ---------------------------------------------------------------------------
# ready_unassigned
# ---------------------------------------------------------------------------


class TestReadyUnassigned:
    @pytest.mark.asyncio
    async def test_empty_when_no_beads(self, bd_repo: Path) -> None:
        client = BdClient(cwd=bd_repo)
        result = await client.ready_unassigned()
        assert result == []

    @pytest.mark.asyncio
    async def test_returns_poured_molecule(self, bd_repo_with_formula: Path) -> None:
        mol_id = pour_molecule(bd_repo_with_formula, "Integration Test Mol")
        client = BdClient(cwd=bd_repo_with_formula)

        result = await client.ready_unassigned()

        assert len(result) >= 1
        ids = [b.bead_id for b in result]
        assert mol_id in ids

    @pytest.mark.asyncio
    async def test_returns_bead_details(self, bd_repo_with_formula: Path) -> None:
        pour_molecule(bd_repo_with_formula, "Detail Test")
        client = BdClient(cwd=bd_repo_with_formula)

        result = await client.ready_unassigned()
        assert len(result) >= 1
        bead = result[0]
        assert isinstance(bead, BeadDetail)
        assert bead.bead_id
        assert bead.title

    @pytest.mark.asyncio
    async def test_limit_parameter(self, bd_repo_with_formula: Path) -> None:
        pour_molecule(bd_repo_with_formula, "Limit A")
        pour_molecule(bd_repo_with_formula, "Limit B")
        client = BdClient(cwd=bd_repo_with_formula)

        result = await client.ready_unassigned(limit=1)
        assert len(result) == 1


# ---------------------------------------------------------------------------
# show
# ---------------------------------------------------------------------------


class TestShow:
    @pytest.mark.asyncio
    async def test_returns_bead_detail(self, bd_repo_with_formula: Path) -> None:
        mol_id = pour_molecule(bd_repo_with_formula, "Show Test")
        client = BdClient(cwd=bd_repo_with_formula)

        result = await client.show(mol_id)

        assert isinstance(result, BeadDetail)
        assert result.bead_id == mol_id
        assert "Show Test" in result.title

    @pytest.mark.asyncio
    async def test_nonexistent_raises_error(self, bd_repo: Path) -> None:
        """bd show returns exit 1 for nonexistent beads."""
        client = BdClient(cwd=bd_repo)
        with pytest.raises(BdClientError):
            await client.show("nonexistent-bead-id-12345")


# ---------------------------------------------------------------------------
# claim / update_status / close
# ---------------------------------------------------------------------------


class TestClaimAndLifecycle:
    @pytest.mark.asyncio
    async def test_claim_sets_assignee(self, bd_repo_with_formula: Path) -> None:
        mol_id = pour_molecule(bd_repo_with_formula, "Claim Test")
        client = BdClient(cwd=bd_repo_with_formula)

        await client.claim(mol_id)

        detail = await client.show(mol_id)
        assert detail.assignee  # Should be set after claiming

    @pytest.mark.asyncio
    async def test_update_status(self, bd_repo_with_formula: Path) -> None:
        mol_id = pour_molecule(bd_repo_with_formula, "Status Test")
        client = BdClient(cwd=bd_repo_with_formula)

        await client.update_status(mol_id, Status.IN_PROGRESS)

        detail = await client.show(mol_id)
        assert detail.status == "in_progress"

    @pytest.mark.asyncio
    async def test_close_bead(self, bd_repo_with_formula: Path) -> None:
        mol_id = pour_molecule(bd_repo_with_formula, "Close Test")
        client = BdClient(cwd=bd_repo_with_formula)

        await client.close(mol_id, "completed")

        detail = await client.show(mol_id)
        assert detail.status == "closed"


# ---------------------------------------------------------------------------
# comment
# ---------------------------------------------------------------------------


class TestComment:
    @pytest.mark.asyncio
    async def test_comment_succeeds(self, bd_repo_with_formula: Path) -> None:
        mol_id = pour_molecule(bd_repo_with_formula, "Comment Test")
        client = BdClient(cwd=bd_repo_with_formula)

        # Should not raise
        await client.comment(mol_id, "Integration test comment")


# ---------------------------------------------------------------------------
# ready_mol
# ---------------------------------------------------------------------------


class TestReadyMol:
    @pytest.mark.asyncio
    async def test_returns_ready_steps(self, bd_repo_with_formula: Path) -> None:
        mol_id = pour_molecule(bd_repo_with_formula, "Ready Mol Test")
        client = BdClient(cwd=bd_repo_with_formula)

        result = await client.ready_mol(mol_id)

        # At least the first step should be ready
        assert len(result) >= 1
        assert all(isinstance(b, BeadDetail) for b in result)


# ---------------------------------------------------------------------------
# get_molecule_with_steps
# ---------------------------------------------------------------------------


class TestGetMoleculeWithSteps:
    @pytest.mark.asyncio
    async def test_hydrates_full_molecule(self, bd_repo_with_formula: Path) -> None:
        mol_id = pour_molecule(bd_repo_with_formula, "Hydrate Test")
        client = BdClient(cwd=bd_repo_with_formula)

        mol = await client.get_molecule_with_steps(mol_id)

        assert isinstance(mol, Molecule)
        assert mol.root_id == mol_id
        assert "Hydrate Test" in mol.title
        assert len(mol.steps) >= 1
        assert all(isinstance(s, Step) for s in mol.steps)

    @pytest.mark.asyncio
    async def test_steps_have_correct_initial_status(
        self, bd_repo_with_formula: Path
    ) -> None:
        mol_id = pour_molecule(bd_repo_with_formula, "Step Status Test")
        client = BdClient(cwd=bd_repo_with_formula)

        mol = await client.get_molecule_with_steps(mol_id)

        # All steps should start as open
        for step in mol.steps:
            assert step.status == Status.OPEN


# ---------------------------------------------------------------------------
# delete
# ---------------------------------------------------------------------------


class TestDelete:
    @pytest.mark.asyncio
    async def test_delete_bead(self, bd_repo_with_formula: Path) -> None:
        mol_id = pour_molecule(bd_repo_with_formula, "Delete Test")
        client = BdClient(cwd=bd_repo_with_formula)

        await client.delete(mol_id)

        # After delete, bd show returns exit 1
        with pytest.raises(BdClientError):
            await client.show(mol_id)


# ---------------------------------------------------------------------------
# dep_add
# ---------------------------------------------------------------------------


class TestDepAdd:
    @pytest.mark.asyncio
    async def test_add_dependency(self, bd_repo_with_formula: Path) -> None:
        mol_a = pour_molecule(bd_repo_with_formula, "Dep A")
        mol_b = pour_molecule(bd_repo_with_formula, "Dep B")
        client = BdClient(cwd=bd_repo_with_formula)

        await client.dep_add(mol_b, mol_a, "blocks")

        detail = await client.show(mol_b)
        dep_ids = [d.bead_id for d in detail.dependencies]
        assert mol_a in dep_ids


# ---------------------------------------------------------------------------
# find_in_progress_molecules
# ---------------------------------------------------------------------------


class TestFindInProgressMolecules:
    @pytest.mark.asyncio
    async def test_empty_when_none_in_progress(self, bd_repo: Path) -> None:
        client = BdClient(cwd=bd_repo)
        result = await client.find_in_progress_molecules()
        assert result == []

    @pytest.mark.asyncio
    async def test_finds_in_progress_molecule(self, bd_repo_with_formula: Path) -> None:
        mol_id = pour_molecule(bd_repo_with_formula, "Find IP Test")
        client = BdClient(cwd=bd_repo_with_formula)

        # Set up as the runner would: assignee=ralph-choochoo + in_progress
        await client._run(
            "update",
            mol_id,
            "--status",
            "in_progress",
            "--assignee",
            "ralph-choochoo",
        )

        result = await client.find_in_progress_molecules()

        ids = [b.bead_id for b in result]
        assert mol_id in ids
