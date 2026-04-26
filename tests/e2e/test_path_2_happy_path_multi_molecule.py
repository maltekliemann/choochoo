"""E2E Path 2 — Happy Path Multi-Molecule Compound.

Pours 2–3 molecules chained with ``blocks`` dependencies, each with a
trivial task, and runs the runner with ``--backend mock``
(``auto_close_steps=True`` per molecule).

Asserts:

(a) All molecules completed in dependency order.
(b) Each molecule merged to feature branch.
(c) Worktrees removed after merge.
(d) Branches removed after merge.
(e) All molecules tombstoned.
(f) Summary shows correct counts.
(g) Runner exit code 0.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.conftest import (
    RunResult,
    assert_bead_tombstoned,
    assert_branch_removed,
    assert_worktree_removed,
)

_REAL_TASK_DESCRIPTION = (
    "Create a file called `done.txt` with the content 'hello'. "
    "Then close ALL open steps using `bd close <step-id> --reason done "
    "`for each step. Make sure to commit done.txt with "
    "`git add done.txt && git commit --no-verify -m 'add done.txt'` "
    "before closing steps. Check open steps with "
    "`bd show <mol-id> --json`."
)


@pytest.mark.mock_only
class TestPath2HappyPathMultiMoleculeCompound:
    """E2E: pour 2–3 chained molecules → run with mock backend → full success."""

    # -----------------------------------------------------------------------
    # Two-molecule compound
    # -----------------------------------------------------------------------

    def test_exit_code_zero_two_molecules(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits 0 after completing a two-molecule compound."""
        pour_compound(  # type: ignore[operator]
            molecules=[
                {"title": "Mol A", "description": "First molecule."},
                {"title": "Mol B", "description": "Second molecule."},
            ]
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Expected exit code 0, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_all_molecules_tombstoned_two(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """After success, both molecule root beads are tombstoned."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            molecules=[
                {"title": "Tombstone A", "description": "First."},
                {"title": "Tombstone B", "description": "Second."},
            ]
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        for mol_id in mol_ids:
            assert_bead_tombstoned(e2e_dir, mol_id)

    def test_worktrees_removed_two(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """After success, worktrees for both molecules are removed."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            molecules=[
                {"title": "WT A", "description": "First."},
                {"title": "WT B", "description": "Second."},
            ]
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        for mol_id in mol_ids:
            wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
            assert_worktree_removed(e2e_dir, wt_path)

    def test_branches_removed_two(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """After success, choochoo/<mol_id> branches for both molecules are removed."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            molecules=[
                {"title": "Branch A", "description": "First."},
                {"title": "Branch B", "description": "Second."},
            ]
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        for mol_id in mol_ids:
            assert_branch_removed(e2e_dir, f"choochoo/{mol_id}")

    # -----------------------------------------------------------------------
    # Three-molecule compound
    # -----------------------------------------------------------------------

    def test_exit_code_zero_three_molecules(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits 0 after completing a three-molecule compound."""
        pour_compound(  # type: ignore[operator]
            molecules=[
                {"title": "Tri A", "description": "First."},
                {"title": "Tri B", "description": "Second."},
                {"title": "Tri C", "description": "Third."},
            ]
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Expected exit code 0, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_all_molecules_tombstoned_three(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """After success, all three molecule root beads are tombstoned."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            molecules=[
                {"title": "Tomb A", "description": "First."},
                {"title": "Tomb B", "description": "Second."},
                {"title": "Tomb C", "description": "Third."},
            ]
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        for mol_id in mol_ids:
            assert_bead_tombstoned(e2e_dir, mol_id)

    def test_worktrees_removed_three(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """After success, worktrees for all three molecules are removed."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            molecules=[
                {"title": "WT3 A", "description": "First."},
                {"title": "WT3 B", "description": "Second."},
                {"title": "WT3 C", "description": "Third."},
            ]
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        for mol_id in mol_ids:
            wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
            assert_worktree_removed(e2e_dir, wt_path)

    def test_branches_removed_three(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """After success, branches for all three molecules are removed."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            molecules=[
                {"title": "Br3 A", "description": "First."},
                {"title": "Br3 B", "description": "Second."},
                {"title": "Br3 C", "description": "Third."},
            ]
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        for mol_id in mol_ids:
            assert_branch_removed(e2e_dir, f"choochoo/{mol_id}")

    # -----------------------------------------------------------------------
    # Dependency ordering and log files
    # -----------------------------------------------------------------------

    def test_molecules_completed_in_dependency_order(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """Molecules appear in the runner output in pour order (dependency chain)."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            molecules=[
                {"title": "Order A", "description": "First in chain."},
                {"title": "Order B", "description": "Second in chain."},
                {"title": "Order C", "description": "Third in chain."},
            ]
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # Verify molecules appear in stdout in pour-order
        positions = [result.stdout.index(mid) for mid in mol_ids]
        assert positions == sorted(positions), (
            f"Molecules not in dependency order in output: {mol_ids}\n"
            f"positions: {positions}"
        )

    def test_summary_shows_correct_counts(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """Summary shows all molecules as done with correct totals."""
        pour_compound(  # type: ignore[operator]
            molecules=[
                {"title": "Sum A", "description": "First."},
                {"title": "Sum B", "description": "Second."},
            ]
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # Summary should report 2 done, 0 failed
        assert "2 done" in result.stdout, (
            f"Expected '2 done' in summary\nstdout: {result.stdout}"
        )
        assert "0 failed" in result.stdout, (
            f"Expected '0 failed' in summary\nstdout: {result.stdout}"
        )


# ---------------------------------------------------------------------------
# Real-backend tests
# ---------------------------------------------------------------------------


@pytest.mark.real_backend
class TestPath2RealBackendMultiMolecule:
    """E2E Path 2 with a real agent backend — multi-molecule compound."""

    def test_exit_code_zero_two_molecules(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits 0 after real agent completes a two-molecule compound."""
        pour_compound(  # type: ignore[operator]
            molecules=[
                {"title": "Real Mol A", "description": _REAL_TASK_DESCRIPTION},
                {"title": "Real Mol B", "description": _REAL_TASK_DESCRIPTION},
            ]
        )
        result: RunResult = run_choochoo()  # type: ignore[operator]
        assert result.exit_code == 0, (
            f"Expected exit code 0, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_all_molecules_tombstoned_two(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """After real agent success, both molecule root beads are tombstoned."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            molecules=[
                {"title": "Real Tomb A", "description": _REAL_TASK_DESCRIPTION},
                {"title": "Real Tomb B", "description": _REAL_TASK_DESCRIPTION},
            ]
        )
        result: RunResult = run_choochoo()  # type: ignore[operator]
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        for mol_id in mol_ids:
            assert_bead_tombstoned(e2e_dir, mol_id)

    def test_worktrees_removed_two(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """After real agent success, worktrees for both molecules are removed."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            molecules=[
                {"title": "Real WT A", "description": _REAL_TASK_DESCRIPTION},
                {"title": "Real WT B", "description": _REAL_TASK_DESCRIPTION},
            ]
        )
        result: RunResult = run_choochoo()  # type: ignore[operator]
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        for mol_id in mol_ids:
            wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
            assert_worktree_removed(e2e_dir, wt_path)
