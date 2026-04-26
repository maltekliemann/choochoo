"""E2E Path 16 — Deferred Step (via status).

Agent 1 closes step-1 then marks step-2 as ``deferred`` via
``bd update step-2 --status deferred``.  The Inspector treats deferred
identically to blocked — vote handling.  Vote 1/3 is below threshold,
so the deferred step is reopened and a fresh agent retries.  Agent 2
succeeds (``auto_close_steps=True``), verification passes, and the
molecule merges.

Asserts:

(a) **Deferred status triggers vote handling** (NOT verification).
(b) **Step reopened** — retry agent can complete it.
(c) **Retry agent succeeds** — molecule finishes.
(d) **Molecule merges** — tombstoned after refinery merge.
(e) **Runner exit code 0.**
(f) **Worktree and branch cleaned up** after merge.
(g) **2 NDJSON log files** — one per agent session.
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
from tests.e2e.conftest import (
    discover_step_ids as _conftest_discover_step_ids,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _discover_step_ids(e2e_dir: Path, mol_id: str) -> list[str]:
    """Discover the step bead IDs for a molecule via ``bd show --json``.

    Returns step IDs in the order they appear in the dependents list,
    filtering out ``blocks`` and ``needs`` inter-molecule dependencies.
    """
    result = subprocess.run(
        ["bd", "show", mol_id, "--json"],
        capture_output=True,
        text=True,
        cwd=str(e2e_dir),
        timeout=10,
    )
    assert result.returncode == 0, f"bd show {mol_id} failed:\n{result.stderr}"
    data = json.loads(result.stdout.strip())
    if isinstance(data, list):
        data = data[0] if data else {}
    dependents = data.get("dependents", [])
    return [
        d.get("bead_id", d.get("id", ""))
        for d in dependents
        if d and d.get("dependency_type") not in ("blocks", "needs")
    ]


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.mock_only
class TestPath16DeferredStepViaStatus:
    """E2E: agent defers step → vote recorded (1/3) → retry → success."""

    def test_deferred_step_exit_code_zero(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits 0 after deferred step retry succeeds."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Deferred retry",
            description="Test deferred step retry success.",
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)
        assert len(step_ids) >= 2, f"Expected >=2 steps, got {len(step_ids)}"

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "steps_to_defer": [step_ids[1]],
                        "exit_code": 0,
                    },
                    {
                        "auto_close_steps": True,
                        "exit_code": 0,
                    },
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Expected exit code 0, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_molecule_tombstoned_after_deferred_retry(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After deferred retry+success, molecule is tombstoned."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Deferred tombstone",
            description="Test tombstone after deferred retry.",
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "steps_to_defer": [step_ids[1]],
                        "exit_code": 0,
                    },
                    {
                        "auto_close_steps": True,
                        "exit_code": 0,
                    },
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_bead_tombstoned(e2e_dir, mol_id)

    def test_worktree_removed_after_deferred_retry(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After deferred retry+success, worktree is cleaned up."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Deferred WT cleanup",
            description="Test worktree cleanup after deferred retry.",
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "steps_to_defer": [step_ids[1]],
                        "exit_code": 0,
                    },
                    {
                        "auto_close_steps": True,
                        "exit_code": 0,
                    },
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
        assert_worktree_removed(e2e_dir, wt_path)

    def test_branch_removed_after_deferred_retry(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After deferred retry+success, the choochoo/<mol_id> branch is deleted."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Deferred branch cleanup",
            description="Test branch cleanup after deferred retry.",
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "steps_to_defer": [step_ids[1]],
                        "exit_code": 0,
                    },
                    {
                        "auto_close_steps": True,
                        "exit_code": 0,
                    },
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_branch_removed(e2e_dir, f"choochoo/{mol_id}")

    def test_deferred_triggers_vote_handling_not_verification(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Deferred status triggers vote handling (block vote), not verification.

        The output should mention block/deferred vote, confirming that
        the Inspector routed to vote handling rather than verification.
        """
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Deferred vote output",
            description="Test deferred triggers vote handling.",
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "steps_to_defer": [step_ids[1]],
                        "exit_code": 0,
                    },
                    {
                        "auto_close_steps": True,
                        "exit_code": 0,
                    },
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        # The output should mention block vote or deferred/blocked
        assert (
            "block vote" in combined or "blocked" in combined or "deferred" in combined
        ), (
            f"Expected vote handling indicator in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_deferred_step_reopened_for_retry(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """The deferred step is reopened before the retry agent runs.

        We verify this indirectly: if the step were NOT reopened, the
        retry agent's ``auto_close_steps`` would fail to close it (since
        it would still be ``deferred``), and the molecule would not
        complete.  The fact that exit code is 0 and the molecule is
        tombstoned confirms that the deferred step was reopened.
        """
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Deferred reopen test",
            description="Test step reopening after deferred vote.",
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "steps_to_defer": [step_ids[1]],
                        "exit_code": 0,
                    },
                    {
                        "auto_close_steps": True,
                        "exit_code": 0,
                    },
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed — deferred step may not have been reopened\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_bead_tombstoned(e2e_dir, mol_id)

    def test_retry_succeeds_molecule_merges(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After the retry agent completes, verification passes and molecule merges.

        The fact that the molecule is tombstoned confirms verification
        passed and the refinery merged successfully.
        """
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Deferred merge test",
            description="Test molecule merges after deferred retry.",
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "steps_to_defer": [step_ids[1]],
                        "exit_code": 0,
                    },
                    {
                        "auto_close_steps": True,
                        "exit_code": 0,
                    },
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # Verification passed — molecule was tombstoned
        assert_bead_tombstoned(e2e_dir, mol_id)
        # Output should show pass/inspector indicator
        combined = result.stdout.lower()
        assert "pass" in combined or "inspector" in combined, (
            f"Expected verification pass indicator in output\nstdout: {result.stdout}"
        )

    def test_two_agent_sessions_for_deferred_retry(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Deferred step retry produces 2 NDJSON log files (one per agent session)."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Deferred log files",
            description="Test log file count after deferred retry.",
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "steps_to_defer": [step_ids[1]],
                        "exit_code": 0,
                    },
                    {
                        "auto_close_steps": True,
                        "exit_code": 0,
                    },
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # Two agent sessions: initial (defer) + retry (success)
        assert_log_file_count(e2e_dir, mol_id, 2)


# ---------------------------------------------------------------------------
# Real-backend tests
# ---------------------------------------------------------------------------


@pytest.mark.real_backend
class TestPath16RealBackendDeferredStep:
    """E2E Path 16 with a real agent backend — deferred step via status.

    Uses a sentinel file (``../../.deferred_run``, outside the worktree)
    to branch agent behavior: run 1 defers the verify step, run 2 closes
    all steps.  Inspector treats deferred identically to blocked — vote
    handling.  Vote 1/3 (below threshold), step reopened, retry agent
    completes.
    """

    _TASK_DESCRIPTION = (
        "IMPORTANT: Follow these instructions EXACTLY.\n\n"
        "1. First, commit a small change: "
        "`echo done > done.txt && git add done.txt && "
        "git commit --no-verify -m 'done'`.\n"
        "2. Check if the file `../../.deferred_run` exists "
        "(relative to cwd).\n"
        "3. If `../../.deferred_run` does NOT exist:\n"
        "   - Create it: `touch ../../.deferred_run`\n"
        "   - Close the implement step: `bd close <implement-step-id> "
        "--reason done`\n"
        "   - Mark the verify step as deferred: `bd update "
        "<verify-step-id> --status deferred`\n"
        "4. If `../../.deferred_run` DOES exist:\n"
        "   - Close ALL open steps using `bd close <step-id> --reason "
        "done` for each step.\n"
        "Use `bd show <mol-id> --json` to discover "
        "step IDs."
    )

    def test_deferred_step_exit_code_zero(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits 0 after deferred step retry succeeds."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real deferred retry",
            description=self._TASK_DESCRIPTION,
        )
        step_ids = _conftest_discover_step_ids(e2e_dir, mol_id)
        assert len(step_ids) >= 2, f"Expected >=2 steps, got {len(step_ids)}"

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
        )
        assert result.exit_code == 0, (
            f"Expected exit code 0, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_molecule_tombstoned_after_deferred_retry(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After deferred retry+success, molecule is tombstoned."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real deferred tombstone",
            description=self._TASK_DESCRIPTION,
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_bead_tombstoned(e2e_dir, mol_id)

    def test_worktree_removed_after_deferred_retry(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After deferred retry+success, worktree is cleaned up."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real deferred WT",
            description=self._TASK_DESCRIPTION,
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
        assert_worktree_removed(e2e_dir, wt_path)

    def test_deferred_triggers_vote_handling(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Deferred status triggers vote handling, not verification."""
        pour_molecule(  # type: ignore[operator]
            title="Real deferred vote",
            description=self._TASK_DESCRIPTION,
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        assert (
            "block vote" in combined or "blocked" in combined or "deferred" in combined
        ), (
            f"Expected vote handling indicator in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
