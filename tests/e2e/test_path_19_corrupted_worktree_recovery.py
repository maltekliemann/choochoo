"""E2E Path 19 — Corrupted Worktree Recovery (``--recover``).

Simulates a previous runner crash that left a **corrupted** worktree:

1. Pour a molecule.
2. Simulate crash state:
   - Claim the molecule (``in_progress``, ``assignee=ralph-choochoo``).
   - Create worktree + branch normally.
   - **Delete the ``.git`` pointer file** (simulates force-kill corruption).
3. Start runner with ``--recover``.

This differs from Path 12 (normal crash recovery) because the worktree
directory exists but is broken.  ``bd worktree remove`` cannot clean it
up, so the runner must detect the corruption, force-remove the directory,
prune git's worktree list, and recreate the worktree from scratch.

Asserts:

(a) Runner exits 0 — the corrupted worktree is handled transparently.
(b) Molecule completes: tombstoned, worktree removed, branch removed.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests.e2e.conftest import (
    RunResult,
    assert_bead_tombstoned,
    assert_branch_removed,
    assert_worktree_removed,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _bd(cwd: Path, *args: str) -> None:
    result = subprocess.run(
        ["bd", *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
        timeout=10,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"bd {' '.join(args)} failed (exit {result.returncode}):\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )


def _git(cwd: Path, *args: str) -> None:
    result = subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
        timeout=10,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} failed (exit {result.returncode}):\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )


def _discover_step_ids(e2e_dir: Path, mol_id: str) -> list[str]:
    result = subprocess.run(
        ["bd", "show", mol_id, "--json"],
        capture_output=True,
        text=True,
        cwd=str(e2e_dir),
        timeout=10,
    )
    if result.returncode != 0:
        raise RuntimeError(f"bd show {mol_id} failed:\n{result.stderr}")
    data = json.loads(result.stdout.strip())
    if isinstance(data, list):
        data = data[0] if data else {}
    dependents = data.get("dependents", [])
    return [
        d.get("bead_id", d.get("id", ""))
        for d in dependents
        if d and d.get("dependency_type") not in ("blocks", "needs")
    ]


def _simulate_corrupted_crash_state(e2e_dir: Path, mol_id: str) -> None:
    """Simulate a crash that left a corrupted worktree.

    1. Claim the molecule.
    2. Create worktree + branch normally via git.
    3. Delete the .git pointer file to simulate corruption.
    """
    _bd(
        e2e_dir,
        "update",
        mol_id,
        "--status",
        "in_progress",
        "--assignee",
        "ralph-choochoo",
    )

    wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
    wt_path.parent.mkdir(parents=True, exist_ok=True)
    branch = f"choochoo/{mol_id}"
    _git(e2e_dir, "worktree", "add", str(wt_path), "-b", branch)

    # Corrupt the worktree by removing .git pointer
    git_pointer = wt_path / ".git"
    assert git_pointer.exists(), f"Expected .git at {git_pointer}"
    git_pointer.unlink()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.mock_only
class TestPath19CorruptedWorktreeRecovery:
    """E2E: corrupted worktree (no .git) with --recover completes successfully."""

    def test_recovery_exit_code_zero(
        self,
        e2e_dir: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits 0 after recovering a corrupted worktree."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Corrupted WT",
            description="Test molecule for corrupted worktree recovery.",
        )

        _simulate_corrupted_crash_state(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            recover=True,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Expected exit code 0, got {result.exit_code}\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_molecule_tombstoned(
        self,
        e2e_dir: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Molecule is tombstoned after recovery from corrupted worktree."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Corrupted WT Tombstone",
            description="Test molecule for corrupted worktree recovery.",
        )

        _simulate_corrupted_crash_state(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            recover=True,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_bead_tombstoned(e2e_dir, mol_id)

    def test_worktree_removed(
        self,
        e2e_dir: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Worktree is cleaned up after recovery from corrupted state."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Corrupted WT Cleanup",
            description="Test molecule for corrupted worktree recovery.",
        )

        _simulate_corrupted_crash_state(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            recover=True,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_worktree_removed(e2e_dir, e2e_dir / ".choochoo" / "worktrees" / mol_id)

    def test_branch_removed(
        self,
        e2e_dir: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Branch is cleaned up after recovery from corrupted state."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Corrupted WT Branch",
            description="Test molecule for corrupted worktree recovery.",
        )

        _simulate_corrupted_crash_state(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            recover=True,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_branch_removed(e2e_dir, f"choochoo/{mol_id}")

    def test_no_bd_remove_error_in_output(
        self,
        e2e_dir: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Output should not contain the bd worktree remove error."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Corrupted WT No Error",
            description="Test molecule for corrupted worktree recovery.",
        )

        _simulate_corrupted_crash_state(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            recover=True,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        assert ".git' does not exist" not in combined, (
            f"bd worktree remove error leaked to output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
