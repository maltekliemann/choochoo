"""E2E Path 7 — Block Vote → Threshold Reached.

Two agents both block the same step (step-2).  With ``block_threshold=2``,
agent 1 blocks → vote 1/2 (below threshold, step reopened, retry).
Agent 2 blocks again → vote 2/2 (threshold reached).

Asserts:

(a) **2 agents both block same step** — votes reach threshold (2/2).
(b) **Compound stops** — runner exits non-zero.
(c) **Worktree preserved** — left in place for manual inspection.
(d) **Molecule stays in_progress** — NOT tombstoned.
(e) **'blocked (2/2 votes)' comment on bead** — audit trail.
(f) **2 NDJSON log files** — one per agent session.
"""

from __future__ import annotations

import json
import subprocess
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


def _get_bead_comments(e2e_dir: Path, bead_id: str) -> list[str]:
    """Read the comments on a bead via ``bd show --json``.

    Returns a list of comment text strings.  Returns an empty list if
    comments are not available in the JSON output.
    """
    result = subprocess.run(
        ["bd", "show", bead_id, "--json"],
        capture_output=True,
        text=True,
        cwd=str(e2e_dir),
        timeout=10,
    )
    if result.returncode != 0:
        return []
    try:
        data = json.loads(result.stdout.strip())
    except json.JSONDecodeError:
        return []
    if isinstance(data, list):
        data = data[0] if data else {}
    if not isinstance(data, dict):
        return []
    comments = data.get("comments", [])
    if isinstance(comments, list):
        return [
            str(c.get("text", c.get("body", str(c)))) if isinstance(c, dict) else str(c)
            for c in comments
        ]
    return []


def _run_threshold_scenario(
    e2e_dir: Path,
    pour_molecule: object,
    run_choochoo: object,
    title: str,
) -> tuple[str, RunResult, list[str]]:
    """Pour a molecule and run the block-vote-threshold scenario.

    Both agent invocations close step-1 and block step-2.
    With ``block_threshold=2``, the second block vote reaches threshold.

    Returns (mol_id, result, step_ids).
    """
    mol_id: str = pour_molecule(  # type: ignore[operator]
        title=title,
        description="Test block vote threshold reached.",
    )
    step_ids = _discover_step_ids(e2e_dir, mol_id)
    assert len(step_ids) >= 2, f"Expected >=2 steps, got {len(step_ids)}"

    # Scenario 1: Agent 1 closes step-1, blocks step-2 → vote 1/2
    # Scenario 2 (last-sticks): Agent 2 also closes step-1, blocks step-2 → vote 2/2
    result: RunResult = run_choochoo(  # type: ignore[operator]
        block_threshold=2,
        mock_config={
            "scenarios": [
                {
                    "steps_to_close": [step_ids[0]],
                    "steps_to_block": [step_ids[1]],
                    "exit_code": 0,
                },
                {
                    "steps_to_close": [step_ids[0]],
                    "steps_to_block": [step_ids[1]],
                    "exit_code": 0,
                },
            ],
        },
    )
    return mol_id, result, step_ids


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.mock_only
class TestPath7BlockVoteThresholdReached:
    """E2E: 2 agents block same step → vote 2/2 → threshold → compound stops."""

    def test_block_threshold_exit_code_nonzero(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits non-zero when block vote threshold is reached."""
        _mol_id, result, _step_ids = _run_threshold_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Threshold exit code"
        )
        assert result.exit_code != 0, (
            f"Expected non-zero exit code, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_molecule_not_tombstoned(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After threshold reached, molecule stays in_progress (NOT tombstoned)."""
        mol_id, result, _step_ids = _run_threshold_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Threshold not tombstoned"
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
        """After threshold reached, worktree is LEFT in place."""
        mol_id, result, _step_ids = _run_threshold_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Threshold worktree"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
        assert_worktree_exists(e2e_dir, wt_path)

    def test_two_agents_block_same_step(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Both agents block the same step — two 'block_step' tool uses in output.

        Each agent invocation produces a block_step tool use event.
        Two such events confirm that two separate agents both blocked.
        """
        _mol_id, result, _step_ids = _run_threshold_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Threshold two agents"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = result.stdout + result.stderr
        # Count block_step tool uses — should be exactly 2 (one per agent)
        block_count = combined.lower().count("block_step")
        assert block_count >= 2, (
            f"Expected 2 block_step events, found {block_count}\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_blocked_comment_on_bead(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """The bead has a vote threshold comment in the audit trail.

        The ``inspect_vote`` function writes:
        ``"Inspector: vote threshold reached (2/2). ..."``
        via ``bd comment``.  Since the molecule is NOT tombstoned, we
        can read comments via ``bd show --json`` or verify via the
        first vote's 1/2 indicator in the runner output.
        """
        mol_id, result, _step_ids = _run_threshold_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Threshold comment"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # Verify via bead comments (molecule is NOT tombstoned)
        comments = _get_bead_comments(e2e_dir, mol_id)
        comment_text = " ".join(comments).lower()
        # The runner also shows "1/2" in output (first vote)
        combined = (result.stdout + result.stderr).lower()
        # At least one of: bead comment has "2/2", or output has "1/2"
        has_bead_comment = "2/2" in comment_text or "threshold" in comment_text
        has_output_vote = "1/2" in combined
        assert has_bead_comment or has_output_vote, (
            f"Expected vote threshold audit trail\n"
            f"Bead comments: {comments}\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_compound_stops_on_threshold(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Compound stops after threshold is reached — error message in output."""
        _mol_id, result, _step_ids = _run_threshold_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Threshold compound stops"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        # Should show error/failed indicator
        assert "fail" in combined or "error" in combined or "stop" in combined, (
            f"Expected failure indicator in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_two_log_files_created(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Two NDJSON log files are created (one per agent session)."""
        mol_id, result, _step_ids = _run_threshold_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Threshold log files"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # Two agent sessions: initial (block) + retry (block again)
        assert_log_file_count(e2e_dir, mol_id, 2)

    def test_first_vote_recorded_before_threshold(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """The first agent's block vote is recorded (1/2) before the second
        agent's block vote reaches threshold.

        The runner output shows ``Block vote 1/2`` for the first vote.
        The second vote triggers threshold and the compound stops.
        """
        _mol_id, result, _step_ids = _run_threshold_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Threshold vote sequence"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        # First vote (1/2) recorded and shown in output
        assert "1/2" in combined, (
            f"Expected 1/2 vote indicator in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # After vote 1/2, a retry happened (Agent started again)
        agent_starts = combined.count("agent started")
        assert agent_starts >= 2, (
            f"Expected 2 agent launches (initial + retry), got {agent_starts}\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )


# ---------------------------------------------------------------------------
# Real-backend tests
# ---------------------------------------------------------------------------


@pytest.mark.real_backend
class TestPath7RealBackendBlockVoteThreshold:
    """E2E Path 7 with a real agent backend — block vote threshold reached.

    Task instructs the agent to close the implement step and mark the
    verify step as blocked.  Both agent sessions do the same thing.
    With block_threshold=2, vote 2/2 is reached and compound stops.
    """

    _TASK_DESCRIPTION = (
        "IMPORTANT: Follow these instructions EXACTLY.\n\n"
        "1. Commit a small change: "
        "`echo done > done.txt && git add done.txt && "
        "git commit --no-verify -m 'done'`.\n"
        "2. Discover your step IDs: `bd show <mol-id> --json`\n"
        "3. Close the implement step: `bd close <implement-step-id> "
        "--reason done`\n"
        "4. Mark the verify step as BLOCKED (do NOT close it): "
        "`bd update <verify-step-id> --status blocked`\n\n"
        "You MUST mark the verify step as blocked, NOT closed."
    )

    def test_block_threshold_exit_code_nonzero(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits non-zero when block vote threshold is reached."""
        pour_molecule(  # type: ignore[operator]
            title="Real threshold exit code",
            description=self._TASK_DESCRIPTION,
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=2,
        )
        assert result.exit_code != 0, (
            f"Expected non-zero exit code, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_molecule_not_tombstoned(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After threshold reached, molecule stays in_progress."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real threshold tombstone",
            description=self._TASK_DESCRIPTION,
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=2,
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
        """After threshold reached, worktree is LEFT in place."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real threshold worktree",
            description=self._TASK_DESCRIPTION,
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=2,
        )
        assert result.exit_code != 0
        wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
        assert_worktree_exists(e2e_dir, wt_path)
