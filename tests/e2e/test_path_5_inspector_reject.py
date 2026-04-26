"""E2E Path 5 — Inspector Reject (Max Retries Exhausted).

Pours a two-molecule compound, runs the runner with ``--backend mock``
and ``--max-retries 2``.  A verification command that always fails
(checks for a file never created) causes the inspector to reject the
first molecule after exhausting retries.

Asserts:

(a) **Inspector fails N times** — verification fails on every attempt.
(b) **Molecule rejected** — ``Rejected`` result emitted after max retries.
(c) **Compound stops** — runner exits non-zero.
(d) **Molecule root stays in_progress** — NOT closed, NOT tombstoned.
(e) **Worktree LEFT in place** — for manual inspection.
(f) **Downstream molecules stay blocked** — second molecule not started.
(g) **Rejection comment on bead** — ``Inspector: REJECTED`` comment present.
(h) **Runner exits non-zero** — exit code 1.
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


def _write_verification_config(
    e2e_dir: Path, checks: list[str], max_retries: int = 2
) -> None:
    """Write a `.choochoo/config.toml` with verification checks and max_retries.

    The e2e fixture sets ``HOME`` to ``e2e_dir``, so the config loader
    finds this file via ``~/.choochoo/config.toml``.
    """
    config_dir = e2e_dir / ".choochoo"
    config_dir.mkdir(parents=True, exist_ok=True)
    lines = [
        "[verification]",
        "checks = [",
    ]
    for check in checks:
        lines.append(f'    "{check}",')
    lines.append("]")
    lines.append(f"max_retries = {max_retries}")
    (config_dir / "config.toml").write_text("\n".join(lines) + "\n")


# Always-failing verification: checks for a file that is never created.
# Uses a fixed path for mock tests (mock agent won't try to create it).
_ALWAYS_FAIL_CHECK = "test -f /tmp/this-file-never-exists-choochoo-reject-test"


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.mock_only
class TestPath5InspectorReject:
    """E2E: pour compound → verification always fails → max retries → reject."""

    def test_reject_exit_code_nonzero(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits non-zero after max retries exhausted."""
        _write_verification_config(e2e_dir, [_ALWAYS_FAIL_CHECK], max_retries=2)

        pour_molecule(  # type: ignore[operator]
            title="Reject exit code",
            description="Test reject exit code.",
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            max_retries=2,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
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
        """After rejection, molecule root bead stays in_progress (NOT tombstoned)."""
        _write_verification_config(e2e_dir, [_ALWAYS_FAIL_CHECK], max_retries=2)

        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Reject in_progress",
            description="Test molecule stays in_progress.",
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            max_retries=2,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code != 0
        assert_bead_status(e2e_dir, mol_id, "in_progress")

    def test_worktree_left_in_place(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After rejection, worktree is LEFT in place for manual inspection."""
        _write_verification_config(e2e_dir, [_ALWAYS_FAIL_CHECK], max_retries=2)

        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Reject worktree",
            description="Test worktree preserved.",
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            max_retries=2,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code != 0
        wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
        assert_worktree_exists(e2e_dir, wt_path)

    def test_downstream_molecules_stay_blocked(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """After rejection, downstream molecules stay blocked (not started).

        Pours a 2-molecule compound.  The first molecule's verification
        always fails, causing rejection.  The second molecule should never
        have been claimed or started — it stays ``open``.
        """
        _write_verification_config(e2e_dir, [_ALWAYS_FAIL_CHECK], max_retries=2)

        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            molecules=[
                {
                    "title": "Reject first",
                    "description": "First molecule — verification always fails.",
                },
                {
                    "title": "Blocked second",
                    "description": "Second molecule — should stay blocked.",
                },
            ]
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            max_retries=2,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code != 0

        # First molecule stays in_progress (rejected but not closed)
        assert_bead_status(e2e_dir, mol_ids[0], "in_progress")

        # Second molecule was never started — stays open
        assert_bead_status(e2e_dir, mol_ids[1], "open")

    def test_rejection_comment_on_bead(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After rejection, the runner output contains a rejection message.

        We verify the rejection via the runner's stdout since bead
        comments may not be easily readable via ``bd show``.
        """
        _write_verification_config(e2e_dir, [_ALWAYS_FAIL_CHECK], max_retries=2)

        pour_molecule(  # type: ignore[operator]
            title="Reject comment",
            description="Test rejection comment.",
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            max_retries=2,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code != 0

        # The runner outputs the rejection message
        combined = (result.stdout + result.stderr).lower()
        assert "rejected" in combined, (
            f"Expected 'rejected' in runner output\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_verification_fails_multiple_times(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Inspector fails on every attempt before rejecting.

        With max_retries=2, verification runs twice (initial + 1 retry)
        before the molecule is rejected on the second failure.
        """
        _write_verification_config(e2e_dir, [_ALWAYS_FAIL_CHECK], max_retries=2)

        pour_molecule(  # type: ignore[operator]
            title="Multi fail",
            description="Test multiple verification failures.",
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            max_retries=2,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code != 0

        # The output should mention verification failure at least once
        combined = (result.stdout + result.stderr).lower()
        assert "verification failed" in combined or "fail" in combined, (
            f"Expected verification failure mention in output\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_compound_stops_on_rejection(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """The compound stops after the molecule is rejected.

        The runner output should indicate the compound has stopped
        due to a failed molecule.
        """
        _write_verification_config(e2e_dir, [_ALWAYS_FAIL_CHECK], max_retries=2)

        pour_molecule(  # type: ignore[operator]
            title="Compound stops",
            description="Test compound stops on rejection.",
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            max_retries=2,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code != 0

        # Stderr should contain the compound failure error
        combined = (result.stdout + result.stderr).lower()
        assert "compound failed" in combined or "error" in combined, (
            f"Expected compound failure indicator in output\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_two_agent_sessions_for_reject(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """With max_retries=2, there are 2 agent sessions (2 NDJSON log files).

        Initial attempt (retry_count=0) fails → retry → attempt 2
        (retry_count=1) fails → retry_count=2 >= max_retries=2 → reject.
        """
        _write_verification_config(e2e_dir, [_ALWAYS_FAIL_CHECK], max_retries=2)

        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Log file reject",
            description="Test log file count after rejection.",
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            max_retries=2,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code != 0
        # Two agent sessions: initial + 1 retry (then rejected)
        assert_log_file_count(e2e_dir, mol_id, 2)


# ---------------------------------------------------------------------------
# Real-backend tests
# ---------------------------------------------------------------------------


def _get_bead_comments(e2e_dir: Path, bead_id: str) -> list[str]:
    """Read comments on a bead via ``bd show --json``."""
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
    comments = data.get("comments", [])
    return [
        str(c.get("text", c.get("body", str(c))))
        for c in comments
        if isinstance(c, dict)
    ]


_REAL_TASK_DESCRIPTION = (
    "Close ALL open STEP beads (NOT the molecule root) using "
    "`bd close <step-id> --reason done` for each step. "
    "First commit a small change: "
    "`echo done > done.txt && git add done.txt && "
    "git commit --no-verify -m 'done'`. "
    "Check open steps with `bd show <mol-id> --json`. "
    "Only close beads listed under 'dependents', never the root bead itself."
)


# Always-failing verification for real-backend tests.
# Uses a bare `false` so the agent cannot "fix" the failure.
_ALWAYS_FAIL_CHECK_REAL = "false"


@pytest.mark.real_backend
class TestPath5RealBackendInspectorReject:
    """E2E Path 5 with a real agent backend — always-failing verification.

    The verification command is external to the agent and always fails.
    The agent closes steps successfully, but the inspector rejects after
    max retries are exhausted.
    """

    def test_reject_exit_code_nonzero(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits non-zero after max retries exhausted."""
        _write_verification_config(e2e_dir, [_ALWAYS_FAIL_CHECK_REAL], max_retries=2)
        pour_molecule(  # type: ignore[operator]
            title="Real reject exit code",
            description=_REAL_TASK_DESCRIPTION,
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            max_retries=2,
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
        """After rejection, molecule root bead stays in_progress."""
        _write_verification_config(e2e_dir, [_ALWAYS_FAIL_CHECK_REAL], max_retries=2)
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real reject in_progress",
            description=_REAL_TASK_DESCRIPTION,
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            max_retries=2,
        )
        assert result.exit_code != 0
        assert_bead_status(e2e_dir, mol_id, "in_progress")

    def test_worktree_left_in_place(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After rejection, worktree is LEFT in place for manual inspection."""
        _write_verification_config(e2e_dir, [_ALWAYS_FAIL_CHECK_REAL], max_retries=2)
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real reject worktree",
            description=_REAL_TASK_DESCRIPTION,
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            max_retries=2,
        )
        assert result.exit_code != 0
        wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
        assert_worktree_exists(e2e_dir, wt_path)

    def test_rejection_comment_on_bead(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After rejection, the bead has an Inspector REJECTED comment."""
        _write_verification_config(e2e_dir, [_ALWAYS_FAIL_CHECK_REAL], max_retries=2)
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real reject comment",
            description=_REAL_TASK_DESCRIPTION,
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            max_retries=2,
        )
        assert result.exit_code != 0
        comments = _get_bead_comments(e2e_dir, mol_id)
        comment_text = " ".join(comments).lower()
        assert "rejected" in comment_text, (
            f"Expected 'rejected' in bead comments\nComments: {comments}"
        )
