"""E2E Path 9 — Agent Timeout.

Set ``--timeout=2`` (seconds).  Configure MockBackend with
``timeout_behavior=True`` so it blocks indefinitely.  The runner must
kill the agent after the timeout, stop the compound, and exit non-zero.

Asserts:

(a) **Agent killed after timeout** — runner exits non-zero.
(b) **Compound stops** — no further molecules processed.
(c) **Molecule stays in_progress** — NOT tombstoned.
(d) **Worktree LEFT in place** — preserved for manual inspection.
(e) **No Inspector run** — timeout exit skips verification entirely.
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


def _run_timeout_scenario(
    e2e_dir: Path,
    pour_molecule: object,
    run_choochoo: object,
    title: str,
) -> tuple[str, RunResult]:
    """Pour a molecule and run the timeout scenario.

    The mock agent blocks indefinitely (``timeout_behavior=True``),
    and the runner has ``--timeout=2`` so it kills the agent after
    2 seconds.

    Returns (mol_id, result).
    """
    mol_id: str = pour_molecule(  # type: ignore[operator]
        title=title,
        description="Test agent timeout path.",
    )

    result: RunResult = run_choochoo(  # type: ignore[operator]
        mock_config={
            "scenarios": [
                {
                    "timeout_behavior": True,
                    "exit_code": 0,
                },
            ],
        },
        timeout=2,
    )
    return mol_id, result


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.mock_only
class TestPath9AgentTimeout:
    """E2E: agent blocks forever, runner kills after --timeout."""

    def test_timeout_exit_code_nonzero(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits non-zero when agent exceeds timeout."""
        _mol_id, result = _run_timeout_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Timeout exit code"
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
        """After timeout, molecule stays in_progress (NOT tombstoned)."""
        mol_id, result = _run_timeout_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Timeout in_progress"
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
        """After timeout, worktree is LEFT in place."""
        mol_id, result = _run_timeout_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Timeout worktree"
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
        """No Inspector verification runs after timeout.

        The runner output should NOT contain inspector pass/fail indicators.
        """
        _mol_id, result = _run_timeout_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Timeout no inspector"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        # Inspector indicators that should NOT appear
        assert "inspector" not in combined or "verification" not in combined, (
            f"Expected no inspector run after timeout\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_compound_stops(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Compound stops after timeout — failure indicator in output."""
        _mol_id, result = _run_timeout_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Timeout compound stops"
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
        mol_id, result = _run_timeout_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Timeout log files"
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
        """Only one agent session runs — no retry after timeout.

        The agent starts once, times out, and the compound stops.
        """
        _mol_id, result = _run_timeout_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Timeout one session"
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
        when the first molecule times out.
        """
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            molecules=[
                {
                    "title": "Timeout upstream",
                    "description": "First molecule — will time out.",
                },
                {
                    "title": "Downstream blocked by timeout",
                    "description": "Second molecule — should stay open.",
                },
            ],
        )
        assert len(mol_ids) == 2

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {
                        "timeout_behavior": True,
                        "exit_code": 0,
                    },
                ],
            },
            timeout=2,
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # Downstream molecule stays open (never claimed)
        assert_bead_status(e2e_dir, mol_ids[1], "open")


# ---------------------------------------------------------------------------
# Real-backend tests
# ---------------------------------------------------------------------------


@pytest.mark.real_backend
class TestPath9RealBackendTimeout:
    """E2E Path 9 with a real agent backend — agent timeout.

    Real agents take >5s on any real task, so ``--timeout=5`` triggers
    the timeout mechanism reliably.
    """

    def test_timeout_exit_code_nonzero(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits non-zero when real agent exceeds timeout."""
        pour_molecule(  # type: ignore[operator]
            title="Real timeout",
            description="Implement a complex feature with thorough testing.",
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            timeout=5,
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
        """After timeout, molecule stays in_progress."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real timeout in_progress",
            description="Implement a complex feature with thorough testing.",
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            timeout=5,
        )
        assert result.exit_code != 0
        assert_bead_status(e2e_dir, mol_id, "in_progress")

    def test_worktree_preserved(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After timeout, worktree is LEFT in place."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real timeout worktree",
            description="Implement a complex feature with thorough testing.",
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            timeout=5,
        )
        assert result.exit_code != 0
        wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
        assert_worktree_exists(e2e_dir, wt_path)
