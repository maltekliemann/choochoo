"""Tests for CleanupCompound — orphan PID kill, tombstoning, worktree retention."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from choochoo.application.features.cleanup_compound import (
    cleanup_compound,
    kill_orphan_pids,
    tombstone_compound,
    tombstone_molecule,
)
from choochoo.domain.agent_session import TokenUsage
from choochoo.domain.bead_detail import BeadDetail
from choochoo.domain.exit_diagnosis import ExitDiagnosis
from choochoo.domain.inspector_result import InspectorResult
from choochoo.domain.molecule import Molecule
from choochoo.domain.refinery_result import RefineryResult
from choochoo.domain.status import Status
from choochoo.domain.step import Step

# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class _FakeBeads:
    """Fake BeadsProtocol for testing cleanup operations."""

    def __init__(
        self,
        *,
        molecules: dict[str, Molecule] | None = None,
    ) -> None:
        self._molecules = molecules or {}
        self.deleted: list[str] = []
        self.closed: list[tuple[str, str]] = []
        self.status_updates: list[tuple[str, Status]] = []
        self.comments: list[tuple[str, str]] = []
        self.removed_worktrees: list[Path] = []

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
        self.deleted.append(bead_id)

    async def dep_add(self, source: str, target: str, dep_type: str) -> None:
        pass

    async def find_in_progress_molecules(self) -> list[BeadDetail]:
        return []

    async def create_worktree(self, branch: str, path: Path) -> None:
        pass

    async def remove_worktree(self, path: Path) -> None:
        self.removed_worktrees.append(path)

    async def get_molecule_with_steps(self, mol_root_id: str) -> Molecule:
        return self._molecules[mol_root_id]


class _FakeGit:
    """Fake GitProtocol for testing worktree/branch cleanup."""

    def __init__(self) -> None:
        self.deleted_branches: list[str] = []

    def try_trivial_rebase(self, branch: str, worktree_path: Path) -> None:
        pass

    def merge_ff_only(self, branch: str) -> None:
        pass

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
        return "abc123"


class _FakeOutput:
    """Fake OutputFormatterProtocol for tracking callback invocations."""

    def __init__(self) -> None:
        self.cleanup_counts: list[int] = []
        self.worktrees_removed: list[Path] = []
        self.worktrees_preserved: list[Path] = []
        self.molecules_closed: list[tuple[str, str]] = []
        self.refinery_results: list[RefineryResult] = []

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
        pass

    def on_exit_diagnosis(self, diagnosis: ExitDiagnosis, detail: str) -> None:
        pass

    def on_molecule_end(
        self, mol_id: str, status: str, duration: float, reason: str = ""
    ) -> None:
        pass

    def on_cleanup(self, tombstoned_count: int) -> None:
        self.cleanup_counts.append(tombstoned_count)

    def on_compound_summary(
        self,
        statuses: dict[str, str],
        total_duration: float,
        total_tokens: TokenUsage,
        total_cost: float,
    ) -> None:
        pass


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_molecule(
    mol_id: str,
    steps: list[Step] | None = None,
    status: Status = Status.IN_PROGRESS,
) -> Molecule:
    return Molecule(
        root_id=mol_id,
        title=f"Title for {mol_id}",
        status=status,
        steps=steps or [],
    )


def _make_step(step_id: str, status: Status = Status.CLOSED) -> Step:
    return Step(step_id=step_id, title=f"Step {step_id}", status=status)


# ===========================================================================
# kill_orphan_pids — orphan process cleanup
# ===========================================================================


class TestKillOrphanPids:
    """Tests for killing orphaned agent subprocesses."""

    @pytest.mark.asyncio
    async def test_empty_pids_is_noop(self) -> None:
        """No PIDs → no signals sent."""
        with patch(
            "choochoo.application.features.cleanup_compound.os.kill"
        ) as mock_kill:
            await kill_orphan_pids(set(), grace=0.01)
            mock_kill.assert_not_called()

    @pytest.mark.asyncio
    async def test_sends_sigterm_to_all_pids(self) -> None:
        """All tracked PIDs receive SIGTERM."""
        import signal as sig

        kills: list[tuple[int, int]] = []

        def fake_kill(pid: int, signum: int) -> None:
            kills.append((pid, signum))
            # SIGTERM succeeds, then raise ProcessLookupError on SIGKILL
            # (process exited during grace)
            if signum == sig.SIGKILL:
                raise ProcessLookupError("no such process")

        with patch(
            "choochoo.application.features.cleanup_compound.os.kill",
            side_effect=fake_kill,
        ):
            await kill_orphan_pids({100, 200}, grace=0.01)

        sigterm_pids = {pid for pid, s in kills if s == sig.SIGTERM}
        assert sigterm_pids == {100, 200}

    @pytest.mark.asyncio
    async def test_sigkill_after_grace_period(self) -> None:
        """PIDs still alive after grace period get SIGKILL."""
        import signal as sig

        kills: list[tuple[int, int]] = []

        def fake_kill(pid: int, signum: int) -> None:
            kills.append((pid, signum))

        with patch(
            "choochoo.application.features.cleanup_compound.os.kill",
            side_effect=fake_kill,
        ):
            await kill_orphan_pids({42}, grace=0.01)

        # Should have SIGTERM then SIGKILL
        assert (42, sig.SIGTERM) in kills
        assert (42, sig.SIGKILL) in kills

    @pytest.mark.asyncio
    async def test_handles_stale_pid_on_sigterm(self) -> None:
        """ProcessLookupError on SIGTERM is swallowed (stale PID)."""

        def fake_kill(pid: int, signum: int) -> None:
            raise ProcessLookupError("no such process")

        with patch(
            "choochoo.application.features.cleanup_compound.os.kill",
            side_effect=fake_kill,
        ):
            # Should not raise
            await kill_orphan_pids({999}, grace=0.01)

    @pytest.mark.asyncio
    async def test_handles_oserror_on_sigterm(self) -> None:
        """OSError on SIGTERM is swallowed (permission or other OS error)."""

        def fake_kill(pid: int, signum: int) -> None:
            raise OSError("operation not permitted")

        with patch(
            "choochoo.application.features.cleanup_compound.os.kill",
            side_effect=fake_kill,
        ):
            await kill_orphan_pids({999}, grace=0.01)

    @pytest.mark.asyncio
    async def test_handles_stale_pid_on_sigkill(self) -> None:
        """ProcessLookupError on SIGKILL is swallowed (died during grace)."""
        import signal as sig

        call_count = 0

        def fake_kill(pid: int, signum: int) -> None:
            nonlocal call_count
            call_count += 1
            if signum == sig.SIGKILL:
                raise ProcessLookupError("no such process")

        with patch(
            "choochoo.application.features.cleanup_compound.os.kill",
            side_effect=fake_kill,
        ):
            await kill_orphan_pids({42}, grace=0.01)

        # SIGTERM + SIGKILL attempted
        assert call_count == 2

    @pytest.mark.asyncio
    async def test_multiple_pids_mixed_results(self) -> None:
        """Some PIDs stale on SIGTERM, some survive to SIGKILL."""
        import signal as sig

        kills: list[tuple[int, int]] = []

        def fake_kill(pid: int, signum: int) -> None:
            if pid == 100 and signum == sig.SIGTERM:
                raise ProcessLookupError("no such process")
            kills.append((pid, signum))

        with patch(
            "choochoo.application.features.cleanup_compound.os.kill",
            side_effect=fake_kill,
        ):
            await kill_orphan_pids({100, 200}, grace=0.01)

        # PID 100 stale on SIGTERM → no SIGKILL
        assert (100, sig.SIGTERM) not in kills
        assert (100, sig.SIGKILL) not in kills
        # PID 200 gets both
        assert (200, sig.SIGTERM) in kills
        assert (200, sig.SIGKILL) in kills


# ===========================================================================
# tombstone_molecule — single molecule tombstoning
# ===========================================================================


class TestTombstoneMolecule:
    """Tests for tombstoning a single molecule (root + step beads)."""

    @pytest.mark.asyncio
    async def test_tombstones_root_and_steps(self) -> None:
        mol = _make_molecule(
            "mol-1",
            steps=[_make_step("step-1"), _make_step("step-2")],
        )
        beads = _FakeBeads(molecules={"mol-1": mol})

        count = await tombstone_molecule(beads=beads, mol_id="mol-1")

        assert count == 3  # 2 steps + 1 root
        assert beads.deleted == ["step-1", "step-2", "mol-1"]

    @pytest.mark.asyncio
    async def test_tombstones_root_only_when_no_steps(self) -> None:
        mol = _make_molecule("mol-1", steps=[])
        beads = _FakeBeads(molecules={"mol-1": mol})

        count = await tombstone_molecule(beads=beads, mol_id="mol-1")

        assert count == 1
        assert beads.deleted == ["mol-1"]

    @pytest.mark.asyncio
    async def test_deletes_steps_before_root(self) -> None:
        """Steps are deleted before the root bead (dependency order)."""
        mol = _make_molecule("mol-1", steps=[_make_step("s1"), _make_step("s2")])
        beads = _FakeBeads(molecules={"mol-1": mol})

        await tombstone_molecule(beads=beads, mol_id="mol-1")

        # Root is last
        assert beads.deleted[-1] == "mol-1"
        # Steps come first
        assert beads.deleted[:-1] == ["s1", "s2"]


# ===========================================================================
# tombstone_compound — multiple molecule tombstoning
# ===========================================================================


class TestTombstoneCompound:
    """Tests for tombstoning all molecules in a compound."""

    @pytest.mark.asyncio
    async def test_tombstones_all_molecules(self) -> None:
        mol1 = _make_molecule("mol-1", steps=[_make_step("s1")])
        mol2 = _make_molecule("mol-2", steps=[_make_step("s2"), _make_step("s3")])
        beads = _FakeBeads(molecules={"mol-1": mol1, "mol-2": mol2})

        count = await tombstone_compound(
            beads=beads,
            molecule_ids=["mol-1", "mol-2"],
        )

        assert count == 5  # mol1: 1+1=2, mol2: 2+1=3
        assert "mol-1" in beads.deleted
        assert "mol-2" in beads.deleted
        assert "s1" in beads.deleted
        assert "s2" in beads.deleted
        assert "s3" in beads.deleted

    @pytest.mark.asyncio
    async def test_empty_compound_returns_zero(self) -> None:
        beads = _FakeBeads()

        count = await tombstone_compound(beads=beads, molecule_ids=[])

        assert count == 0
        assert beads.deleted == []

    @pytest.mark.asyncio
    async def test_processes_molecules_in_order(self) -> None:
        mol1 = _make_molecule("mol-1", steps=[_make_step("s1")])
        mol2 = _make_molecule("mol-2", steps=[_make_step("s2")])
        beads = _FakeBeads(molecules={"mol-1": mol1, "mol-2": mol2})

        await tombstone_compound(
            beads=beads,
            molecule_ids=["mol-1", "mol-2"],
        )

        # mol-1 steps and root before mol-2
        assert beads.deleted == ["s1", "mol-1", "s2", "mol-2"]


# ===========================================================================
# cleanup_compound — full workflow (success path)
# ===========================================================================


class TestCleanupCompoundSuccess:
    """Tests for cleanup_compound when all molecules merged successfully."""

    @pytest.mark.asyncio
    async def test_tombstones_on_success(self) -> None:
        mol = _make_molecule("mol-1", steps=[_make_step("s1")])
        beads = _FakeBeads(molecules={"mol-1": mol})
        git = _FakeGit()
        output = _FakeOutput()

        count = await cleanup_compound(
            beads=beads,
            git=git,
            output=output,
            molecule_ids=["mol-1"],
            child_pids=set(),
            success=True,
        )

        assert count == 2  # 1 step + 1 root
        assert beads.deleted == ["s1", "mol-1"]

    @pytest.mark.asyncio
    async def test_calls_on_cleanup_callback(self) -> None:
        mol = _make_molecule("mol-1", steps=[_make_step("s1")])
        beads = _FakeBeads(molecules={"mol-1": mol})
        git = _FakeGit()
        output = _FakeOutput()

        await cleanup_compound(
            beads=beads,
            git=git,
            output=output,
            molecule_ids=["mol-1"],
            child_pids=set(),
            success=True,
        )

        assert output.cleanup_counts == [2]

    @pytest.mark.asyncio
    async def test_does_not_remove_worktrees_on_success(self) -> None:
        """Success path doesn't touch worktrees (refinery already cleaned them)."""
        mol = _make_molecule("mol-1", steps=[])
        beads = _FakeBeads(molecules={"mol-1": mol})
        git = _FakeGit()
        output = _FakeOutput()

        await cleanup_compound(
            beads=beads,
            git=git,
            output=output,
            molecule_ids=["mol-1"],
            child_pids=set(),
            success=True,
            worktree_paths={"mol-1": Path("/tmp/wt/mol-1")},
            worktree_branches={"mol-1": "choochoo/mol-1"},
        )

        assert beads.removed_worktrees == []
        assert git.deleted_branches == []

    @pytest.mark.asyncio
    async def test_kills_orphan_pids_on_success(self) -> None:
        """Orphan PIDs are killed even on success."""
        import signal as sig

        mol = _make_molecule("mol-1", steps=[])
        beads = _FakeBeads(molecules={"mol-1": mol})
        git = _FakeGit()
        output = _FakeOutput()
        kills: list[tuple[int, int]] = []

        def fake_kill(pid: int, signum: int) -> None:
            kills.append((pid, signum))
            if signum == sig.SIGKILL:
                raise ProcessLookupError()

        with patch(
            "choochoo.application.features.cleanup_compound.os.kill",
            side_effect=fake_kill,
        ):
            await cleanup_compound(
                beads=beads,
                git=git,
                output=output,
                molecule_ids=["mol-1"],
                child_pids={42},
                success=True,
            )

        sigterm_pids = {pid for pid, s in kills if s == sig.SIGTERM}
        assert 42 in sigterm_pids

    @pytest.mark.asyncio
    async def test_multiple_molecules_tombstoned(self) -> None:
        mol1 = _make_molecule("mol-1", steps=[_make_step("s1")])
        mol2 = _make_molecule("mol-2", steps=[_make_step("s2")])
        beads = _FakeBeads(molecules={"mol-1": mol1, "mol-2": mol2})
        git = _FakeGit()
        output = _FakeOutput()

        count = await cleanup_compound(
            beads=beads,
            git=git,
            output=output,
            molecule_ids=["mol-1", "mol-2"],
            child_pids=set(),
            success=True,
        )

        assert count == 4  # 2 steps + 2 roots
        assert output.cleanup_counts == [4]


# ===========================================================================
# cleanup_compound — failure path (at least one molecule not merged)
# ===========================================================================


class TestCleanupCompoundFailure:
    """Tests for cleanup_compound when not all molecules merged."""

    @pytest.mark.asyncio
    async def test_no_tombstoning_on_failure(self) -> None:
        beads = _FakeBeads()
        git = _FakeGit()
        output = _FakeOutput()

        count = await cleanup_compound(
            beads=beads,
            git=git,
            output=output,
            molecule_ids=["mol-1"],
            child_pids=set(),
            success=False,
        )

        assert count == 0
        assert beads.deleted == []

    @pytest.mark.asyncio
    async def test_on_cleanup_called_with_zero(self) -> None:
        beads = _FakeBeads()
        git = _FakeGit()
        output = _FakeOutput()

        await cleanup_compound(
            beads=beads,
            git=git,
            output=output,
            molecule_ids=["mol-1"],
            child_pids=set(),
            success=False,
        )

        assert output.cleanup_counts == [0]

    @pytest.mark.asyncio
    async def test_preserves_worktrees_on_failure(self) -> None:
        """Worktrees and branches left in place on failure (default)."""
        beads = _FakeBeads()
        git = _FakeGit()
        output = _FakeOutput()

        await cleanup_compound(
            beads=beads,
            git=git,
            output=output,
            molecule_ids=["mol-1"],
            child_pids=set(),
            success=False,
            worktree_paths={"mol-1": Path("/tmp/wt/mol-1")},
            worktree_branches={"mol-1": "choochoo/mol-1"},
        )

        assert beads.removed_worktrees == []
        assert git.deleted_branches == []

    @pytest.mark.asyncio
    async def test_kills_orphan_pids_on_failure(self) -> None:
        """Orphan PIDs are killed on failure too."""
        import signal as sig

        beads = _FakeBeads()
        git = _FakeGit()
        output = _FakeOutput()
        kills: list[tuple[int, int]] = []

        def fake_kill(pid: int, signum: int) -> None:
            kills.append((pid, signum))
            if signum == sig.SIGKILL:
                raise ProcessLookupError()

        with patch(
            "choochoo.application.features.cleanup_compound.os.kill",
            side_effect=fake_kill,
        ):
            await cleanup_compound(
                beads=beads,
                git=git,
                output=output,
                molecule_ids=["mol-1"],
                child_pids={99},
                success=False,
            )

        sigterm_pids = {pid for pid, s in kills if s == sig.SIGTERM}
        assert 99 in sigterm_pids

    @pytest.mark.asyncio
    async def test_no_status_updates_on_failure(self) -> None:
        """Molecule root stays in_progress — no status changes."""
        beads = _FakeBeads()
        git = _FakeGit()
        output = _FakeOutput()

        await cleanup_compound(
            beads=beads,
            git=git,
            output=output,
            molecule_ids=["mol-1"],
            child_pids=set(),
            success=False,
        )

        assert beads.status_updates == []
        assert beads.closed == []


# ===========================================================================
# cleanup_compound — --never-keep-worktrees flag
# ===========================================================================


class TestCleanupCompoundNeverKeepWorktrees:
    """Tests for --never-keep-worktrees on failure."""

    @pytest.mark.asyncio
    async def test_removes_worktrees_on_failure(self) -> None:
        beads = _FakeBeads()
        git = _FakeGit()
        output = _FakeOutput()
        wt_path = Path("/tmp/wt/mol-1")

        await cleanup_compound(
            beads=beads,
            git=git,
            output=output,
            molecule_ids=["mol-1"],
            child_pids=set(),
            success=False,
            never_keep_worktrees=True,
            worktree_paths={"mol-1": wt_path},
            worktree_branches={"mol-1": "choochoo/mol-1"},
        )

        assert beads.removed_worktrees == [wt_path]
        assert git.deleted_branches == ["choochoo/mol-1"]

    @pytest.mark.asyncio
    async def test_output_callbacks_on_worktree_removal(self) -> None:
        beads = _FakeBeads()
        git = _FakeGit()
        output = _FakeOutput()
        wt_path = Path("/tmp/wt/mol-1")

        await cleanup_compound(
            beads=beads,
            git=git,
            output=output,
            molecule_ids=["mol-1"],
            child_pids=set(),
            success=False,
            never_keep_worktrees=True,
            worktree_paths={"mol-1": wt_path},
            worktree_branches={"mol-1": "choochoo/mol-1"},
        )

        assert output.worktrees_removed == [wt_path]

    @pytest.mark.asyncio
    async def test_multiple_molecules_worktree_removal(self) -> None:
        beads = _FakeBeads()
        git = _FakeGit()
        output = _FakeOutput()
        wt1 = Path("/tmp/wt/mol-1")
        wt2 = Path("/tmp/wt/mol-2")

        await cleanup_compound(
            beads=beads,
            git=git,
            output=output,
            molecule_ids=["mol-1", "mol-2"],
            child_pids=set(),
            success=False,
            never_keep_worktrees=True,
            worktree_paths={"mol-1": wt1, "mol-2": wt2},
            worktree_branches={"mol-1": "choochoo/mol-1", "mol-2": "choochoo/mol-2"},
        )

        assert beads.removed_worktrees == [wt1, wt2]
        assert git.deleted_branches == ["choochoo/mol-1", "choochoo/mol-2"]
        assert output.worktrees_removed == [wt1, wt2]

    @pytest.mark.asyncio
    async def test_still_no_tombstoning_on_failure(self) -> None:
        """--never-keep-worktrees removes worktrees but does NOT tombstone."""
        beads = _FakeBeads()
        git = _FakeGit()
        output = _FakeOutput()

        count = await cleanup_compound(
            beads=beads,
            git=git,
            output=output,
            molecule_ids=["mol-1"],
            child_pids=set(),
            success=False,
            never_keep_worktrees=True,
            worktree_paths={"mol-1": Path("/tmp/wt/mol-1")},
            worktree_branches={"mol-1": "choochoo/mol-1"},
        )

        assert count == 0
        assert beads.deleted == []

    @pytest.mark.asyncio
    async def test_skips_missing_worktree_paths(self) -> None:
        """Molecules without worktree path mappings are skipped gracefully."""
        beads = _FakeBeads()
        git = _FakeGit()
        output = _FakeOutput()

        await cleanup_compound(
            beads=beads,
            git=git,
            output=output,
            molecule_ids=["mol-1", "mol-2"],
            child_pids=set(),
            success=False,
            never_keep_worktrees=True,
            worktree_paths={"mol-1": Path("/tmp/wt/mol-1")},
            # mol-2 has no worktree path
            worktree_branches={"mol-1": "choochoo/mol-1"},
        )

        assert beads.removed_worktrees == [Path("/tmp/wt/mol-1")]
        assert git.deleted_branches == ["choochoo/mol-1"]

    @pytest.mark.asyncio
    async def test_no_worktree_removal_on_success_with_never_keep(self) -> None:
        """--never-keep-worktrees doesn't change success path."""
        mol = _make_molecule("mol-1", steps=[])
        beads = _FakeBeads(molecules={"mol-1": mol})
        git = _FakeGit()
        output = _FakeOutput()

        await cleanup_compound(
            beads=beads,
            git=git,
            output=output,
            molecule_ids=["mol-1"],
            child_pids=set(),
            success=True,
            never_keep_worktrees=True,
            worktree_paths={"mol-1": Path("/tmp/wt/mol-1")},
            worktree_branches={"mol-1": "choochoo/mol-1"},
        )

        # Success path tombstones, does NOT remove worktrees (refinery did that)
        assert beads.removed_worktrees == []
        assert git.deleted_branches == []


# ===========================================================================
# cleanup_compound — default parameter values
# ===========================================================================


class TestCleanupCompoundDefaults:
    """Tests for default parameter values."""

    @pytest.mark.asyncio
    async def test_never_keep_worktrees_defaults_to_false(self) -> None:
        beads = _FakeBeads()
        git = _FakeGit()
        output = _FakeOutput()

        await cleanup_compound(
            beads=beads,
            git=git,
            output=output,
            molecule_ids=["mol-1"],
            child_pids=set(),
            success=False,
        )

        # Default: worktrees preserved on failure
        assert beads.removed_worktrees == []
        assert git.deleted_branches == []

    @pytest.mark.asyncio
    async def test_worktree_paths_defaults_to_empty(self) -> None:
        beads = _FakeBeads()
        git = _FakeGit()
        output = _FakeOutput()

        await cleanup_compound(
            beads=beads,
            git=git,
            output=output,
            molecule_ids=["mol-1"],
            child_pids=set(),
            success=False,
            never_keep_worktrees=True,
            # No worktree_paths provided
        )

        # No worktrees to remove
        assert beads.removed_worktrees == []


# ===========================================================================
# Re-export from __init__
# ===========================================================================


class TestReExport:
    """Tests that cleanup functions are re-exported from features __init__."""

    def test_cleanup_compound_exported(self) -> None:
        from choochoo.application.features import cleanup_compound as cc

        assert callable(cc)

    def test_kill_orphan_pids_exported(self) -> None:
        from choochoo.application.features import kill_orphan_pids as kop

        assert callable(kop)

    def test_tombstone_molecule_exported(self) -> None:
        from choochoo.application.features import tombstone_molecule as tm

        assert callable(tm)

    def test_tombstone_compound_exported(self) -> None:
        from choochoo.application.features import tombstone_compound as tc

        assert callable(tc)
