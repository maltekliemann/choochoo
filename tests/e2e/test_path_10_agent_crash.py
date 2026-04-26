"""E2E Path 10 — Agent Crash (Non-Zero Exit).

Configure MockBackend to exit with non-zero code (crash simulation).
The agent closes the first step but then crashes before completing
the remaining step(s).

Asserts:

(a) **Non-zero exit detected** — runner exits non-zero.
(b) **Compound stops** — no further molecules processed.
(c) **Molecule stays in_progress** — NOT tombstoned.
(d) **Worktree LEFT in place** — preserved for manual inspection.
(e) **No Inspector run** — crash exit skips verification entirely.
(f) **Runner exits non-zero** — ``ChooChooError`` raised.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.conftest import (
    RunResult,
    assert_bead_status,
    assert_log_file_count,
    assert_worktree_exists,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _run_crash_scenario(
    e2e_dir: Path,
    pour_molecule: object,
    run_choochoo: object,
    title: str,
) -> tuple[str, RunResult]:
    """Pour a molecule and run the crash scenario.

    The mock agent exits with a non-zero code (``exit_code=1``),
    simulating an agent crash.  No steps are auto-closed, so the
    molecule remains in_progress with open steps.

    Returns (mol_id, result).
    """
    mol_id: str = pour_molecule(  # type: ignore[operator]
        title=title,
        description="Test agent crash (non-zero exit) path.",
    )

    result: RunResult = run_choochoo(  # type: ignore[operator]
        mock_config={
            "scenarios": [
                {
                    "exit_code": 1,
                },
            ],
        },
    )
    return mol_id, result


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.mock_only
class TestPath10AgentCrash:
    """E2E: agent exits non-zero → runner detects crash → compound stops."""

    def test_crash_exit_code_nonzero(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits non-zero when agent crashes (non-zero exit)."""
        _mol_id, result = _run_crash_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Crash exit code"
        )
        assert result.exit_code != 0, (
            f"Expected non-zero exit code, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_molecule_stays_in_progress(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After crash, molecule stays in_progress (NOT tombstoned)."""
        mol_id, result = _run_crash_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Crash in_progress"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_bead_status(e2e_dir, mol_id, "in_progress")

    def test_worktree_preserved(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After crash, worktree is LEFT in place."""
        mol_id, result = _run_crash_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Crash worktree"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
        assert_worktree_exists(e2e_dir, wt_path)

    def test_no_inspector_run(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """No Inspector verification runs after crash.

        The runner output should NOT contain inspector pass/fail indicators.
        """
        _mol_id, result = _run_crash_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Crash no inspector"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        # Inspector indicators that should NOT appear
        assert "inspector" not in combined or "verification" not in combined, (
            f"Expected no inspector run after crash\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_compound_stops(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Compound stops after crash — failure indicator in output."""
        _mol_id, result = _run_crash_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Crash compound stops"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        assert "fail" in combined or "error" in combined, (
            f"Expected failure/error indicator in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_one_log_file_created(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Exactly 1 NDJSON log file is created (one agent session, no retry)."""
        mol_id, result = _run_crash_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Crash log files"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_log_file_count(e2e_dir, mol_id, 1)

    def test_only_one_agent_session(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Only one agent session runs — no retry after crash.

        The agent starts once, crashes, and the compound stops.
        """
        _mol_id, result = _run_crash_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Crash one session"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        agent_starts = combined.count("agent started")
        assert agent_starts == 1, (
            f"Expected exactly 1 agent start, found {agent_starts}\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_downstream_molecule_stays_open(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """In a multi-molecule compound, the downstream molecule stays open
        when the first molecule crashes.
        """
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            molecules=[
                {
                    "title": "Crash upstream",
                    "description": "First molecule — will crash.",
                },
                {
                    "title": "Downstream blocked by crash",
                    "description": "Second molecule — should stay open.",
                },
            ],
        )
        assert len(mol_ids) == 2

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {
                        "exit_code": 1,
                    },
                ],
            },
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # Downstream molecule stays open (never claimed)
        assert_bead_status(e2e_dir, mol_ids[1], "open")
