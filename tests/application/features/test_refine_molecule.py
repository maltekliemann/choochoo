"""Tests for RefineMolecule — merge gate, bead closure, and worktree cleanup."""

from __future__ import annotations

from pathlib import Path

import pytest

from choochoo.application.features.refine_molecule import refine_molecule
from choochoo.domain.agent_session import TokenUsage
from choochoo.domain.bead_detail import BeadDetail
from choochoo.domain.exit_diagnosis import ExitDiagnosis
from choochoo.domain.inspector_result import InspectorResult
from choochoo.domain.molecule import Molecule
from choochoo.domain.refinery_result import (
    MergeConflict,
    Merged,
    RebaseConflict,
    RefineryResult,
)
from choochoo.domain.status import Status
from choochoo.exceptions import MergeConflictError, RebaseConflictError

# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class _FakeGit:
    """Fake GitProtocol for testing refinery operations."""

    def __init__(
        self,
        *,
        merge_conflict: bool = False,
        rebase_conflict: bool = False,
        head_sha: str = "abc123def456",
    ) -> None:
        self._merge_conflict = merge_conflict
        self._rebase_conflict = rebase_conflict
        self._head_sha = head_sha
        self.merged_branches: list[str] = []
        self.deleted_branches: list[str] = []
        self.rebased_branches: list[tuple[str, Path]] = []

    def try_trivial_rebase(self, branch: str, worktree_path: Path) -> None:
        if self._rebase_conflict:
            raise RebaseConflictError("git rebase: conflict in src/main.py")
        self.rebased_branches.append((branch, worktree_path))

    def merge_ff_only(self, branch: str) -> None:
        if self._merge_conflict:
            raise MergeConflictError(
                f"git merge --ff-only {branch}: not possible to fast-forward"
            )
        self.merged_branches.append(branch)

    def delete_branch(self, branch: str) -> None:
        self.deleted_branches.append(branch)

    def list_worktrees(self) -> list[str]:
        return []

    def list_branches(self, pattern: str) -> list[str]:
        return []

    def get_current_branch(self) -> str:
        return "main"

    def worktree_exists(self, path: Path) -> bool:
        return False

    def worktree_is_healthy(self, path: Path) -> bool:
        return (path / ".git").exists()

    def prune_worktrees(self) -> None:
        pass

    def force_remove_worktree(self, path: Path) -> None:
        pass

    def get_head_sha(self) -> str:
        return self._head_sha


class _FakeBeads:
    """Fake BeadsProtocol for testing bead closure."""

    def __init__(self, *, remove_worktree_error: bool = False) -> None:
        self.closed: list[tuple[str, str]] = []
        self.status_updates: list[tuple[str, Status]] = []
        self.comments: list[tuple[str, str]] = []
        self.removed_worktrees: list[Path] = []
        self._remove_worktree_error = remove_worktree_error

    async def ready_unassigned(self, limit: int | None = None) -> list[BeadDetail]:
        return []

    async def show(self, bead_id: str) -> BeadDetail:
        return BeadDetail(bead_id=bead_id, title="", status="open")

    async def claim(self, bead_id: str) -> None:
        pass

    async def update_status(self, bead_id: str, status: Status) -> None:
        self.status_updates.append((bead_id, status))

    async def close(self, bead_id: str, reason: str) -> None:
        self.closed.append((bead_id, reason))

    async def ready_mol(self, mol_id: str) -> list[BeadDetail]:
        return []

    async def comment(self, bead_id: str, text: str) -> None:
        self.comments.append((bead_id, text))

    async def delete(self, bead_id: str) -> None:
        pass

    async def dep_add(self, source: str, target: str, dep_type: str) -> None:
        pass

    async def find_in_progress_molecules(self) -> list[BeadDetail]:
        return []

    async def create_worktree(self, branch: str, path: Path) -> None:
        pass

    async def remove_worktree(self, path: Path) -> None:
        if self._remove_worktree_error:
            from choochoo.exceptions import BeadsError

            raise BeadsError(f"bd worktree remove {path}: untracked files in worktree")
        self.removed_worktrees.append(path)

    async def get_molecule_with_steps(self, mol_root_id: str) -> Molecule:
        return Molecule(root_id=mol_root_id, title="", status=Status.OPEN, steps=[])


class _FakeOutput:
    """Fake OutputFormatterProtocol for tracking callback invocations."""

    def __init__(self) -> None:
        self.refinery_results: list[RefineryResult] = []
        self.molecules_closed: list[tuple[str, str]] = []
        self.worktrees_removed: list[Path] = []
        self.worktrees_preserved: list[Path] = []
        self.worktree_cleanup_failures: list[tuple[Path, str, str]] = []

    def on_banner(self, log_dir: Path) -> None:
        pass

    def on_compound_molecule_loaded(self, index: int, mol_id: str, title: str) -> None:
        pass

    def on_compound_start(
        self, molecules: list[str], total_steps: int, log_dir: Path
    ) -> None:
        pass

    def on_molecule_start(
        self,
        index: int,
        total: int,
        mol_id: str,
        title: str,
        step_count: int,
        description: str = "",
    ) -> None:
        pass

    def on_worktree_created(self, path: Path, branch: str) -> None:
        pass

    def on_agent_started(self, pid: int, log_path: Path) -> None:
        pass

    def on_text_event(self, text: str) -> None:
        pass

    def on_thinking_event(self, text: str) -> None:
        pass

    def on_tool_use(self, tool_name: str, tool_input: str) -> None:
        pass

    def on_tool_result(self, output: str, is_error: bool) -> None:
        pass

    def on_agent_exited(
        self,
        duration: float,
        exit_code: int | None,
        steps_closed: int,
        steps_total: int,
        token_usage: TokenUsage,
        error: str = "",
    ) -> None:
        pass

    def on_agent_retry(
        self, retry_num: int, max_retries: int, pid: int, log_path: Path
    ) -> None:
        pass

    def on_handoff(
        self,
        duration: float,
        steps_closed: int,
        steps_remaining: int,
        token_usage: TokenUsage,
    ) -> None:
        pass

    def on_inspector_result(self, result: InspectorResult) -> None:
        pass

    def on_block_vote(self, vote_count: int, threshold: int) -> None:
        pass

    def on_refinery_result(self, result: RefineryResult) -> None:
        self.refinery_results.append(result)

    def on_molecule_closed(self, mol_id: str, reason: str) -> None:
        self.molecules_closed.append((mol_id, reason))

    def on_worktree_removed(self, path: Path) -> None:
        self.worktrees_removed.append(path)

    def on_worktree_preserved(self, path: Path) -> None:
        self.worktrees_preserved.append(path)

    def on_worktree_cleanup_failed(self, path: Path, branch: str, error: str) -> None:
        self.worktree_cleanup_failures.append((path, branch, error))

    def on_exit_diagnosis(self, diagnosis: ExitDiagnosis, detail: str) -> None:
        pass

    def on_molecule_end(
        self, mol_id: str, status: str, duration: float, reason: str = ""
    ) -> None:
        pass

    def on_cleanup(self, tombstoned_count: int) -> None:
        pass

    def on_compound_summary(
        self,
        statuses: dict[str, str],
        total_duration: float,
        total_tokens: TokenUsage,
        total_cost: float,
    ) -> None:
        pass


# ===========================================================================
# refine_molecule — success path (ff-only merge succeeds)
# ===========================================================================


class TestRefineMoleculeSuccess:
    """Tests for refine_molecule when the merge succeeds."""

    @pytest.mark.asyncio
    async def test_returns_merged_result(self) -> None:
        git = _FakeGit(head_sha="deadbeef123")
        beads = _FakeBeads()
        output = _FakeOutput()

        result = await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
        )

        assert isinstance(result, Merged)
        assert result.commit_sha == "deadbeef123"

    @pytest.mark.asyncio
    async def test_merges_worktree_branch(self) -> None:
        git = _FakeGit()
        beads = _FakeBeads()
        output = _FakeOutput()

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
        )

        assert git.merged_branches == ["choochoo/mol-1"]

    @pytest.mark.asyncio
    async def test_closes_molecule_root_bead(self) -> None:
        git = _FakeGit()
        beads = _FakeBeads()
        output = _FakeOutput()

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-abc",
            worktree_branch="choochoo/mol-abc",
            worktree_path=Path("/tmp/worktrees/mol-abc"),
        )

        assert len(beads.closed) == 1
        assert beads.closed[0] == ("mol-abc", "merged")

    @pytest.mark.asyncio
    async def test_removes_worktree(self) -> None:
        git = _FakeGit()
        beads = _FakeBeads()
        output = _FakeOutput()
        wt_path = Path("/tmp/worktrees/mol-1")

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=wt_path,
        )

        assert beads.removed_worktrees == [wt_path]

    @pytest.mark.asyncio
    async def test_deletes_branch(self) -> None:
        git = _FakeGit()
        beads = _FakeBeads()
        output = _FakeOutput()

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
        )

        assert git.deleted_branches == ["choochoo/mol-1"]

    @pytest.mark.asyncio
    async def test_output_callbacks_on_success(self) -> None:
        git = _FakeGit(head_sha="sha123")
        beads = _FakeBeads()
        output = _FakeOutput()
        wt_path = Path("/tmp/worktrees/mol-1")

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=wt_path,
        )

        # on_refinery_result called with Merged
        assert len(output.refinery_results) == 1
        assert isinstance(output.refinery_results[0], Merged)
        assert output.refinery_results[0].commit_sha == "sha123"

        # on_molecule_closed called
        assert output.molecules_closed == [("mol-1", "merged")]

        # on_worktree_removed called
        assert output.worktrees_removed == [wt_path]

        # on_worktree_preserved NOT called
        assert output.worktrees_preserved == []


# ===========================================================================
# refine_molecule — conflict path (non-ff merge)
# ===========================================================================


class TestRefineMoleculeConflict:
    """Tests for refine_molecule when the merge fails (non-ff)."""

    @pytest.mark.asyncio
    async def test_returns_merge_conflict_result(self) -> None:
        git = _FakeGit(merge_conflict=True)
        beads = _FakeBeads()
        output = _FakeOutput()

        result = await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
        )

        assert isinstance(result, MergeConflict)
        assert "not possible to fast-forward" in result.error

    @pytest.mark.asyncio
    async def test_does_not_close_molecule_root(self) -> None:
        git = _FakeGit(merge_conflict=True)
        beads = _FakeBeads()
        output = _FakeOutput()

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
        )

        assert len(beads.closed) == 0

    @pytest.mark.asyncio
    async def test_preserves_worktree(self) -> None:
        git = _FakeGit(merge_conflict=True)
        beads = _FakeBeads()
        output = _FakeOutput()
        wt_path = Path("/tmp/worktrees/mol-1")

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=wt_path,
        )

        # Worktree NOT removed
        assert beads.removed_worktrees == []
        # Branch NOT deleted
        assert git.deleted_branches == []

    @pytest.mark.asyncio
    async def test_output_callbacks_on_conflict(self) -> None:
        git = _FakeGit(merge_conflict=True)
        beads = _FakeBeads()
        output = _FakeOutput()
        wt_path = Path("/tmp/worktrees/mol-1")

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=wt_path,
        )

        # on_refinery_result called with MergeConflict
        assert len(output.refinery_results) == 1
        assert isinstance(output.refinery_results[0], MergeConflict)

        # on_worktree_preserved called
        assert output.worktrees_preserved == [wt_path]

        # on_molecule_closed NOT called
        assert output.molecules_closed == []

        # on_worktree_removed NOT called
        assert output.worktrees_removed == []

    @pytest.mark.asyncio
    async def test_molecule_stays_in_progress(self) -> None:
        """On conflict, the molecule root is NOT closed — stays in_progress."""
        git = _FakeGit(merge_conflict=True)
        beads = _FakeBeads()
        output = _FakeOutput()

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
        )

        # No status updates, no closures
        assert len(beads.closed) == 0
        assert len(beads.status_updates) == 0


# ===========================================================================
# refine_molecule — --keep-worktrees flag
# ===========================================================================


class TestRefineMoleculeKeepWorktrees:
    """Tests for the --keep-worktrees flag."""

    @pytest.mark.asyncio
    async def test_skips_worktree_removal_on_success(self) -> None:
        git = _FakeGit()
        beads = _FakeBeads()
        output = _FakeOutput()

        result = await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
            keep_worktrees=True,
        )

        assert isinstance(result, Merged)
        # Worktree NOT removed
        assert beads.removed_worktrees == []
        # Branch NOT deleted
        assert git.deleted_branches == []

    @pytest.mark.asyncio
    async def test_still_closes_bead_on_success(self) -> None:
        git = _FakeGit()
        beads = _FakeBeads()
        output = _FakeOutput()

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
            keep_worktrees=True,
        )

        # Bead still closed
        assert beads.closed == [("mol-1", "merged")]

    @pytest.mark.asyncio
    async def test_output_callbacks_with_keep_worktrees(self) -> None:
        git = _FakeGit()
        beads = _FakeBeads()
        output = _FakeOutput()

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
            keep_worktrees=True,
        )

        # on_worktree_removed NOT called
        assert output.worktrees_removed == []
        # on_worktree_preserved NOT called (only on failure)
        assert output.worktrees_preserved == []
        # on_molecule_closed still called
        assert output.molecules_closed == [("mol-1", "merged")]


# ===========================================================================
# refine_molecule — --never-keep-worktrees flag
# ===========================================================================


class TestRefineMoleculeNeverKeepWorktrees:
    """Tests for the --never-keep-worktrees flag."""

    @pytest.mark.asyncio
    async def test_removes_worktree_even_on_conflict(self) -> None:
        git = _FakeGit(merge_conflict=True)
        beads = _FakeBeads()
        output = _FakeOutput()
        wt_path = Path("/tmp/worktrees/mol-1")

        result = await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=wt_path,
            never_keep_worktrees=True,
        )

        assert isinstance(result, MergeConflict)
        # Worktree removed even on failure
        assert beads.removed_worktrees == [wt_path]

    @pytest.mark.asyncio
    async def test_deletes_branch_on_conflict(self) -> None:
        git = _FakeGit(merge_conflict=True)
        beads = _FakeBeads()
        output = _FakeOutput()

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
            never_keep_worktrees=True,
        )

        # Branch deleted even on failure
        assert git.deleted_branches == ["choochoo/mol-1"]

    @pytest.mark.asyncio
    async def test_output_callbacks_on_conflict_with_never_keep(self) -> None:
        git = _FakeGit(merge_conflict=True)
        beads = _FakeBeads()
        output = _FakeOutput()
        wt_path = Path("/tmp/worktrees/mol-1")

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=wt_path,
            never_keep_worktrees=True,
        )

        # on_worktree_removed called (not preserved)
        assert output.worktrees_removed == [wt_path]
        assert output.worktrees_preserved == []

    @pytest.mark.asyncio
    async def test_still_does_not_close_bead_on_conflict(self) -> None:
        git = _FakeGit(merge_conflict=True)
        beads = _FakeBeads()
        output = _FakeOutput()

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
            never_keep_worktrees=True,
        )

        # Bead NOT closed on conflict, even with never_keep
        assert len(beads.closed) == 0

    @pytest.mark.asyncio
    async def test_normal_cleanup_on_success(self) -> None:
        """--never-keep-worktrees doesn't change success path."""
        git = _FakeGit()
        beads = _FakeBeads()
        output = _FakeOutput()
        wt_path = Path("/tmp/worktrees/mol-1")

        result = await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=wt_path,
            never_keep_worktrees=True,
        )

        assert isinstance(result, Merged)
        assert beads.removed_worktrees == [wt_path]
        assert git.deleted_branches == ["choochoo/mol-1"]
        assert beads.closed == [("mol-1", "merged")]


# ===========================================================================
# refine_molecule — commit SHA propagation
# ===========================================================================


class TestRefineMoleculeCommitSha:
    """Tests that the commit SHA is correctly captured after merge."""

    @pytest.mark.asyncio
    async def test_commit_sha_from_head_after_merge(self) -> None:
        git = _FakeGit(head_sha="9f86d081884c7d659a2feaa0c55ad015a3bf4f1b")
        beads = _FakeBeads()
        output = _FakeOutput()

        result = await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
        )

        assert isinstance(result, Merged)
        assert result.commit_sha == "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b"


# ===========================================================================
# refine_molecule — default flag values
# ===========================================================================


class TestRefineMoleculeDefaults:
    """Tests for default parameter values."""

    @pytest.mark.asyncio
    async def test_keep_worktrees_defaults_to_false(self) -> None:
        git = _FakeGit()
        beads = _FakeBeads()
        output = _FakeOutput()
        wt_path = Path("/tmp/worktrees/mol-1")

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=wt_path,
        )

        # Default: cleanup happens
        assert beads.removed_worktrees == [wt_path]
        assert git.deleted_branches == ["choochoo/mol-1"]

    @pytest.mark.asyncio
    async def test_never_keep_worktrees_defaults_to_false(self) -> None:
        git = _FakeGit(merge_conflict=True)
        beads = _FakeBeads()
        output = _FakeOutput()
        wt_path = Path("/tmp/worktrees/mol-1")

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=wt_path,
        )

        # Default: worktree preserved on conflict
        assert beads.removed_worktrees == []
        assert output.worktrees_preserved == [wt_path]


# ===========================================================================
# Re-export from __init__
# ===========================================================================


# ===========================================================================
# refine_molecule — dirty worktree cleanup (regression)
# ===========================================================================


class TestRefineMoleculeDirtyWorktree:
    """Regression: worktree removal failure must not crash the run.

    When the merge succeeds but ``git worktree remove`` fails (e.g.
    untracked files left by the agent), the run must continue.  The
    merge and bead closure already succeeded — only the cleanup failed.
    """

    @pytest.mark.asyncio
    async def test_returns_merged_despite_dirty_worktree(self) -> None:
        git = _FakeGit()
        beads = _FakeBeads(remove_worktree_error=True)
        output = _FakeOutput()

        result = await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
        )

        assert isinstance(result, Merged)

    @pytest.mark.asyncio
    async def test_bead_still_closed(self) -> None:
        git = _FakeGit()
        beads = _FakeBeads(remove_worktree_error=True)
        output = _FakeOutput()

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
        )

        assert beads.closed == [("mol-1", "merged")]

    @pytest.mark.asyncio
    async def test_cleanup_failed_callback(self) -> None:
        git = _FakeGit()
        beads = _FakeBeads(remove_worktree_error=True)
        output = _FakeOutput()
        wt_path = Path("/tmp/worktrees/mol-1")

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=wt_path,
        )

        assert len(output.worktree_cleanup_failures) == 1
        path, branch, error = output.worktree_cleanup_failures[0]
        assert path == wt_path
        assert branch == "choochoo/mol-1"
        assert "untracked" in error

    @pytest.mark.asyncio
    async def test_branch_not_deleted(self) -> None:
        """Branch is not deleted when worktree removal fails."""
        git = _FakeGit()
        beads = _FakeBeads(remove_worktree_error=True)
        output = _FakeOutput()

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
        )

        assert git.deleted_branches == []

    @pytest.mark.asyncio
    async def test_worktree_not_in_removed_list(self) -> None:
        git = _FakeGit()
        beads = _FakeBeads(remove_worktree_error=True)
        output = _FakeOutput()

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
        )

        assert output.worktrees_removed == []


# ===========================================================================
# refine_molecule — trivial rebase (success path)
# ===========================================================================


class TestRefineMoleculeRebase:
    """Tests that trivial rebase runs before the ff-only merge."""

    @pytest.mark.asyncio
    async def test_rebase_called_before_merge(self) -> None:
        git = _FakeGit()
        beads = _FakeBeads()
        output = _FakeOutput()

        result = await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
        )

        assert isinstance(result, Merged)
        assert git.rebased_branches == [
            ("choochoo/mol-1", Path("/tmp/worktrees/mol-1"))
        ]
        assert git.merged_branches == ["choochoo/mol-1"]


# ===========================================================================
# refine_molecule — rebase conflict path
# ===========================================================================


class TestRefineMoleculeRebaseConflict:
    """Tests for refine_molecule when the trivial rebase has conflicts."""

    @pytest.mark.asyncio
    async def test_returns_rebase_conflict_result(self) -> None:
        git = _FakeGit(rebase_conflict=True)
        beads = _FakeBeads()
        output = _FakeOutput()

        result = await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
        )

        assert isinstance(result, RebaseConflict)
        assert "conflict" in result.error

    @pytest.mark.asyncio
    async def test_does_not_attempt_merge(self) -> None:
        git = _FakeGit(rebase_conflict=True)
        beads = _FakeBeads()
        output = _FakeOutput()

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
        )

        assert git.merged_branches == []

    @pytest.mark.asyncio
    async def test_does_not_close_molecule_root(self) -> None:
        git = _FakeGit(rebase_conflict=True)
        beads = _FakeBeads()
        output = _FakeOutput()

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=Path("/tmp/worktrees/mol-1"),
        )

        assert len(beads.closed) == 0

    @pytest.mark.asyncio
    async def test_preserves_worktree(self) -> None:
        git = _FakeGit(rebase_conflict=True)
        beads = _FakeBeads()
        output = _FakeOutput()
        wt_path = Path("/tmp/worktrees/mol-1")

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=wt_path,
        )

        assert beads.removed_worktrees == []
        assert git.deleted_branches == []

    @pytest.mark.asyncio
    async def test_output_callbacks_on_rebase_conflict(self) -> None:
        git = _FakeGit(rebase_conflict=True)
        beads = _FakeBeads()
        output = _FakeOutput()
        wt_path = Path("/tmp/worktrees/mol-1")

        await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=wt_path,
        )

        assert len(output.refinery_results) == 1
        assert isinstance(output.refinery_results[0], RebaseConflict)
        assert output.worktrees_preserved == [wt_path]
        assert output.molecules_closed == []
        assert output.worktrees_removed == []

    @pytest.mark.asyncio
    async def test_never_keep_worktrees_removes_on_rebase_conflict(self) -> None:
        git = _FakeGit(rebase_conflict=True)
        beads = _FakeBeads()
        output = _FakeOutput()
        wt_path = Path("/tmp/worktrees/mol-1")

        result = await refine_molecule(
            git=git,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_branch="choochoo/mol-1",
            worktree_path=wt_path,
            never_keep_worktrees=True,
        )

        assert isinstance(result, RebaseConflict)
        assert beads.removed_worktrees == [wt_path]
        assert git.deleted_branches == ["choochoo/mol-1"]


class TestReExport:
    """Tests that refine_molecule is re-exported from features __init__."""

    def test_refine_molecule_exported(self) -> None:
        from choochoo.application.features import refine_molecule as rm

        assert callable(rm)
