"""Tests for RecoverCrash — detect orphaned worktrees, reconstruct compound state."""

from __future__ import annotations

from pathlib import Path

import pytest

from choochoo.application.features.recover_crash import (
    OrphanedWorktree,
    RecoverySelection,
    detect_orphaned_worktrees,
    reconstruct_compound,
    recover_crash,
    resolve_recovery_compound,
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
    """Fake GitProtocol for testing recovery operations."""

    def __init__(
        self,
        *,
        branch: str = "main",
        worktrees: list[str] | None = None,
        branches: list[str] | None = None,
    ) -> None:
        self._branch = branch
        self._worktrees = worktrees or []
        self._branches = branches or []

    def try_trivial_rebase(self, branch: str, worktree_path: Path) -> None:
        pass

    def merge_ff_only(self, branch: str) -> None:
        pass

    def delete_branch(self, branch: str) -> None:
        pass

    def list_worktrees(self) -> list[str]:
        return self._worktrees

    def list_branches(self, pattern: str) -> list[str]:
        return self._branches

    def get_current_branch(self) -> str:
        return self._branch

    def worktree_exists(self, path: Path) -> bool:
        return str(path) in self._worktrees

    def worktree_is_healthy(self, path: Path) -> bool:
        return (path / ".git").exists()

    def prune_worktrees(self) -> None:
        pass

    def force_remove_worktree(self, path: Path) -> None:
        pass

    def get_head_sha(self) -> str:
        return "abc123"


class _FakeBeads:
    """Fake BeadsProtocol for testing recovery operations."""

    def __init__(
        self,
        *,
        in_progress_list: list[BeadDetail] | None = None,
        show_map: dict[str, BeadDetail] | None = None,
    ) -> None:
        self._in_progress_list = in_progress_list or []
        self._show_map = show_map or {}

    async def ready_unassigned(self, limit: int | None = None) -> list[BeadDetail]:
        return []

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
# detect_orphaned_worktrees
# ===========================================================================


class TestDetectOrphanedWorktrees:
    """Tests for detecting orphaned choochoo/* worktrees."""

    def test_no_worktrees_returns_empty(self) -> None:
        git = _FakeGit(worktrees=[], branches=[])
        result = detect_orphaned_worktrees(git, Path("/repo"))
        assert result == []

    def test_detects_single_orphan(self) -> None:
        git = _FakeGit(
            worktrees=["/repo/.choochoo/worktrees/mol-aaa"],
            branches=["choochoo/mol-aaa"],
        )
        result = detect_orphaned_worktrees(git, Path("/repo"))
        assert len(result) == 1
        assert result[0].mol_id == "mol-aaa"
        assert result[0].branch == "choochoo/mol-aaa"
        assert result[0].worktree_path == Path("/repo/.choochoo/worktrees/mol-aaa")

    def test_detects_multiple_orphans(self) -> None:
        git = _FakeGit(
            worktrees=[
                "/repo/.choochoo/worktrees/mol-aaa",
                "/repo/.choochoo/worktrees/mol-bbb",
            ],
            branches=["choochoo/mol-aaa", "choochoo/mol-bbb"],
        )
        result = detect_orphaned_worktrees(git, Path("/repo"))
        assert len(result) == 2
        mol_ids = {o.mol_id for o in result}
        assert mol_ids == {"mol-aaa", "mol-bbb"}

    def test_ignores_worktrees_without_matching_branch(self) -> None:
        """Worktree exists but no matching choochoo/* branch."""
        git = _FakeGit(
            worktrees=["/repo/.choochoo/worktrees/mol-aaa"],
            branches=[],  # no matching branch
        )
        result = detect_orphaned_worktrees(git, Path("/repo"))
        assert result == []

    def test_ignores_branches_without_matching_worktree(self) -> None:
        """Branch exists but no matching worktree directory."""
        git = _FakeGit(
            worktrees=[],
            branches=["choochoo/mol-aaa"],
        )
        result = detect_orphaned_worktrees(git, Path("/repo"))
        assert result == []

    def test_ignores_worktrees_outside_worktrees_dir(self) -> None:
        """Worktrees not under <repo>/worktrees/ are ignored."""
        git = _FakeGit(
            worktrees=["/other/path/mol-aaa", "/repo"],
            branches=["choochoo/mol-aaa"],
        )
        result = detect_orphaned_worktrees(git, Path("/repo"))
        assert result == []

    def test_only_matches_worktrees_under_repo_root(self) -> None:
        """Worktrees from a different repo root are ignored."""
        git = _FakeGit(
            worktrees=["/other-repo/worktrees/mol-aaa"],
            branches=["choochoo/mol-aaa"],
        )
        result = detect_orphaned_worktrees(git, Path("/repo"))
        assert result == []

    def test_mixed_matching_and_non_matching(self) -> None:
        """Only worktrees with both worktree dir and branch are returned."""
        git = _FakeGit(
            worktrees=[
                "/repo/.choochoo/worktrees/mol-aaa",  # has matching branch
                "/repo/.choochoo/worktrees/mol-bbb",  # no matching branch
            ],
            branches=["choochoo/mol-aaa"],
        )
        result = detect_orphaned_worktrees(git, Path("/repo"))
        assert len(result) == 1
        assert result[0].mol_id == "mol-aaa"

    def test_orphaned_worktree_dataclass_fields(self) -> None:
        """Verify all fields are populated correctly."""
        git = _FakeGit(
            worktrees=["/repo/.choochoo/worktrees/mol-xyz"],
            branches=["choochoo/mol-xyz"],
        )
        result = detect_orphaned_worktrees(git, Path("/repo"))
        orphan = result[0]
        assert isinstance(orphan, OrphanedWorktree)
        assert orphan.branch == "choochoo/mol-xyz"
        assert orphan.mol_id == "mol-xyz"
        assert orphan.worktree_path == Path("/repo/.choochoo/worktrees/mol-xyz")


# ===========================================================================
# reconstruct_compound
# ===========================================================================


class TestReconstructCompound:
    """Tests for reconstructing compound state from in-progress molecules."""

    @pytest.mark.asyncio
    async def test_explicit_mol_id_bypasses_search(self) -> None:
        """When mol_id is provided, it's fetched directly via show()."""
        detail = _bead("explicit-mol", "Explicit", "in_progress")
        beads = _FakeBeads(show_map={"explicit-mol": detail})
        orphans: list[OrphanedWorktree] = []

        result = await reconstruct_compound(beads, orphans, mol_id="explicit-mol")
        assert result.bead_id == "explicit-mol"

    @pytest.mark.asyncio
    async def test_auto_select_single_matching_molecule(self) -> None:
        """Single in-progress molecule matching an orphan is auto-selected."""
        mol = _bead("mol-aaa", "Molecule A", "in_progress")
        beads = _FakeBeads(in_progress_list=[mol])
        orphans = [
            OrphanedWorktree(
                branch="choochoo/mol-aaa",
                mol_id="mol-aaa",
                worktree_path=Path("/repo/.choochoo/worktrees/mol-aaa"),
            )
        ]

        result = await reconstruct_compound(beads, orphans)
        assert result.bead_id == "mol-aaa"

    @pytest.mark.asyncio
    async def test_no_in_progress_raises_no_work(self) -> None:
        """No in-progress molecules raises NoWorkAvailableError."""
        beads = _FakeBeads(in_progress_list=[])
        orphans: list[OrphanedWorktree] = []

        with pytest.raises(NoWorkAvailableError, match="No in-progress molecules"):
            await reconstruct_compound(beads, orphans)

    @pytest.mark.asyncio
    async def test_multiple_matching_raises_ambiguity(self) -> None:
        """Multiple in-progress molecules with matching orphans raises error."""
        mol_a = _bead("mol-aaa", status="in_progress")
        mol_b = _bead("mol-bbb", status="in_progress")
        beads = _FakeBeads(in_progress_list=[mol_a, mol_b])
        orphans = [
            OrphanedWorktree(
                branch="choochoo/mol-aaa",
                mol_id="mol-aaa",
                worktree_path=Path("/repo/.choochoo/worktrees/mol-aaa"),
            ),
            OrphanedWorktree(
                branch="choochoo/mol-bbb",
                mol_id="mol-bbb",
                worktree_path=Path("/repo/.choochoo/worktrees/mol-bbb"),
            ),
        ]

        with pytest.raises(CompoundSelectionError, match="Multiple in-progress"):
            await reconstruct_compound(beads, orphans)

    @pytest.mark.asyncio
    async def test_ambiguity_error_lists_ids(self) -> None:
        """Error message includes all matching molecule IDs."""
        mol_a = _bead("mol-aaa", status="in_progress")
        mol_b = _bead("mol-bbb", status="in_progress")
        beads = _FakeBeads(in_progress_list=[mol_a, mol_b])
        orphans = [
            OrphanedWorktree(
                branch="choochoo/mol-aaa",
                mol_id="mol-aaa",
                worktree_path=Path("/repo/.choochoo/worktrees/mol-aaa"),
            ),
            OrphanedWorktree(
                branch="choochoo/mol-bbb",
                mol_id="mol-bbb",
                worktree_path=Path("/repo/.choochoo/worktrees/mol-bbb"),
            ),
        ]

        with pytest.raises(CompoundSelectionError) as exc_info:
            await reconstruct_compound(beads, orphans)
        msg = str(exc_info.value)
        assert "mol-aaa" in msg
        assert "mol-bbb" in msg

    @pytest.mark.asyncio
    async def test_ambiguity_error_suggests_cli(self) -> None:
        """Error message suggests using CLI positional argument."""
        mol_a = _bead("mol-x", status="in_progress")
        mol_b = _bead("mol-y", status="in_progress")
        beads = _FakeBeads(in_progress_list=[mol_a, mol_b])
        orphans = [
            OrphanedWorktree(
                branch="choochoo/mol-x",
                mol_id="mol-x",
                worktree_path=Path("/repo/.choochoo/worktrees/mol-x"),
            ),
            OrphanedWorktree(
                branch="choochoo/mol-y",
                mol_id="mol-y",
                worktree_path=Path("/repo/.choochoo/worktrees/mol-y"),
            ),
        ]

        with pytest.raises(CompoundSelectionError) as exc_info:
            await reconstruct_compound(beads, orphans)
        assert "CLI positional" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_filters_by_orphan_worktree_match(self) -> None:
        """Only in-progress molecules matching orphaned worktrees are candidates."""
        mol_a = _bead("mol-aaa", status="in_progress")
        mol_b = _bead("mol-bbb", status="in_progress")
        beads = _FakeBeads(in_progress_list=[mol_a, mol_b])
        # Only mol-aaa has a matching orphan
        orphans = [
            OrphanedWorktree(
                branch="choochoo/mol-aaa",
                mol_id="mol-aaa",
                worktree_path=Path("/repo/.choochoo/worktrees/mol-aaa"),
            )
        ]

        result = await reconstruct_compound(beads, orphans)
        assert result.bead_id == "mol-aaa"

    @pytest.mark.asyncio
    async def test_falls_back_to_all_in_progress_when_no_orphan_match(self) -> None:
        """If no orphaned worktrees match, falls back to all in-progress molecules."""
        mol = _bead("mol-aaa", status="in_progress")
        beads = _FakeBeads(in_progress_list=[mol])
        orphans: list[OrphanedWorktree] = []  # no orphans at all

        result = await reconstruct_compound(beads, orphans)
        assert result.bead_id == "mol-aaa"

    @pytest.mark.asyncio
    async def test_fallback_multiple_in_progress_raises_ambiguity(self) -> None:
        """Fallback to all in-progress with multiple candidates raises error."""
        mol_a = _bead("mol-aaa", status="in_progress")
        mol_b = _bead("mol-bbb", status="in_progress")
        beads = _FakeBeads(in_progress_list=[mol_a, mol_b])
        orphans: list[OrphanedWorktree] = []

        with pytest.raises(CompoundSelectionError, match="Multiple in-progress"):
            await reconstruct_compound(beads, orphans)


# ===========================================================================
# resolve_recovery_compound
# ===========================================================================


class TestResolveRecoveryCompound:
    """Tests for recovery compound resolution via blocks chain."""

    @pytest.mark.asyncio
    async def test_single_molecule_no_blocks(self) -> None:
        beads = _FakeBeads(show_map={"mol-a": _bead("mol-a")})
        result = await resolve_recovery_compound(beads, "mol-a")
        assert result == ["mol-a"]

    @pytest.mark.asyncio
    async def test_follows_blocks_chain(self) -> None:
        beads = _FakeBeads(
            show_map={
                "mol-a": BeadDetail(
                    bead_id="mol-a",
                    title="A",
                    status="in_progress",
                    dependents=[Dependency(bead_id="mol-b", dependency_type="blocks")],
                ),
                "mol-b": _bead("mol-b"),
            }
        )
        result = await resolve_recovery_compound(beads, "mol-a")
        assert result == ["mol-a", "mol-b"]

    @pytest.mark.asyncio
    async def test_non_linear_raises_error(self) -> None:
        beads = _FakeBeads(
            show_map={
                "mol-a": BeadDetail(
                    bead_id="mol-a",
                    title="A",
                    status="in_progress",
                    dependents=[
                        Dependency(bead_id="mol-b", dependency_type="blocks"),
                        Dependency(bead_id="mol-c", dependency_type="blocks"),
                    ],
                ),
            }
        )
        with pytest.raises(CompoundSelectionError, match="Non-linear"):
            await resolve_recovery_compound(beads, "mol-a")


# ===========================================================================
# recover_crash (integration)
# ===========================================================================


class TestRecoverCrash:
    """Integration tests for the full recover_crash workflow."""

    @pytest.mark.asyncio
    async def test_happy_path_single_molecule(self) -> None:
        """Path 12: single in-progress molecule with existing worktree."""
        mol = _bead("mol-aaa", "Test Molecule", "in_progress")
        beads = _FakeBeads(
            in_progress_list=[mol],
            show_map={"mol-aaa": mol},
        )
        git = _FakeGit(
            branch="feature/work",
            worktrees=["/repo/.choochoo/worktrees/mol-aaa"],
            branches=["choochoo/mol-aaa"],
        )

        result = await recover_crash(beads, git, repo_root=Path("/repo"))

        assert isinstance(result, RecoverySelection)
        assert result.compound.molecules == ["mol-aaa"]
        assert result.molecule_detail.bead_id == "mol-aaa"
        assert result.feature_branch == "feature/work"
        assert result.skip_claim is True
        assert len(result.orphaned_worktrees) == 1
        assert result.orphaned_worktrees[0].mol_id == "mol-aaa"

    @pytest.mark.asyncio
    async def test_skip_claim_always_true(self) -> None:
        """Recovery always skips claim — molecule is already claimed."""
        mol = _bead("mol-aaa", status="in_progress")
        beads = _FakeBeads(
            in_progress_list=[mol],
            show_map={"mol-aaa": mol},
        )
        git = _FakeGit(
            branch="main",
            worktrees=["/repo/.choochoo/worktrees/mol-aaa"],
            branches=["choochoo/mol-aaa"],
        )

        result = await recover_crash(beads, git, repo_root=Path("/repo"))
        assert result.skip_claim is True

    @pytest.mark.asyncio
    async def test_detached_head_raises(self) -> None:
        """Detached HEAD raises CompoundSelectionError."""
        beads = _FakeBeads()
        git = _FakeGit(branch="HEAD")

        with pytest.raises(CompoundSelectionError, match="HEAD is detached"):
            await recover_crash(beads, git, repo_root=Path("/repo"))

    @pytest.mark.asyncio
    async def test_no_recoverable_molecules(self) -> None:
        """No in-progress molecules raises NoWorkAvailableError."""
        beads = _FakeBeads(in_progress_list=[])
        git = _FakeGit(branch="main")

        with pytest.raises(NoWorkAvailableError, match="No in-progress"):
            await recover_crash(beads, git, repo_root=Path("/repo"))

    @pytest.mark.asyncio
    async def test_explicit_mol_id(self) -> None:
        """Explicit mol_id bypasses auto-selection."""
        detail = _bead("mol-explicit", "Explicit", "in_progress")
        beads = _FakeBeads(show_map={"mol-explicit": detail})
        git = _FakeGit(
            branch="feature/recover",
            worktrees=[],
            branches=[],
        )

        result = await recover_crash(
            beads, git, repo_root=Path("/repo"), mol_id="mol-explicit"
        )

        assert result.molecule_detail.bead_id == "mol-explicit"
        assert result.skip_claim is True
        assert result.orphaned_worktrees == []

    @pytest.mark.asyncio
    async def test_compound_follows_blocks_chain(self) -> None:
        """Recovery resolves the blocks chain from the in-progress molecule."""
        mol_a = BeadDetail(
            bead_id="mol-a",
            title="A",
            status="in_progress",
            dependents=[Dependency(bead_id="mol-b", dependency_type="blocks")],
        )
        mol_b = _bead("mol-b")
        beads = _FakeBeads(
            in_progress_list=[mol_a],
            show_map={"mol-a": mol_a, "mol-b": mol_b},
        )
        git = _FakeGit(
            branch="feature/chain",
            worktrees=["/repo/.choochoo/worktrees/mol-a"],
            branches=["choochoo/mol-a"],
        )

        result = await recover_crash(beads, git, repo_root=Path("/repo"))

        assert result.compound.molecules == ["mol-a", "mol-b"]
        assert result.compound.current_molecule == "mol-a"
        assert result.compound.remaining_count == 2

    @pytest.mark.asyncio
    async def test_multiple_ambiguous_raises(self) -> None:
        """Multiple in-progress molecules with matching orphans raises ambiguity."""
        mol_a = _bead("mol-aaa", status="in_progress")
        mol_b = _bead("mol-bbb", status="in_progress")
        beads = _FakeBeads(in_progress_list=[mol_a, mol_b])
        git = _FakeGit(
            branch="main",
            worktrees=[
                "/repo/.choochoo/worktrees/mol-aaa",
                "/repo/.choochoo/worktrees/mol-bbb",
            ],
            branches=["choochoo/mol-aaa", "choochoo/mol-bbb"],
        )

        with pytest.raises(CompoundSelectionError, match="Multiple in-progress"):
            await recover_crash(beads, git, repo_root=Path("/repo"))

    @pytest.mark.asyncio
    async def test_multiple_resolved_by_explicit_mol_id(self) -> None:
        """Ambiguity resolved by providing explicit mol_id."""
        mol_a = _bead("mol-aaa", "A", "in_progress")
        mol_b = _bead("mol-bbb", "B", "in_progress")
        beads = _FakeBeads(
            in_progress_list=[mol_a, mol_b],
            show_map={"mol-aaa": mol_a},
        )
        git = _FakeGit(
            branch="main",
            worktrees=[
                "/repo/.choochoo/worktrees/mol-aaa",
                "/repo/.choochoo/worktrees/mol-bbb",
            ],
            branches=["choochoo/mol-aaa", "choochoo/mol-bbb"],
        )

        result = await recover_crash(
            beads, git, repo_root=Path("/repo"), mol_id="mol-aaa"
        )
        assert result.molecule_detail.bead_id == "mol-aaa"

    @pytest.mark.asyncio
    async def test_no_orphaned_worktrees_still_recovers(self) -> None:
        """Recovery works even without orphaned worktrees."""
        mol = _bead("mol-aaa", status="in_progress")
        beads = _FakeBeads(
            in_progress_list=[mol],
            show_map={"mol-aaa": mol},
        )
        git = _FakeGit(
            branch="main",
            worktrees=[],
            branches=[],
        )

        result = await recover_crash(beads, git, repo_root=Path("/repo"))
        assert result.molecule_detail.bead_id == "mol-aaa"
        assert result.orphaned_worktrees == []

    @pytest.mark.asyncio
    async def test_orphaned_worktrees_populated(self) -> None:
        """Result includes detected orphaned worktrees for caller inspection."""
        mol = _bead("mol-aaa", status="in_progress")
        beads = _FakeBeads(
            in_progress_list=[mol],
            show_map={"mol-aaa": mol},
        )
        git = _FakeGit(
            branch="main",
            worktrees=["/repo/.choochoo/worktrees/mol-aaa"],
            branches=["choochoo/mol-aaa"],
        )

        result = await recover_crash(beads, git, repo_root=Path("/repo"))
        assert len(result.orphaned_worktrees) == 1
        assert result.orphaned_worktrees[0].branch == "choochoo/mol-aaa"


# ===========================================================================
# RecoverySelection dataclass
# ===========================================================================


class TestRecoverySelection:
    """Tests for the RecoverySelection dataclass."""

    def test_is_frozen(self) -> None:
        sel = RecoverySelection(
            compound=Compound(molecules=["m1"]),
            molecule_detail=_bead("m1"),
            feature_branch="main",
            skip_claim=True,
            orphaned_worktrees=[],
        )
        with pytest.raises(AttributeError):
            sel.skip_claim = False  # type: ignore[misc]

    def test_fields(self) -> None:
        compound = Compound(molecules=["m1"])
        detail = _bead("m1", "Title")
        orphans = [
            OrphanedWorktree(
                branch="choochoo/m1",
                mol_id="m1",
                worktree_path=Path("/repo/.choochoo/worktrees/m1"),
            )
        ]
        sel = RecoverySelection(
            compound=compound,
            molecule_detail=detail,
            feature_branch="feat/branch",
            skip_claim=True,
            orphaned_worktrees=orphans,
        )
        assert sel.compound is compound
        assert sel.molecule_detail is detail
        assert sel.feature_branch == "feat/branch"
        assert sel.skip_claim is True
        assert sel.orphaned_worktrees is orphans


# ===========================================================================
# OrphanedWorktree dataclass
# ===========================================================================


class TestOrphanedWorktree:
    """Tests for the OrphanedWorktree dataclass."""

    def test_is_frozen(self) -> None:
        o = OrphanedWorktree(
            branch="choochoo/m1",
            mol_id="m1",
            worktree_path=Path("/repo/.choochoo/worktrees/m1"),
        )
        with pytest.raises(AttributeError):
            o.mol_id = "other"  # type: ignore[misc]

    def test_fields(self) -> None:
        o = OrphanedWorktree(
            branch="choochoo/mol-xyz",
            mol_id="mol-xyz",
            worktree_path=Path("/tmp/worktrees/mol-xyz"),
        )
        assert o.branch == "choochoo/mol-xyz"
        assert o.mol_id == "mol-xyz"
        assert o.worktree_path == Path("/tmp/worktrees/mol-xyz")


# ===========================================================================
# Re-export from __init__
# ===========================================================================


class TestReExport:
    """Tests that recovery functions are re-exported from features __init__."""

    def test_recover_crash_exported(self) -> None:
        from choochoo.application.features import recover_crash as rc

        assert callable(rc)

    def test_detect_orphaned_worktrees_exported(self) -> None:
        from choochoo.application.features import detect_orphaned_worktrees as dow

        assert callable(dow)

    def test_reconstruct_compound_exported(self) -> None:
        from choochoo.application.features import reconstruct_compound as rc

        assert callable(rc)

    def test_resolve_recovery_compound_exported(self) -> None:
        from choochoo.application.features import resolve_recovery_compound as rrc

        assert callable(rrc)

    def test_orphaned_worktree_exported(self) -> None:
        from choochoo.application.features import OrphanedWorktree as OW

        assert OW is not None

    def test_recovery_selection_exported(self) -> None:
        from choochoo.application.features import RecoverySelection as RS

        assert RS is not None
