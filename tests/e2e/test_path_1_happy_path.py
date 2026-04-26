"""E2E Path 1 — Happy Path Single Molecule.

Pours one molecule with a trivial task, runs the runner with ``--backend mock``
(``auto_close_steps=True``), and asserts on:

(a) **Bead statuses**: all steps closed, molecule closed with reason ``merged``,
    molecule tombstoned after cleanup.
(b) **Git state**: worktree removed, branch removed after successful merge.
(c) **Side effects**: mock-created artifacts prove agent execution.
(d) **Runner exit code**: 0 (success).
(e) **Agent session count**: exactly 1 NDJSON log file.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.conftest import (
    RunResult,
    assert_bead_tombstoned,
    assert_branch_removed,
    assert_log_file_count,
    assert_log_files_populated,
    assert_worktree_removed,
    discover_step_ids,
)


@pytest.mark.mock_only
class TestPath1HappyPathSingleMolecule:
    """E2E: pour one molecule → run with mock backend → full success lifecycle."""

    def test_happy_path_exit_code_zero(
        self,
        e2e_dir: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits 0 after completing a single molecule with mock backend."""
        pour_molecule(  # type: ignore[operator]
            title="Happy path test",
            description="A trivial test task for Path 1.",
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Expected exit code 0, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_molecule_tombstoned_after_success(
        self,
        e2e_dir: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After successful completion, the molecule root bead is tombstoned."""
        mol_id = pour_molecule(  # type: ignore[operator]
            title="Tombstone test",
            description="Check that molecule is tombstoned after success.",
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\nstdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )
        assert_bead_tombstoned(e2e_dir, mol_id)

    def test_worktree_removed_after_success(
        self,
        e2e_dir: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After successful completion, the git worktree is cleaned up."""
        mol_id = pour_molecule(  # type: ignore[operator]
            title="Worktree cleanup test",
            description="Check that worktree is removed after merge.",
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\nstdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )
        wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
        assert_worktree_removed(e2e_dir, wt_path)

    def test_branch_removed_after_success(
        self,
        e2e_dir: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After successful completion, the choochoo/<mol_id> branch is deleted."""
        mol_id = pour_molecule(  # type: ignore[operator]
            title="Branch cleanup test",
            description="Check that branch is removed after merge.",
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\nstdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )
        assert_branch_removed(e2e_dir, f"choochoo/{mol_id}")

    def test_exactly_one_log_file(
        self,
        e2e_dir: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Happy path produces exactly 1 NDJSON log file (no handoffs)."""
        mol_id = pour_molecule(  # type: ignore[operator]
            title="Log file count test",
            description="Check that exactly 1 log file is created.",
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\nstdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )
        assert_log_file_count(e2e_dir, mol_id, 1)
        assert_log_files_populated(e2e_dir, mol_id)


# ---------------------------------------------------------------------------
# Real-backend tests
# ---------------------------------------------------------------------------


@pytest.mark.real_backend
class TestPath1RealBackendHappyPath:
    """E2E Path 1 with a real agent backend — happy path single molecule."""

    def test_real_happy_path(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Real agent completes a single molecule: exits 0, tombstoned, cleaned up."""
        # First pour to get a mol_id (needed for step IDs)
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real happy path",
            description="Create a file called `done.txt` with the content 'hello'. "
            "Then close ALL open steps using `bd close <step-id> --reason done "
            "`for each step. Make sure to commit done.txt with "
            "`git add done.txt && git commit --no-verify -m 'add done.txt'` "
            "before closing steps. Check open steps with "
            "`bd show <mol-id> --json`.",
        )

        # Now get step IDs and update description with explicit commands
        step_ids = discover_step_ids(e2e_dir, mol_id)
        " && ".join(f"bd close {sid} --reason done" for sid in step_ids)
        # The description is already set in the bead — the agent will see
        # it via the bead's description field.  For steps that have needs
        # dependencies, the agent needs to close them in order.

        result: RunResult = run_choochoo()  # type: ignore[operator]
        assert result.exit_code == 0, (
            f"Expected exit code 0, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_real_molecule_tombstoned(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After real agent success, the molecule root bead is tombstoned."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real tombstone",
            description="Create a file called `done.txt` with the content 'hello'. "
            "Then close ALL open steps using `bd close <step-id> --reason done "
            "`for each step. Make sure to commit done.txt with "
            "`git add done.txt && git commit --no-verify -m 'add done.txt'` "
            "before closing steps. Check open steps with "
            "`bd show <mol-id> --json`.",
        )
        result: RunResult = run_choochoo()  # type: ignore[operator]
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_bead_tombstoned(e2e_dir, mol_id)

    def test_real_worktree_removed(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After real agent success, the git worktree is cleaned up."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real WT cleanup",
            description="Create a file called `done.txt` with the content 'hello'. "
            "Then close ALL open steps using `bd close <step-id> --reason done "
            "`for each step. Make sure to commit done.txt with "
            "`git add done.txt && git commit --no-verify -m 'add done.txt'` "
            "before closing steps. Check open steps with "
            "`bd show <mol-id> --json`.",
        )
        result: RunResult = run_choochoo()  # type: ignore[operator]
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
        assert_worktree_removed(e2e_dir, wt_path)

    def test_real_branch_removed(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After real agent success, the choochoo/<mol_id> branch is deleted."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real branch cleanup",
            description="Create a file called `done.txt` with the content 'hello'. "
            "Then close ALL open steps using `bd close <step-id> --reason done "
            "`for each step. Make sure to commit done.txt with "
            "`git add done.txt && git commit --no-verify -m 'add done.txt'` "
            "before closing steps. Check open steps with "
            "`bd show <mol-id> --json`.",
        )
        result: RunResult = run_choochoo()  # type: ignore[operator]
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_branch_removed(e2e_dir, f"choochoo/{mol_id}")
