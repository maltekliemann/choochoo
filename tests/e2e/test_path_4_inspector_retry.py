"""E2E Path 4 — Inspector Retry then Success.

Pours one molecule, runs the runner with ``--backend mock``.  The mock
agent closes all steps on both invocations.  A self-toggling verification
command fails on the first attempt (sentinel file ``../../.retry_done``
does not exist — relative to the worktree, this resolves to the repo
root).  On the first failure the command creates the sentinel, so the
second verification attempt succeeds.

Asserts:

(a) **Inspector fails first, reopens steps, injects error comment.**
(b) **Second attempt passes** — verification succeeds.
(c) **Molecule merges** — tombstoned after success.
(d) **Runner exit code 0.**
"""

from __future__ import annotations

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


def _write_verification_config(e2e_dir: Path, checks: list[str]) -> None:
    """Write a `.choochoo/config.toml` with verification checks.

    The e2e fixture sets ``HOME`` to ``e2e_dir``, so the config loader
    finds this file via ``~/.choochoo/config.toml``.
    """
    config_dir = e2e_dir / ".choochoo"
    config_dir.mkdir(parents=True, exist_ok=True)
    lines = ["[verification]", "checks = ["]
    for check in checks:
        lines.append(f'    "{check}",')
    lines.append("]")
    (config_dir / "config.toml").write_text("\n".join(lines) + "\n")


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.mock_only
class TestPath4InspectorRetry:
    """E2E: pour molecule → verification fails first → retry → success."""

    def test_retry_then_success_exit_code_zero(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits 0 after verification fails first but succeeds on retry."""
        # Verification command: fails if ../../.retry_done doesn't exist
        # (relative to worktree → repo root), creates it and exits 1.
        # On retry, file exists → exits 0.
        _write_verification_config(
            e2e_dir,
            [
                "if [ -f ../../.retry_done ]; then exit 0; "
                "else touch ../../.retry_done && exit 1; fi"
            ],
        )

        pour_molecule(  # type: ignore[operator]
            title="Inspector retry test",
            description="Test inspector retry.",
        )

        # Both invocations close all steps.  The "last-scenario-sticks"
        # semantics means the single scenario is reused for the retry.
        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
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

    def test_molecule_tombstoned_after_retry_success(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After retry+success, the molecule root bead is tombstoned."""
        _write_verification_config(
            e2e_dir,
            [
                "if [ -f ../../.retry_done ]; then exit 0; "
                "else touch ../../.retry_done && exit 1; fi"
            ],
        )

        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Tombstone retry",
            description="Test tombstone after retry.",
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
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

    def test_worktree_removed_after_retry_success(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After retry+success, worktree is cleaned up."""
        _write_verification_config(
            e2e_dir,
            [
                "if [ -f ../../.retry_done ]; then exit 0; "
                "else touch ../../.retry_done && exit 1; fi"
            ],
        )

        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="WT retry cleanup",
            description="Test worktree cleanup after retry.",
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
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

    def test_branch_removed_after_retry_success(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After retry+success, the choochoo/<mol_id> branch is deleted."""
        _write_verification_config(
            e2e_dir,
            [
                "if [ -f ../../.retry_done ]; then exit 0; "
                "else touch ../../.retry_done && exit 1; fi"
            ],
        )

        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Branch retry cleanup",
            description="Test branch cleanup after retry.",
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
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

    def test_inspector_shows_verification_failure_before_retry(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Inspector displays verification failure on the first attempt.

        After success the molecule is tombstoned, so we verify via the
        runner's stdout which prints the inspector failure message.
        """
        _write_verification_config(
            e2e_dir,
            [
                "if [ -f ../../.retry_done ]; then exit 0; "
                "else touch ../../.retry_done && exit 1; fi"
            ],
        )

        pour_molecule(  # type: ignore[operator]
            title="Error comment test",
            description="Test error comment injection.",
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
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
        # The inspector displays the verification failure in the runner output.
        combined = result.stdout.lower()
        assert "verification failed" in combined, (
            f"Expected 'Verification failed' in runner output\nstdout: {result.stdout}"
        )

    def test_steps_reopened_before_retry(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Steps are reopened after first verification failure so agent can redo them.

        We verify this indirectly: if steps were NOT reopened, the second
        agent invocation would have no steps to close, and the molecule
        would not complete.  The fact that exit code is 0 and the molecule
        is tombstoned confirms that steps were reopened and re-closed.
        """
        _write_verification_config(
            e2e_dir,
            [
                "if [ -f ../../.retry_done ]; then exit 0; "
                "else touch ../../.retry_done && exit 1; fi"
            ],
        )

        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Reopen steps test",
            description="Test step reopening.",
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {
                        "auto_close_steps": True,
                        "exit_code": 0,
                    },
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed — steps may not have been reopened for retry\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_bead_tombstoned(e2e_dir, mol_id)

    def test_verification_failure_shown_in_output(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """The verification failure is visible in runner output."""
        _write_verification_config(
            e2e_dir,
            [
                "if [ -f ../../.retry_done ]; then exit 0; "
                "else touch ../../.retry_done && exit 1; fi"
            ],
        )

        pour_molecule(  # type: ignore[operator]
            title="Output test",
            description="Test output visibility.",
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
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
        # Should show verification failure indicator and then success
        assert "fail" in combined or "error" in combined or "retry" in combined, (
            f"Expected verification failure mention in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_two_agent_sessions_for_retry(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Retry produces 2 NDJSON log files (one per agent session)."""
        from tests.e2e.conftest import assert_log_file_count

        _write_verification_config(
            e2e_dir,
            [
                "if [ -f ../../.retry_done ]; then exit 0; "
                "else touch ../../.retry_done && exit 1; fi"
            ],
        )

        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Log file retry",
            description="Test log file count after retry.",
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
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
        # Two agent sessions: initial + retry
        assert_log_file_count(e2e_dir, mol_id, 2)


# ---------------------------------------------------------------------------
# Real-backend tests
# ---------------------------------------------------------------------------

# Task: agent writes 'hello' to output.txt.  Verification: grep -q goodbye
# output.txt (fails first).  Inspector reopens steps + injects error comment
# mentioning "goodbye".  On retry, the agent reads the error, writes
# "goodbye", and verification passes.
_REAL_TASK_DESCRIPTION = (
    "You MUST complete both parts below.\n\n"
    "PART 1 — Write output:\n"
    "  Check for previous error comments with `bd show <mol-id> --json`.\n"
    "  If any comment mentions 'goodbye', write 'goodbye' to output.txt.\n"
    "  Otherwise write 'hello' to output.txt.\n"
    "  Commit: `git add output.txt && git commit --no-verify -m 'write output'`\n\n"
    "PART 2 — Close ALL open step beads (NOT the molecule root):\n"
    "  List steps with `bd show <mol-id> --json`.\n"
    "  For each bead listed under 'dependents', run:\n"
    "    `bd close <step-id> --reason done`\n"
    "  Only close dependents, never the root bead itself.\n"
    "  You are NOT done until all steps are closed."
)


@pytest.mark.real_backend
class TestPath4RealBackendInspectorRetry:
    """E2E Path 4 with a real agent backend — inspector retry.

    Agent writes 'hello' to output.txt.  Verification asserts 'goodbye'
    (fails).  Inspector reopens steps + error comment.  Agent adapts on
    retry, writes 'goodbye', verification passes.
    """

    def test_retry_then_success_exit_code_zero(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits 0 after verification fails first but succeeds on retry."""
        # Verification: grep for 'goodbye' in output.txt (relative to worktree)
        _write_verification_config(
            e2e_dir,
            ["grep -q goodbye output.txt"],
        )

        pour_molecule(  # type: ignore[operator]
            title="Real inspector retry",
            description=_REAL_TASK_DESCRIPTION,
        )

        result: RunResult = run_choochoo()  # type: ignore[operator]
        assert result.exit_code == 0, (
            f"Expected exit code 0, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_molecule_tombstoned_after_retry_success(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After retry+success, the molecule root bead is tombstoned."""
        _write_verification_config(
            e2e_dir,
            ["grep -q goodbye output.txt"],
        )

        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real retry tombstone",
            description=_REAL_TASK_DESCRIPTION,
        )

        result: RunResult = run_choochoo()  # type: ignore[operator]
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_bead_tombstoned(e2e_dir, mol_id)

    def test_worktree_removed_after_retry_success(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After retry+success, worktree is cleaned up."""
        _write_verification_config(
            e2e_dir,
            ["grep -q goodbye output.txt"],
        )

        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real retry WT cleanup",
            description=_REAL_TASK_DESCRIPTION,
        )

        result: RunResult = run_choochoo()  # type: ignore[operator]
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
        assert_worktree_removed(e2e_dir, wt_path)

    def test_verification_failure_shown_in_output(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """The verification failure is visible in runner output."""
        _write_verification_config(
            e2e_dir,
            ["grep -q goodbye output.txt"],
        )

        pour_molecule(  # type: ignore[operator]
            title="Real retry output",
            description=_REAL_TASK_DESCRIPTION,
        )

        result: RunResult = run_choochoo()  # type: ignore[operator]
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        assert "fail" in combined or "error" in combined or "retry" in combined, (
            f"Expected verification failure mention in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
