"""E2E Path 12 — Crash Recovery (``--recover``).

Simulates a previous runner crash mid-molecule:

1. Pour a compound of 2 molecules (mol-1 blocks mol-2).
2. Simulate crash state on molecule 1:
   - Claim it (``bd update --claim`` → ``in_progress``, ``assignee=ralph-choochoo``).
   - Close some steps (leaving the "verify" step open).
   - Create worktree at ``worktrees/<mol1>`` with branch ``choochoo/<mol1>``.
3. Start runner with ``--recover``.

Asserts:

(a) Runner detects in_progress molecule 1, skips ``--claim``, uses existing worktree.
(b) Agent completes remaining steps; Inspector passes; Refinery merges molecule 1.
(c) Molecule 2 unblocks; runner claims and processes it normally.
(d) Full compound completes: both molecules tombstoned, all worktrees cleaned, exit 0.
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
    assert_log_file_count,
    assert_worktree_removed,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _bd(cwd: Path, *args: str) -> None:
    """Run a ``bd`` command. Raises on failure."""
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


def _bd_capture(cwd: Path, *args: str) -> str:
    """Run a ``bd`` command and return stdout. Raises on failure."""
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
    return result.stdout


def _git(cwd: Path, *args: str) -> None:
    """Run a ``git`` command. Raises on failure."""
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
    """Discover the step bead IDs for a molecule via ``bd show --json``.

    Returns step IDs in the order they appear in the dependents list,
    filtering out ``blocks`` and ``needs`` inter-molecule dependencies.
    """
    stdout = _bd_capture(e2e_dir, "show", mol_id, "--json")
    data = json.loads(stdout.strip())
    if isinstance(data, list):
        data = data[0] if data else {}
    dependents = data.get("dependents", [])
    return [
        d.get("bead_id", d.get("id", ""))
        for d in dependents
        if d and d.get("dependency_type") not in ("blocks", "needs")
    ]


def _close_step(e2e_dir: Path, step_id: str) -> None:
    """Close a single step: set in_progress then close."""
    _bd(e2e_dir, "update", step_id, "--status", "in_progress")
    _bd(e2e_dir, "close", step_id, "--reason", "done")


def _simulate_crash_state(
    e2e_dir: Path,
    mol_id: str,
    steps_to_close: list[str],
) -> None:
    """Simulate a previous runner crash on a molecule.

    1. Claim the molecule (sets status=in_progress, assignee=ralph-choochoo).
    2. Close the specified steps.
    3. Create worktree + branch.
    """
    # Set status=in_progress and assignee=ralph-choochoo explicitly.
    # Using --status + --assignee instead of --claim because --claim
    # uses the current actor (git user.name) which is "E2E Test",
    # not "ralph-choochoo" that the runner queries for.
    _bd(
        e2e_dir,
        "update",
        mol_id,
        "--status",
        "in_progress",
        "--assignee",
        "ralph-choochoo",
    )

    # Close steps in dependency order (multi-pass for needs deps)
    remaining = list(steps_to_close)
    max_passes = len(remaining) + 1
    for _pass in range(max_passes):
        still_open: list[str] = []
        for step_id in remaining:
            try:
                _close_step(e2e_dir, step_id)
            except RuntimeError:
                still_open.append(step_id)
        if not still_open:
            break
        remaining = still_open

    # Create worktree with branch choochoo/<mol_id>
    wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
    wt_path.parent.mkdir(parents=True, exist_ok=True)
    branch = f"choochoo/{mol_id}"
    _git(e2e_dir, "worktree", "add", str(wt_path), "-b", branch)


def _run_crash_recovery(
    e2e_dir: Path,
    run_choochoo: object,
    mol_id: str,
    mock_config: dict[str, object] | None,
) -> RunResult:
    """Run the choochoo runner in --recover mode."""
    kwargs: dict[str, object] = {
        "recover": True,
    }
    if mock_config is not None:
        kwargs["mock_config"] = mock_config
    result: RunResult = run_choochoo(**kwargs)  # type: ignore[operator]
    return result


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.mock_only
class TestPath12CrashRecovery:
    """E2E: simulate crash on mol-1 → recover → complete compound."""

    def test_recovery_exit_code_zero(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits 0 after recovering mol-1 and completing mol-2."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            [
                {"title": "Mol 1", "description": "First molecule."},
                {"title": "Mol 2", "description": "Second molecule."},
            ]
        )
        mol1_id, mol2_id = mol_ids

        # Discover steps of mol-1 and close the first one
        step_ids = _discover_step_ids(e2e_dir, mol1_id)
        assert len(step_ids) >= 2, f"Expected 2+ steps, got {step_ids}"
        _simulate_crash_state(e2e_dir, mol1_id, steps_to_close=[step_ids[0]])

        # Mock config: mol-1 scenario closes remaining steps, mol-2 closes all
        result = _run_crash_recovery(
            e2e_dir,
            run_choochoo,
            mol1_id,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Expected exit code 0, got {result.exit_code}\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_both_molecules_tombstoned(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """Both molecules are tombstoned after successful recovery."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            [
                {"title": "Mol 1", "description": "First molecule."},
                {"title": "Mol 2", "description": "Second molecule."},
            ]
        )
        mol1_id, mol2_id = mol_ids

        step_ids = _discover_step_ids(e2e_dir, mol1_id)
        _simulate_crash_state(e2e_dir, mol1_id, steps_to_close=[step_ids[0]])

        result = _run_crash_recovery(
            e2e_dir,
            run_choochoo,
            mol1_id,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_bead_tombstoned(e2e_dir, mol1_id)
        assert_bead_tombstoned(e2e_dir, mol2_id)

    def test_worktrees_removed(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """All worktrees are removed after successful recovery."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            [
                {"title": "Mol 1", "description": "First molecule."},
                {"title": "Mol 2", "description": "Second molecule."},
            ]
        )
        mol1_id, mol2_id = mol_ids

        step_ids = _discover_step_ids(e2e_dir, mol1_id)
        _simulate_crash_state(e2e_dir, mol1_id, steps_to_close=[step_ids[0]])

        result = _run_crash_recovery(
            e2e_dir,
            run_choochoo,
            mol1_id,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_worktree_removed(e2e_dir, e2e_dir / ".choochoo" / "worktrees" / mol1_id)
        assert_worktree_removed(e2e_dir, e2e_dir / ".choochoo" / "worktrees" / mol2_id)

    def test_branches_removed(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """All choochoo/ branches are removed after successful recovery."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            [
                {"title": "Mol 1", "description": "First molecule."},
                {"title": "Mol 2", "description": "Second molecule."},
            ]
        )
        mol1_id, mol2_id = mol_ids

        step_ids = _discover_step_ids(e2e_dir, mol1_id)
        _simulate_crash_state(e2e_dir, mol1_id, steps_to_close=[step_ids[0]])

        result = _run_crash_recovery(
            e2e_dir,
            run_choochoo,
            mol1_id,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_branch_removed(e2e_dir, f"choochoo/{mol1_id}")
        assert_branch_removed(e2e_dir, f"choochoo/{mol2_id}")

    def test_skip_claim_on_recovery(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """Runner skips --claim for the recovered molecule (no 'claim' error).

        The recovered molecule is already in_progress with assignee=ralph-choochoo.
        If the runner tried to re-claim, bd would error. This test verifies
        that --recover causes skip_claim=True for the in-progress molecule.
        """
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            [
                {"title": "Mol 1", "description": "First molecule."},
                {"title": "Mol 2", "description": "Second molecule."},
            ]
        )
        mol1_id, mol2_id = mol_ids

        step_ids = _discover_step_ids(e2e_dir, mol1_id)
        _simulate_crash_state(e2e_dir, mol1_id, steps_to_close=[step_ids[0]])

        result = _run_crash_recovery(
            e2e_dir,
            run_choochoo,
            mol1_id,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        # If claim was attempted on mol-1, it would fail (already claimed)
        # and exit non-zero. Exit 0 proves claim was skipped.
        assert result.exit_code == 0, (
            f"Expected exit code 0 (skip claim), got {result.exit_code}\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # Also verify stdout does not contain "already claimed" error
        combined = (result.stdout + result.stderr).lower()
        assert "already claimed" not in combined, (
            f"Runner attempted to re-claim recovered molecule\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_uses_existing_worktree(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """Runner uses the existing worktree (no 'already exists' error)."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            [
                {"title": "Mol 1", "description": "First molecule."},
                {"title": "Mol 2", "description": "Second molecule."},
            ]
        )
        mol1_id, mol2_id = mol_ids

        step_ids = _discover_step_ids(e2e_dir, mol1_id)
        _simulate_crash_state(e2e_dir, mol1_id, steps_to_close=[step_ids[0]])

        result = _run_crash_recovery(
            e2e_dir,
            run_choochoo,
            mol1_id,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        # If the runner tried to create a new worktree when one already
        # exists, git would error ("already exists").  Exit 0 proves
        # the existing worktree was reused (setup_worktree with recover=True
        # detects the existing worktree and skips creation).
        assert result.exit_code == 0, (
            f"Expected exit code 0 (reuse worktree), got {result.exit_code}\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # The output should not contain "already exists" errors
        combined = (result.stdout + result.stderr).lower()
        assert "already exists" not in combined, (
            f"Runner tried to recreate existing worktree\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_mol2_processes_normally_after_recovery(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """After recovering mol-1, mol-2 is claimed and processed normally."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            [
                {"title": "Mol 1", "description": "First molecule."},
                {"title": "Mol 2", "description": "Second molecule."},
            ]
        )
        mol1_id, mol2_id = mol_ids

        step_ids = _discover_step_ids(e2e_dir, mol1_id)
        _simulate_crash_state(e2e_dir, mol1_id, steps_to_close=[step_ids[0]])

        result = _run_crash_recovery(
            e2e_dir,
            run_choochoo,
            mol1_id,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # mol-2 should be tombstoned (processed and completed)
        assert_bead_tombstoned(e2e_dir, mol2_id)

    def test_log_files_created(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """NDJSON log files are created for both molecules."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            [
                {"title": "Mol 1", "description": "First molecule."},
                {"title": "Mol 2", "description": "Second molecule."},
            ]
        )
        mol1_id, mol2_id = mol_ids

        step_ids = _discover_step_ids(e2e_dir, mol1_id)
        _simulate_crash_state(e2e_dir, mol1_id, steps_to_close=[step_ids[0]])

        result = _run_crash_recovery(
            e2e_dir,
            run_choochoo,
            mol1_id,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # 1 log file per molecule (1 agent session each)
        assert_log_file_count(e2e_dir, mol1_id, 1)
        assert_log_file_count(e2e_dir, mol2_id, 1)


# ---------------------------------------------------------------------------
# Real-backend tests
# ---------------------------------------------------------------------------

_REAL_TASK_DESCRIPTION = (
    "Close ALL open steps using `bd close <step-id> --reason done "
    "`for each step. First commit a small change: "
    "`echo done > done.txt && git add done.txt && "
    "git commit --no-verify -m 'done'`. "
    "Check open steps with `bd show <mol-id> --json`."
)


@pytest.mark.real_backend
class TestPath12RealBackendCrashRecovery:
    """E2E Path 12 with a real agent backend — crash recovery.

    Pre-set crash state (molecule in_progress, some steps closed,
    worktree exists).  Runner with ``--recover`` skips claim, reuses
    worktree, real agent completes remaining steps.
    """

    def test_recovery_exit_code_zero(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits 0 after recovering mol-1 and completing mol-2."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            [
                {"title": "Real Mol 1", "description": _REAL_TASK_DESCRIPTION},
                {"title": "Real Mol 2", "description": _REAL_TASK_DESCRIPTION},
            ]
        )
        mol1_id, mol2_id = mol_ids

        step_ids = _discover_step_ids(e2e_dir, mol1_id)
        assert len(step_ids) >= 2, f"Expected 2+ steps, got {step_ids}"
        _simulate_crash_state(e2e_dir, mol1_id, steps_to_close=[step_ids[0]])

        result: RunResult = _run_crash_recovery(
            e2e_dir,
            run_choochoo,
            mol1_id,
            mock_config=None,
        )
        assert result.exit_code == 0, (
            f"Expected exit code 0, got {result.exit_code}\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_both_molecules_tombstoned(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """Both molecules are tombstoned after successful recovery."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            [
                {"title": "Real Mol 1", "description": _REAL_TASK_DESCRIPTION},
                {"title": "Real Mol 2", "description": _REAL_TASK_DESCRIPTION},
            ]
        )
        mol1_id, mol2_id = mol_ids

        step_ids = _discover_step_ids(e2e_dir, mol1_id)
        _simulate_crash_state(e2e_dir, mol1_id, steps_to_close=[step_ids[0]])

        result: RunResult = _run_crash_recovery(
            e2e_dir,
            run_choochoo,
            mol1_id,
            mock_config=None,
        )
        assert result.exit_code == 0, (
            f"Runner failed\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_bead_tombstoned(e2e_dir, mol1_id)
        assert_bead_tombstoned(e2e_dir, mol2_id)

    def test_worktrees_removed(
        self,
        e2e_dir: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """All worktrees are removed after successful recovery."""
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            [
                {"title": "Real Mol 1", "description": _REAL_TASK_DESCRIPTION},
                {"title": "Real Mol 2", "description": _REAL_TASK_DESCRIPTION},
            ]
        )
        mol1_id, mol2_id = mol_ids

        step_ids = _discover_step_ids(e2e_dir, mol1_id)
        _simulate_crash_state(e2e_dir, mol1_id, steps_to_close=[step_ids[0]])

        result: RunResult = _run_crash_recovery(
            e2e_dir,
            run_choochoo,
            mol1_id,
            mock_config=None,
        )
        assert result.exit_code == 0, (
            f"Runner failed\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_worktree_removed(e2e_dir, e2e_dir / ".choochoo" / "worktrees" / mol1_id)
        assert_worktree_removed(e2e_dir, e2e_dir / ".choochoo" / "worktrees" / mol2_id)
