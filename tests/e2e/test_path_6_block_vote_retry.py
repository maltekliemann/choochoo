"""E2E Path 6 — Block Vote → Retry Success.

Agent 1 closes step-1 (implement) then marks step-2 (verify) as blocked.
The Inspector records a block vote (1/3, below ``block_threshold=3``),
reopens the blocked step, and retries with a fresh agent.  Agent 2
succeeds (``auto_close_steps=True``), verification passes, and the
molecule merges.

Asserts:

(a) **First agent blocks step** — Inspector records vote (1/3).
(b) **Blocked step reopened** — retry agent can complete it.
(c) **Retry agent completes all steps** — molecule finishes.
(d) **Verification passes** — molecule merges (tombstoned).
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
class TestPath6BlockVoteRetrySuccess:
    """E2E: agent blocks step → vote recorded (1/3) → retry → success."""

    def test_block_vote_retry_exit_code_zero(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits 0 after block vote retry succeeds."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Block vote retry",
            description="Test block vote retry success.",
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)
        assert len(step_ids) >= 2, f"Expected >=2 steps, got {len(step_ids)}"

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "steps_to_block": [step_ids[1]],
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

    def test_molecule_tombstoned_after_block_retry(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After block-vote retry+success, molecule is tombstoned."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Block tombstone",
            description="Test tombstone after block retry.",
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "steps_to_block": [step_ids[1]],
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

    def test_worktree_removed_after_block_retry(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After block-vote retry+success, worktree is cleaned up."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Block WT cleanup",
            description="Test worktree cleanup after block retry.",
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "steps_to_block": [step_ids[1]],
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

    def test_branch_removed_after_block_retry(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After block-vote retry+success, the choochoo/<mol_id> branch is deleted."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Block branch cleanup",
            description="Test branch cleanup after block retry.",
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "steps_to_block": [step_ids[1]],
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

    def test_block_vote_recorded_in_output(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """The runner output shows the block vote was recorded (1/3)."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Block vote output",
            description="Test block vote output.",
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "steps_to_block": [step_ids[1]],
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
        # The output should mention block vote
        assert "block vote" in combined or "blocked" in combined, (
            f"Expected block vote indicator in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_verification_passes_after_retry(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After the retry agent completes, verification passes.

        The fact that the molecule is tombstoned confirms verification
        passed and the refinery merged successfully.
        """
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Block verify pass",
            description="Test verification passes after block retry.",
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "steps_to_block": [step_ids[1]],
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

    def test_two_agent_sessions_for_block_retry(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Block vote retry produces 2 NDJSON log files (one per agent session)."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Block log files",
            description="Test log file count after block retry.",
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "steps_to_block": [step_ids[1]],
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
        # Two agent sessions: initial (block) + retry (success)
        assert_log_file_count(e2e_dir, mol_id, 2)

    def test_blocked_step_reopened_for_retry(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """The blocked step is reopened before the retry agent runs.

        We verify this indirectly: if the step were NOT reopened, the
        retry agent's ``auto_close_steps`` would fail to close it (since
        it would still be ``blocked``), and the molecule would not
        complete.  The fact that exit code is 0 and the molecule is
        tombstoned confirms that the blocked step was reopened.
        """
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Block reopen test",
            description="Test step reopening after block vote.",
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "steps_to_block": [step_ids[1]],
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
            f"Runner failed — blocked step may not have been reopened\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_bead_tombstoned(e2e_dir, mol_id)


# ---------------------------------------------------------------------------
# Real-backend tests
# ---------------------------------------------------------------------------


@pytest.mark.real_backend
class TestPath6RealBackendBlockVoteRetry:
    """E2E Path 6 with a real agent backend — block vote retry.

    Task includes sentinel-based branching: "If `.first_run` does not
    exist in the worktree, create it and mark the verify step as blocked.
    Otherwise close all steps."  On run 1, agent blocks verify.  Vote
    1/3 (below threshold).  On run 2, `.first_run` exists so agent
    closes all steps.
    """

    def test_block_vote_retry_exit_code_zero(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits 0 after block vote retry succeeds."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real block retry",
            description=(
                "IMPORTANT: Follow these instructions EXACTLY.\n\n"
                "1. First, commit a small change: "
                "`echo done > done.txt && git add done.txt && "
                "git commit --no-verify -m 'done'`.\n"
                "2. Check if the file `../../.first_run` exists "
                "(relative to cwd).\n"
                "3. If `../../.first_run` does NOT exist:\n"
                "   - Create it: `touch ../../.first_run`\n"
                "   - Close the implement step: `bd close <implement-step-id> "
                "--reason done`\n"
                "   - Mark the verify step as blocked: `bd update "
                "<verify-step-id> --status blocked`\n"
                "4. If `../../.first_run` DOES exist:\n"
                "   - Close ALL open steps using `bd close <step-id> --reason "
                "done` for each step.\n"
                "Use `bd show <mol-id> --json` to discover "
                "step IDs."
            ),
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

    def test_molecule_tombstoned_after_block_retry(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After block-vote retry+success, molecule is tombstoned."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real block tombstone",
            description=(
                "IMPORTANT: Follow these instructions EXACTLY.\n\n"
                "1. First, commit a small change: "
                "`echo done > done.txt && git add done.txt && "
                "git commit --no-verify -m 'done'`.\n"
                "2. Check if the file `../../.first_run` exists "
                "(relative to cwd).\n"
                "3. If `../../.first_run` does NOT exist:\n"
                "   - Create it: `touch ../../.first_run`\n"
                "   - Close the implement step: `bd close <implement-step-id> "
                "--reason done`\n"
                "   - Mark the verify step as blocked: `bd update "
                "<verify-step-id> --status blocked`\n"
                "4. If `../../.first_run` DOES exist:\n"
                "   - Close ALL open steps using `bd close <step-id> --reason "
                "done` for each step.\n"
                "Use `bd show <mol-id> --json` to discover "
                "step IDs."
            ),
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_bead_tombstoned(e2e_dir, mol_id)

    def test_worktree_removed_after_block_retry(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After block-vote retry+success, worktree is cleaned up."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real block WT",
            description=(
                "IMPORTANT: Follow these instructions EXACTLY.\n\n"
                "1. First, commit a small change: "
                "`echo done > done.txt && git add done.txt && "
                "git commit --no-verify -m 'done'`.\n"
                "2. Check if the file `../../.first_run` exists "
                "(relative to cwd).\n"
                "3. If `../../.first_run` does NOT exist:\n"
                "   - Create it: `touch ../../.first_run`\n"
                "   - Close the implement step: `bd close <implement-step-id> "
                "--reason done`\n"
                "   - Mark the verify step as blocked: `bd update "
                "<verify-step-id> --status blocked`\n"
                "4. If `../../.first_run` DOES exist:\n"
                "   - Close ALL open steps using `bd close <step-id> --reason "
                "done` for each step.\n"
                "Use `bd show <mol-id> --json` to discover "
                "step IDs."
            ),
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

    def test_block_vote_recorded_in_output(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """The runner output shows the block vote was recorded."""
        pour_molecule(  # type: ignore[operator]
            title="Real block vote output",
            description=(
                "IMPORTANT: Follow these instructions EXACTLY.\n\n"
                "1. First, commit a small change: "
                "`echo done > done.txt && git add done.txt && "
                "git commit --no-verify -m 'done'`.\n"
                "2. Check if the file `../../.first_run` exists "
                "(relative to cwd).\n"
                "3. If `../../.first_run` does NOT exist:\n"
                "   - Create it: `touch ../../.first_run`\n"
                "   - Close the implement step: `bd close <implement-step-id> "
                "--reason done`\n"
                "   - Mark the verify step as blocked: `bd update "
                "<verify-step-id> --status blocked`\n"
                "4. If `../../.first_run` DOES exist:\n"
                "   - Close ALL open steps using `bd close <step-id> --reason "
                "done` for each step.\n"
                "Use `bd show <mol-id> --json` to discover "
                "step IDs."
            ),
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        assert "block vote" in combined or "blocked" in combined, (
            f"Expected block vote indicator in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
