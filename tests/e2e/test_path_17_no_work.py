"""E2E Path 17 — bd ready Returns Nothing (No Work).

Runner starts with no molecules poured (or all completed/tombstoned).
``bd ready`` returns empty.  Runner exits cleanly with informative message.

Asserts:

(a) **Exit code 0** — not an error condition.
(b) **Informative message** — "No work available. Pour molecules first?" in output.
(c) **No worktrees created** — only the main worktree exists.
(d) **No agents launched** — no agent start indicators in output.
(e) **No log files created** — no NDJSON session logs in the log directory.
(f) **Works when all molecules are already claimed** — nothing *unassigned*.
(g) **Works when all molecules are tombstoned** — nothing left.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.e2e.conftest import (
    RunResult,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _run_no_work_scenario(
    e2e_dir: Path,
    run_choochoo: object,
) -> RunResult:
    """Run ``choochoo`` with no molecules available.

    No molecules are poured, so ``select_compound`` finds nothing and
    raises ``NoWorkAvailableError``.  The CLI catches it and exits 0.

    Returns RunResult.
    """
    result: RunResult = run_choochoo(  # type: ignore[operator]
        mock_config={
            "scenarios": [
                {
                    "auto_close_steps": True,
                },
            ],
        },
    )
    return result


def _bd_capture(cwd: Path, *args: str) -> str:
    """Run a ``bd`` command and return stdout. Raises on failure."""
    result = subprocess.run(
        ["bd", *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"bd {' '.join(args)} failed (exit {result.returncode}):\n{result.stderr}"
        )
    return result.stdout


def _bd(cwd: Path, *args: str) -> None:
    """Run a ``bd`` command in the given directory. Raises on failure."""
    result = subprocess.run(
        ["bd", *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"bd {' '.join(args)} failed (exit {result.returncode}):\n{result.stderr}"
        )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.mock_only
class TestPath17NoWork:
    """E2E: no molecules available → runner exits cleanly with message."""

    def test_exit_code_zero(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        run_choochoo: object,
    ) -> None:
        """Runner exits with code 0 when no work is available."""
        result = _run_no_work_scenario(e2e_dir, run_choochoo)
        assert result.exit_code == 0, (
            f"Expected exit code 0, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_informative_message(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        run_choochoo: object,
    ) -> None:
        """Runner prints 'No work available. Pour molecules first?' message."""
        result = _run_no_work_scenario(e2e_dir, run_choochoo)
        assert result.exit_code == 0, (
            f"Expected exit code 0, got {result.exit_code}\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = result.stdout + result.stderr
        assert "No work available" in combined, (
            f"Expected 'No work available' in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_no_worktrees_created(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        run_choochoo: object,
    ) -> None:
        """No git worktrees are created when there is no work."""
        result = _run_no_work_scenario(e2e_dir, run_choochoo)
        assert result.exit_code == 0, (
            f"Expected exit code 0\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # Only the main worktree should exist
        wt_output = subprocess.run(
            ["git", "worktree", "list", "--porcelain"],
            capture_output=True,
            text=True,
            cwd=str(e2e_dir),
        ).stdout
        worktree_paths = [
            line[len("worktree ") :]
            for line in wt_output.splitlines()
            if line.startswith("worktree ")
        ]
        # The main worktree is always present; no additional worktrees
        assert len(worktree_paths) == 1, (
            f"Expected only 1 worktree (main), got {len(worktree_paths)}\n"
            f"Worktrees: {worktree_paths}"
        )

    def test_no_agents_launched(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        run_choochoo: object,
    ) -> None:
        """No agent sessions are started when there is no work."""
        result = _run_no_work_scenario(e2e_dir, run_choochoo)
        assert result.exit_code == 0, (
            f"Expected exit code 0\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        assert "agent started" not in combined, (
            f"Expected no agent launches\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_no_log_files_created(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        run_choochoo: object,
    ) -> None:
        """No NDJSON log files are created when there is no work."""
        result = _run_no_work_scenario(e2e_dir, run_choochoo)
        assert result.exit_code == 0, (
            f"Expected exit code 0\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
        log_dir = e2e_dir / ".logs"
        if log_dir.exists():
            ndjson_files = list(log_dir.glob("*.ndjson"))
            assert len(ndjson_files) == 0, (
                f"Expected no NDJSON log files, found {len(ndjson_files)}\n"
                f"Files: {[f.name for f in ndjson_files]}"
            )

    def test_no_error_on_stderr(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        run_choochoo: object,
    ) -> None:
        """No error messages on stderr — this is not an error condition."""
        result = _run_no_work_scenario(e2e_dir, run_choochoo)
        assert result.exit_code == 0, (
            f"Expected exit code 0\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # stderr should not contain "Error:" (the ChooChooError pattern)
        assert "Error:" not in result.stderr, (
            f"Expected no error on stderr\nstderr: {result.stderr}"
        )

    def test_all_molecules_claimed_returns_no_work(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """When all molecules are already claimed, runner exits with no work.

        Pour a molecule, claim it (mark in_progress with assignee), then
        run ``choochoo`` without specifying a compound — the runner should
        find no *unassigned* molecules and exit cleanly.
        """
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Already claimed",
            description="This molecule is pre-claimed.",
        )
        # Claim the molecule: set status=in_progress and assign
        _bd(
            e2e_dir,
            "update",
            mol_id,
            "--status",
            "in_progress",
            "--assignee",
            "someone-else",
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [{"auto_close_steps": True}],
            },
        )
        assert result.exit_code == 0, (
            f"Expected exit code 0 (no work), got {result.exit_code}\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = result.stdout + result.stderr
        assert "No work available" in combined, (
            f"Expected 'No work available' message\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_tombstoned_molecules_returns_no_work(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """When all molecules are tombstoned, runner exits with no work.

        Pour a molecule, delete it (tombstone), then run ``choochoo``
        without specifying a compound — should exit cleanly.
        """
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Will be tombstoned",
            description="This molecule will be deleted before runner starts.",
        )
        # Tombstone the molecule
        _bd(e2e_dir, "delete", mol_id, "--force")

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [{"auto_close_steps": True}],
            },
        )
        assert result.exit_code == 0, (
            f"Expected exit code 0 (no work), got {result.exit_code}\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = result.stdout + result.stderr
        assert "No work available" in combined, (
            f"Expected 'No work available' message\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )


# ---------------------------------------------------------------------------
# Real-backend tests
# ---------------------------------------------------------------------------


@pytest.mark.real_backend
class TestPath17RealBackendNoWork:
    """E2E Path 17 with a real agent backend — no work available.

    No agent is involved so this works identically with any backend.
    """

    def test_exit_code_zero(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        run_choochoo: object,
    ) -> None:
        """Runner exits with code 0 when no work is available."""
        result: RunResult = run_choochoo()  # type: ignore[operator]
        assert result.exit_code == 0, (
            f"Expected exit code 0, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_informative_message(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        run_choochoo: object,
    ) -> None:
        """Runner prints 'No work available' message."""
        result: RunResult = run_choochoo()  # type: ignore[operator]
        assert result.exit_code == 0, (
            f"Expected exit code 0\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = result.stdout + result.stderr
        assert "No work available" in combined, (
            f"Expected 'No work available' in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_no_agents_launched(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        run_choochoo: object,
    ) -> None:
        """No agent sessions are started when there is no work."""
        result: RunResult = run_choochoo()  # type: ignore[operator]
        assert result.exit_code == 0, (
            f"Expected exit code 0\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        assert "agent started" not in combined, (
            f"Expected no agent launches\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
