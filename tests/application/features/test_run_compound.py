"""Tests for RunCompound compound selection logic."""

from __future__ import annotations

from pathlib import Path

import pytest

from choochoo.application.features.run_compound import (
    CompoundSelection,
    detect_feature_branch,
    resolve_compound,
    select_compound,
    select_molecule_normal,
    select_molecule_recover,
)
from choochoo.domain.bead_detail import BeadDetail, Dependency
from choochoo.domain.compound import Compound
from choochoo.domain.molecule import Molecule
from choochoo.domain.status import Status
from choochoo.exceptions import CompoundSelectionError, NoWorkAvailableError

# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class _FakeGit:
    """Fake GitProtocol for testing."""

    def __init__(self, branch: str = "main") -> None:
        self._branch = branch

    def try_trivial_rebase(self, branch: str, worktree_path: Path) -> None:
        pass

    def merge_ff_only(self, branch: str) -> None:
        pass

    def delete_branch(self, branch: str) -> None:
        pass

    def list_worktrees(self) -> list[str]:
        return []

    def list_branches(self, pattern: str) -> list[str]:
        return []

    def get_current_branch(self) -> str:
        return self._branch

    def worktree_exists(self, path: Path) -> bool:
        return False

    def worktree_is_healthy(self, path: Path) -> bool:
        return (path / ".git").exists()

    def prune_worktrees(self) -> None:
        pass

    def force_remove_worktree(self, path: Path) -> None:
        pass

    def get_head_sha(self) -> str:
        return "abc123"


class _FakeBeads:
    """Fake BeadsProtocol for testing.

    Supply ``ready_list`` for normal mode candidates and
    ``in_progress_list`` for recovery mode candidates.
    Use ``show_map`` to map bead IDs to details for explicit selection.
    """

    def __init__(
        self,
        ready_list: list[BeadDetail] | None = None,
        in_progress_list: list[BeadDetail] | None = None,
        show_map: dict[str, BeadDetail] | None = None,
    ) -> None:
        self._ready_list = ready_list or []
        self._in_progress_list = in_progress_list or []
        self._show_map = show_map or {}

    async def ready_unassigned(self, limit: int | None = None) -> list[BeadDetail]:
        return self._ready_list

    async def show(self, bead_id: str) -> BeadDetail:
        if bead_id in self._show_map:
            return self._show_map[bead_id]
        return BeadDetail(bead_id=bead_id, title="fake", status="open")

    async def claim(self, bead_id: str) -> None:
        pass

    async def update_status(self, bead_id: str, status: Status) -> None:
        pass

    async def close(self, bead_id: str, reason: str) -> None:
        pass

    async def ready_mol(self, mol_id: str) -> list[BeadDetail]:
        return []

    async def comment(self, bead_id: str, text: str) -> None:
        pass

    async def delete(self, bead_id: str) -> None:
        pass

    async def dep_add(self, source: str, target: str, dep_type: str) -> None:
        pass

    async def find_in_progress_molecules(self) -> list[BeadDetail]:
        return self._in_progress_list

    async def create_worktree(self, branch: str, path: Path) -> None:
        pass

    async def remove_worktree(self, path: Path) -> None:
        pass

    async def get_molecule_with_steps(self, mol_root_id: str) -> Molecule:
        return Molecule(root_id=mol_root_id, title="fake")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _bead(bead_id: str, title: str = "mol", status: str = "open") -> BeadDetail:
    return BeadDetail(bead_id=bead_id, title=title, status=status)


# ===========================================================================
# detect_feature_branch
# ===========================================================================


class TestDetectFeatureBranch:
    def test_returns_branch_name(self) -> None:
        git = _FakeGit(branch="feature/my-branch")
        assert detect_feature_branch(git) == "feature/my-branch"

    def test_returns_main_branch(self) -> None:
        git = _FakeGit(branch="main")
        assert detect_feature_branch(git) == "main"

    def test_detached_head_raises(self) -> None:
        git = _FakeGit(branch="HEAD")
        with pytest.raises(CompoundSelectionError, match="HEAD is detached"):
            detect_feature_branch(git)

    def test_detached_head_error_message(self) -> None:
        git = _FakeGit(branch="HEAD")
        with pytest.raises(CompoundSelectionError) as exc_info:
            detect_feature_branch(git)
        assert "named branch" in str(exc_info.value)


# ===========================================================================
# select_molecule_normal
# ===========================================================================


class TestSelectMoleculeNormal:
    @pytest.mark.asyncio
    async def test_auto_select_single_candidate(self) -> None:
        mol = _bead("mol-1", "Test molecule")
        beads = _FakeBeads(ready_list=[mol])
        result = await select_molecule_normal(beads)
        assert result.bead_id == "mol-1"

    @pytest.mark.asyncio
    async def test_no_candidates_raises_no_work(self) -> None:
        beads = _FakeBeads(ready_list=[])
        with pytest.raises(NoWorkAvailableError, match="No work available"):
            await select_molecule_normal(beads)

    @pytest.mark.asyncio
    async def test_multiple_candidates_raises_ambiguity(self) -> None:
        beads = _FakeBeads(ready_list=[_bead("mol-1"), _bead("mol-2")])
        with pytest.raises(CompoundSelectionError, match="Multiple molecules"):
            await select_molecule_normal(beads)

    @pytest.mark.asyncio
    async def test_ambiguity_error_lists_ids(self) -> None:
        beads = _FakeBeads(ready_list=[_bead("mol-a"), _bead("mol-b"), _bead("mol-c")])
        with pytest.raises(CompoundSelectionError) as exc_info:
            await select_molecule_normal(beads)
        msg = str(exc_info.value)
        assert "mol-a" in msg
        assert "mol-b" in msg
        assert "mol-c" in msg

    @pytest.mark.asyncio
    async def test_ambiguity_error_suggests_cli(self) -> None:
        beads = _FakeBeads(ready_list=[_bead("mol-1"), _bead("mol-2")])
        with pytest.raises(CompoundSelectionError) as exc_info:
            await select_molecule_normal(beads)
        assert "CLI positional" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_explicit_mol_id_bypasses_query(self) -> None:
        detail = _bead("explicit-mol", "Explicit", "open")
        beads = _FakeBeads(
            ready_list=[],  # would cause NoWorkAvailableError if queried
            show_map={"explicit-mol": detail},
        )
        result = await select_molecule_normal(beads, mol_id="explicit-mol")
        assert result.bead_id == "explicit-mol"

    @pytest.mark.asyncio
    async def test_explicit_mol_id_uses_show(self) -> None:
        detail = _bead("mol-x", "X Molecule", "in_progress")
        beads = _FakeBeads(show_map={"mol-x": detail})
        result = await select_molecule_normal(beads, mol_id="mol-x")
        assert result.title == "X Molecule"
        assert result.status == "in_progress"


# ===========================================================================
# select_molecule_recover
# ===========================================================================


class TestSelectMoleculeRecover:
    @pytest.mark.asyncio
    async def test_auto_select_single_in_progress(self) -> None:
        mol = _bead("mol-r1", "Recovering", "in_progress")
        beads = _FakeBeads(in_progress_list=[mol])
        result = await select_molecule_recover(beads)
        assert result.bead_id == "mol-r1"

    @pytest.mark.asyncio
    async def test_no_in_progress_raises_no_work(self) -> None:
        beads = _FakeBeads(in_progress_list=[])
        with pytest.raises(NoWorkAvailableError, match="No in-progress"):
            await select_molecule_recover(beads)

    @pytest.mark.asyncio
    async def test_multiple_in_progress_raises_ambiguity(self) -> None:
        beads = _FakeBeads(
            in_progress_list=[
                _bead("mol-r1", status="in_progress"),
                _bead("mol-r2", status="in_progress"),
            ]
        )
        with pytest.raises(CompoundSelectionError, match="Multiple in-progress"):
            await select_molecule_recover(beads)

    @pytest.mark.asyncio
    async def test_ambiguity_error_lists_ids(self) -> None:
        beads = _FakeBeads(
            in_progress_list=[
                _bead("rp-1", status="in_progress"),
                _bead("rp-2", status="in_progress"),
            ]
        )
        with pytest.raises(CompoundSelectionError) as exc_info:
            await select_molecule_recover(beads)
        msg = str(exc_info.value)
        assert "rp-1" in msg
        assert "rp-2" in msg

    @pytest.mark.asyncio
    async def test_explicit_mol_id_bypasses_query(self) -> None:
        detail = _bead("recover-explicit", "Explicit Recovery", "in_progress")
        beads = _FakeBeads(
            in_progress_list=[],  # would cause NoWorkAvailableError if queried
            show_map={"recover-explicit": detail},
        )
        result = await select_molecule_recover(beads, mol_id="recover-explicit")
        assert result.bead_id == "recover-explicit"


# ===========================================================================
# resolve_compound
# ===========================================================================


class TestResolveCompound:
    @pytest.mark.asyncio
    async def test_single_molecule_no_blocks(self) -> None:
        """Molecule with no blocks dependents yields a single-element chain."""
        beads = _FakeBeads(show_map={"mol-a": _bead("mol-a")})
        molecules, details = await resolve_compound(beads, "mol-a")
        assert molecules == ["mol-a"]
        assert "mol-a" in details

    @pytest.mark.asyncio
    async def test_linear_chain_two_molecules(self) -> None:
        """A blocks B: chain is [A, B]."""
        beads = _FakeBeads(
            show_map={
                "mol-a": BeadDetail(
                    bead_id="mol-a",
                    title="A",
                    status="open",
                    dependents=[Dependency(bead_id="mol-b", dependency_type="blocks")],
                ),
                "mol-b": _bead("mol-b"),
            }
        )
        molecules, details = await resolve_compound(beads, "mol-a")
        assert molecules == ["mol-a", "mol-b"]
        assert set(details) == {"mol-a", "mol-b"}

    @pytest.mark.asyncio
    async def test_linear_chain_three_molecules(self) -> None:
        """A blocks B, B blocks C: chain is [A, B, C]."""
        beads = _FakeBeads(
            show_map={
                "mol-a": BeadDetail(
                    bead_id="mol-a",
                    title="A",
                    status="open",
                    dependents=[Dependency(bead_id="mol-b", dependency_type="blocks")],
                ),
                "mol-b": BeadDetail(
                    bead_id="mol-b",
                    title="B",
                    status="open",
                    dependents=[Dependency(bead_id="mol-c", dependency_type="blocks")],
                ),
                "mol-c": _bead("mol-c"),
            }
        )
        molecules, details = await resolve_compound(beads, "mol-a")
        assert molecules == ["mol-a", "mol-b", "mol-c"]
        assert set(details) == {"mol-a", "mol-b", "mol-c"}

    @pytest.mark.asyncio
    async def test_non_linear_raises_error(self) -> None:
        """Molecule blocking >1 downstream raises CompoundSelectionError."""
        beads = _FakeBeads(
            show_map={
                "mol-a": BeadDetail(
                    bead_id="mol-a",
                    title="A",
                    status="open",
                    dependents=[
                        Dependency(bead_id="mol-b", dependency_type="blocks"),
                        Dependency(bead_id="mol-c", dependency_type="blocks"),
                    ],
                ),
            }
        )
        with pytest.raises(CompoundSelectionError, match="Non-linear"):
            await resolve_compound(beads, "mol-a")

    @pytest.mark.asyncio
    async def test_non_linear_error_lists_ids(self) -> None:
        """Error message includes the downstream molecule IDs."""
        beads = _FakeBeads(
            show_map={
                "mol-a": BeadDetail(
                    bead_id="mol-a",
                    title="A",
                    status="open",
                    dependents=[
                        Dependency(bead_id="mol-x", dependency_type="blocks"),
                        Dependency(bead_id="mol-y", dependency_type="blocks"),
                    ],
                ),
            }
        )
        with pytest.raises(CompoundSelectionError) as exc_info:
            await resolve_compound(beads, "mol-a")
        msg = str(exc_info.value)
        assert "mol-x" in msg
        assert "mol-y" in msg

    @pytest.mark.asyncio
    async def test_non_linear_error_includes_source_mol(self) -> None:
        """Error message includes the molecule that has multiple blocks."""
        beads = _FakeBeads(
            show_map={
                "mol-a": BeadDetail(
                    bead_id="mol-a",
                    title="A",
                    status="open",
                    dependents=[
                        Dependency(bead_id="mol-b", dependency_type="blocks"),
                        Dependency(bead_id="mol-c", dependency_type="blocks"),
                    ],
                ),
            }
        )
        with pytest.raises(CompoundSelectionError) as exc_info:
            await resolve_compound(beads, "mol-a")
        assert "mol-a" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_ignores_non_blocks_dependents(self) -> None:
        """Dependents with dependency_type != 'blocks' are ignored."""
        beads = _FakeBeads(
            show_map={
                "mol-a": BeadDetail(
                    bead_id="mol-a",
                    title="A",
                    status="open",
                    dependents=[
                        Dependency(bead_id="mol-b", dependency_type="related"),
                        Dependency(bead_id="mol-c", dependency_type="parent"),
                    ],
                ),
            }
        )
        molecules, _details = await resolve_compound(beads, "mol-a")
        assert molecules == ["mol-a"]

    @pytest.mark.asyncio
    async def test_mixed_dep_types_follows_only_blocks(self) -> None:
        """Only follows blocks dependencies, ignores others."""
        beads = _FakeBeads(
            show_map={
                "mol-a": BeadDetail(
                    bead_id="mol-a",
                    title="A",
                    status="open",
                    dependents=[
                        Dependency(bead_id="mol-b", dependency_type="blocks"),
                        Dependency(bead_id="mol-c", dependency_type="related"),
                    ],
                ),
                "mol-b": _bead("mol-b"),
            }
        )
        molecules, _details = await resolve_compound(beads, "mol-a")
        assert molecules == ["mol-a", "mol-b"]

    @pytest.mark.asyncio
    async def test_chain_starts_with_cursor(self) -> None:
        """The first element of the chain is always the cursor molecule."""
        beads = _FakeBeads(
            show_map={
                "cursor": BeadDetail(
                    bead_id="cursor",
                    title="Cursor",
                    status="open",
                    dependents=[Dependency(bead_id="next", dependency_type="blocks")],
                ),
                "next": _bead("next"),
            }
        )
        molecules, _details = await resolve_compound(beads, "cursor")
        assert molecules[0] == "cursor"

    @pytest.mark.asyncio
    async def test_callback_invoked_per_molecule(self) -> None:
        """on_molecule_loaded callback is invoked for each molecule in order."""
        beads = _FakeBeads(
            show_map={
                "mol-a": BeadDetail(
                    bead_id="mol-a",
                    title="A",
                    status="open",
                    dependents=[Dependency(bead_id="mol-b", dependency_type="blocks")],
                ),
                "mol-b": BeadDetail(
                    bead_id="mol-b",
                    title="B",
                    status="open",
                    dependents=[Dependency(bead_id="mol-c", dependency_type="blocks")],
                ),
                "mol-c": _bead("mol-c", "C"),
            }
        )
        calls: list[tuple[int, str, str]] = []
        await resolve_compound(
            beads,
            "mol-a",
            on_molecule_loaded=lambda i, mid, t: calls.append((i, mid, t)),
        )
        assert calls == [(0, "mol-a", "A"), (1, "mol-b", "B"), (2, "mol-c", "C")]

    @pytest.mark.asyncio
    async def test_callback_not_required(self) -> None:
        """resolve_compound works without a callback."""
        beads = _FakeBeads(show_map={"mol-a": _bead("mol-a")})
        molecules, _details = await resolve_compound(beads, "mol-a")
        assert molecules == ["mol-a"]


# ===========================================================================
# select_compound (integration)
# ===========================================================================


class TestSelectCompound:
    @pytest.mark.asyncio
    async def test_normal_mode_auto_select(self) -> None:
        mol = _bead("mol-1", "Single Mol")
        beads = _FakeBeads(ready_list=[mol])
        git = _FakeGit(branch="feature/work")

        result = await select_compound(beads, git)

        assert isinstance(result, CompoundSelection)
        assert result.compound.molecules == ["mol-1"]
        assert result.molecule_detail.bead_id == "mol-1"
        assert result.feature_branch == "feature/work"
        assert result.skip_claim is False

    @pytest.mark.asyncio
    async def test_normal_mode_no_work_path_17(self) -> None:
        beads = _FakeBeads(ready_list=[])
        git = _FakeGit(branch="main")

        with pytest.raises(NoWorkAvailableError, match="No work available"):
            await select_compound(beads, git)

    @pytest.mark.asyncio
    async def test_normal_mode_ambiguity(self) -> None:
        beads = _FakeBeads(ready_list=[_bead("a"), _bead("b")])
        git = _FakeGit(branch="main")

        with pytest.raises(CompoundSelectionError, match="Multiple molecules"):
            await select_compound(beads, git)

    @pytest.mark.asyncio
    async def test_normal_mode_explicit_mol_id(self) -> None:
        detail = _bead("specific-mol", "Specific")
        beads = _FakeBeads(show_map={"specific-mol": detail})
        git = _FakeGit(branch="feature/specific")

        result = await select_compound(beads, git, mol_id="specific-mol")

        assert result.compound.molecules == ["specific-mol"]
        assert result.skip_claim is False

    @pytest.mark.asyncio
    async def test_recover_mode_auto_select(self) -> None:
        mol = _bead("mol-r", "Recover Mol", "in_progress")
        beads = _FakeBeads(in_progress_list=[mol])
        git = _FakeGit(branch="feature/recover")

        result = await select_compound(beads, git, recover=True)

        assert result.compound.molecules == ["mol-r"]
        assert result.molecule_detail.bead_id == "mol-r"
        assert result.feature_branch == "feature/recover"
        assert result.skip_claim is True

    @pytest.mark.asyncio
    async def test_recover_mode_skip_claim_is_true(self) -> None:
        mol = _bead("mol-r", status="in_progress")
        beads = _FakeBeads(in_progress_list=[mol])
        git = _FakeGit(branch="main")

        result = await select_compound(beads, git, recover=True)
        assert result.skip_claim is True

    @pytest.mark.asyncio
    async def test_normal_mode_skip_claim_is_false(self) -> None:
        mol = _bead("mol-1")
        beads = _FakeBeads(ready_list=[mol])
        git = _FakeGit(branch="main")

        result = await select_compound(beads, git, recover=False)
        assert result.skip_claim is False

    @pytest.mark.asyncio
    async def test_recover_mode_no_work(self) -> None:
        beads = _FakeBeads(in_progress_list=[])
        git = _FakeGit(branch="main")

        with pytest.raises(NoWorkAvailableError, match="No in-progress"):
            await select_compound(beads, git, recover=True)

    @pytest.mark.asyncio
    async def test_recover_mode_ambiguity(self) -> None:
        beads = _FakeBeads(
            in_progress_list=[
                _bead("r1", status="in_progress"),
                _bead("r2", status="in_progress"),
            ]
        )
        git = _FakeGit(branch="main")

        with pytest.raises(CompoundSelectionError, match="Multiple in-progress"):
            await select_compound(beads, git, recover=True)

    @pytest.mark.asyncio
    async def test_recover_mode_explicit_mol_id(self) -> None:
        detail = _bead("r-explicit", "Recovery", "in_progress")
        beads = _FakeBeads(show_map={"r-explicit": detail})
        git = _FakeGit(branch="feature/recover")

        result = await select_compound(beads, git, recover=True, mol_id="r-explicit")

        assert result.compound.molecules == ["r-explicit"]
        assert result.skip_claim is True

    @pytest.mark.asyncio
    async def test_detached_head_errors_before_selection(self) -> None:
        """Feature branch detection runs before molecule selection."""
        mol = _bead("mol-1")
        beads = _FakeBeads(ready_list=[mol])
        git = _FakeGit(branch="HEAD")

        with pytest.raises(CompoundSelectionError, match="HEAD is detached"):
            await select_compound(beads, git)

    @pytest.mark.asyncio
    async def test_detached_head_errors_in_recover_mode(self) -> None:
        mol = _bead("mol-r", status="in_progress")
        beads = _FakeBeads(in_progress_list=[mol])
        git = _FakeGit(branch="HEAD")

        with pytest.raises(CompoundSelectionError, match="HEAD is detached"):
            await select_compound(beads, git, recover=True)

    @pytest.mark.asyncio
    async def test_compound_has_single_molecule(self) -> None:
        """The compound created should contain exactly the selected molecule."""
        mol = _bead("the-mol")
        beads = _FakeBeads(ready_list=[mol])
        git = _FakeGit(branch="main")

        result = await select_compound(beads, git)

        assert len(result.compound.molecules) == 1
        assert result.compound.current_molecule == "the-mol"
        assert result.compound.remaining_count == 1
        assert result.compound.is_complete is False

    @pytest.mark.asyncio
    async def test_compound_follows_blocks_chain(self) -> None:
        """select_compound resolves a multi-molecule chain via blocks deps."""
        mol_a = BeadDetail(
            bead_id="mol-a",
            title="A",
            status="open",
            dependents=[Dependency(bead_id="mol-b", dependency_type="blocks")],
        )
        mol_b = _bead("mol-b")
        beads = _FakeBeads(
            ready_list=[mol_a],
            show_map={"mol-a": mol_a, "mol-b": mol_b},
        )
        git = _FakeGit(branch="feature/chain")

        result = await select_compound(beads, git)

        assert result.compound.molecules == ["mol-a", "mol-b"]
        assert result.compound.current_molecule == "mol-a"
        assert result.compound.remaining_count == 2
        assert result.molecule_detail.bead_id == "mol-a"

    @pytest.mark.asyncio
    async def test_recover_mode_follows_blocks_chain(self) -> None:
        """Recovery mode also resolves the blocks chain downstream."""
        mol_r = BeadDetail(
            bead_id="mol-r",
            title="Recover",
            status="in_progress",
            dependents=[Dependency(bead_id="mol-s", dependency_type="blocks")],
        )
        mol_s = _bead("mol-s")
        beads = _FakeBeads(
            in_progress_list=[mol_r],
            show_map={"mol-r": mol_r, "mol-s": mol_s},
        )
        git = _FakeGit(branch="feature/recover")

        result = await select_compound(beads, git, recover=True)

        assert result.compound.molecules == ["mol-r", "mol-s"]
        assert result.skip_claim is True

    @pytest.mark.asyncio
    async def test_compound_non_linear_raises(self) -> None:
        """select_compound propagates non-linear error from resolve_compound."""
        mol_a = BeadDetail(
            bead_id="mol-a",
            title="A",
            status="open",
            dependents=[
                Dependency(bead_id="mol-b", dependency_type="blocks"),
                Dependency(bead_id="mol-c", dependency_type="blocks"),
            ],
        )
        beads = _FakeBeads(
            ready_list=[mol_a],
            show_map={"mol-a": mol_a},
        )
        git = _FakeGit(branch="main")

        with pytest.raises(CompoundSelectionError, match="Non-linear"):
            await select_compound(beads, git)


# ===========================================================================
# CompoundSelection dataclass
# ===========================================================================


class TestCompoundSelection:
    def test_is_frozen(self) -> None:
        sel = CompoundSelection(
            compound=Compound(molecules=["m1"]),
            molecule_detail=_bead("m1"),
            feature_branch="main",
            skip_claim=False,
            molecule_details={"m1": _bead("m1")},
        )
        with pytest.raises(AttributeError):
            sel.skip_claim = True  # type: ignore[misc]

    def test_fields(self) -> None:
        compound = Compound(molecules=["m1"])
        detail = _bead("m1", "Title")
        details = {"m1": detail}
        sel = CompoundSelection(
            compound=compound,
            molecule_detail=detail,
            feature_branch="feat/branch",
            skip_claim=True,
            molecule_details=details,
        )
        assert sel.compound is compound
        assert sel.molecule_detail is detail
        assert sel.feature_branch == "feat/branch"
        assert sel.skip_claim is True
        assert sel.molecule_details is details


# ===========================================================================
# Exception hierarchy
# ===========================================================================


class TestExceptionHierarchy:
    def test_compound_selection_error_is_application_error(self) -> None:
        from choochoo.exceptions import ApplicationError

        assert issubclass(CompoundSelectionError, ApplicationError)

    def test_no_work_available_error_is_application_error(self) -> None:
        from choochoo.exceptions import ApplicationError

        assert issubclass(NoWorkAvailableError, ApplicationError)

    def test_compound_selection_error_is_choochoo_error(self) -> None:
        from choochoo.exceptions import ChooChooError

        assert issubclass(CompoundSelectionError, ChooChooError)

    def test_no_work_available_error_is_choochoo_error(self) -> None:
        from choochoo.exceptions import ChooChooError

        assert issubclass(NoWorkAvailableError, ChooChooError)
