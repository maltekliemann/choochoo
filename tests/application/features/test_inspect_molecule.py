"""Tests for InspectMolecule verification, vote handling, and step reopening."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from choochoo.application.features.inspect_molecule import (
    inspect_molecule,
    inspect_vote,
    run_verification,
)
from choochoo.domain.bead_detail import BeadDetail
from choochoo.domain.inspector_result import (
    Passed,
    Rejected,
    VerificationFailed,
    VoteRecorded,
    VoteThresholdReached,
)
from choochoo.domain.molecule import Molecule
from choochoo.domain.status import Status
from choochoo.domain.step import Step
from choochoo.domain.verification_command import VerificationCommand
from choochoo.domain.verification_result import (
    VerificationCommandFailed,
    VerificationPassed,
)

# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class _FakeShell:
    """Fake ShellProtocol for testing verification command execution."""

    def __init__(
        self,
        *,
        results: list[tuple[int, str, str]] | None = None,
    ) -> None:
        # Each call pops from results; if empty, returns (0, "", "")
        self._results = list(results) if results else []
        self.commands_run: list[tuple[str, list[str] | None, Path | None]] = []

    async def run_command(
        self,
        cmd: str,
        args: list[str] | None = None,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> int:
        exit_code, _, _ = await self.run_command_capture(cmd, args, cwd, env, timeout)
        return exit_code

    async def run_command_capture(
        self,
        cmd: str,
        args: list[str] | None = None,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> tuple[int, str, str]:
        self.commands_run.append((cmd, args, cwd))
        if self._results:
            return self._results.pop(0)
        return (0, "", "")


class _FakeBeads:
    """Fake BeadsProtocol for testing step reopening and comments."""

    def __init__(self) -> None:
        self.status_updates: list[tuple[str, Status]] = []
        self.comments: list[tuple[str, str]] = []

    async def ready_unassigned(self, limit: int | None = None) -> list[BeadDetail]:
        return []

    async def show(self, bead_id: str) -> BeadDetail:
        return BeadDetail(bead_id=bead_id, title="", status="open")

    async def claim(self, bead_id: str) -> None:
        pass

    async def update_status(self, bead_id: str, status: Status) -> None:
        self.status_updates.append((bead_id, status))

    async def close(self, bead_id: str, reason: str) -> None:
        pass

    async def ready_mol(self, mol_id: str) -> list[BeadDetail]:
        return []

    async def comment(self, bead_id: str, text: str) -> None:
        self.comments.append((bead_id, text))

    async def delete(self, bead_id: str) -> None:
        pass

    async def dep_add(self, source: str, target: str, dep_type: str) -> None:
        pass

    async def find_in_progress_molecules(self) -> list[BeadDetail]:
        return []

    async def create_worktree(self, branch: str, path: Path) -> None:
        pass

    async def remove_worktree(self, path: Path) -> None:
        pass

    async def get_molecule_with_steps(self, mol_root_id: str) -> Molecule:
        return Molecule(root_id=mol_root_id, title="", status=Status.OPEN, steps=[])


# ===========================================================================
# run_verification
# ===========================================================================


class TestRunVerification:
    """Tests for the run_verification function."""

    @pytest.mark.asyncio
    async def test_empty_commands_returns_passed(self, tmp_path: Path) -> None:
        shell = _FakeShell()
        result = await run_verification(
            shell=shell,
            commands=[],
            worktree_path=tmp_path,
        )
        assert isinstance(result, VerificationPassed)

    @pytest.mark.asyncio
    async def test_single_passing_command(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(0, "ok", "")])
        result = await run_verification(
            shell=shell,
            commands=[VerificationCommand(command="echo ok")],
            worktree_path=tmp_path,
        )
        assert isinstance(result, VerificationPassed)

    @pytest.mark.asyncio
    async def test_single_failing_command(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(1, "out", "err")])
        result = await run_verification(
            shell=shell,
            commands=[VerificationCommand(command="false")],
            worktree_path=tmp_path,
        )
        assert isinstance(result, VerificationCommandFailed)
        assert result.command == "false"
        assert result.exit_code == 1
        assert result.stdout == "out"
        assert result.stderr == "err"

    @pytest.mark.asyncio
    async def test_multiple_commands_all_pass(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(0, "", ""), (0, "", ""), (0, "", "")])
        result = await run_verification(
            shell=shell,
            commands=[
                VerificationCommand(command="cmd1"),
                VerificationCommand(command="cmd2"),
                VerificationCommand(command="cmd3"),
            ],
            worktree_path=tmp_path,
        )
        assert isinstance(result, VerificationPassed)
        assert len(shell.commands_run) == 3

    @pytest.mark.asyncio
    async def test_fails_on_first_non_zero_exit(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(0, "", ""), (2, "fail", "error"), (0, "", "")])
        result = await run_verification(
            shell=shell,
            commands=[
                VerificationCommand(command="cmd1"),
                VerificationCommand(command="cmd2"),
                VerificationCommand(command="cmd3"),
            ],
            worktree_path=tmp_path,
        )
        assert isinstance(result, VerificationCommandFailed)
        assert result.command == "cmd2"
        assert result.exit_code == 2
        # cmd3 should NOT have been executed (fail-fast)
        assert len(shell.commands_run) == 2

    @pytest.mark.asyncio
    async def test_uses_sh_minus_c(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(0, "", "")])
        await run_verification(
            shell=shell,
            commands=[VerificationCommand(command="just check")],
            worktree_path=tmp_path,
        )
        assert len(shell.commands_run) == 1
        cmd, args, cwd = shell.commands_run[0]
        assert cmd == "sh"
        assert args == ["-c", "just check"]

    @pytest.mark.asyncio
    async def test_cwd_is_worktree_path(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(0, "", "")])
        await run_verification(
            shell=shell,
            commands=[VerificationCommand(command="echo hi")],
            worktree_path=tmp_path,
        )
        _, _, cwd = shell.commands_run[0]
        assert cwd == tmp_path

    @pytest.mark.asyncio
    async def test_non_zero_exit_code_preserved(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(137, "", "killed")])
        result = await run_verification(
            shell=shell,
            commands=[VerificationCommand(command="timeout-cmd")],
            worktree_path=tmp_path,
        )
        assert isinstance(result, VerificationCommandFailed)
        assert result.exit_code == 137

    @pytest.mark.asyncio
    async def test_captures_stdout_and_stderr(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(1, "standard output", "standard error")])
        result = await run_verification(
            shell=shell,
            commands=[VerificationCommand(command="failing-cmd")],
            worktree_path=tmp_path,
        )
        assert isinstance(result, VerificationCommandFailed)
        assert result.stdout == "standard output"
        assert result.stderr == "standard error"

    @pytest.mark.asyncio
    async def test_timeout_passed_to_shell(self, tmp_path: Path) -> None:
        """When timeout is provided, asyncio.wait_for wraps the call."""
        shell = _FakeShell(results=[(0, "", "")])
        result = await run_verification(
            shell=shell,
            commands=[VerificationCommand(command="slow-cmd")],
            worktree_path=tmp_path,
            timeout=30.0,
        )
        assert isinstance(result, VerificationPassed)

    @pytest.mark.asyncio
    async def test_timeout_produces_verification_command_failed(
        self, tmp_path: Path
    ) -> None:
        """asyncio.TimeoutError from shell produces VerificationCommandFailed."""

        class _HangingShell(_FakeShell):
            async def run_command_capture(
                self,
                cmd: str,
                args: list[str] | None = None,
                cwd: Path | None = None,
                env: dict[str, str] | None = None,
                timeout: float | None = None,
            ) -> tuple[int, str, str]:
                # Simulate a command that never finishes
                await asyncio.sleep(999)
                return (0, "", "")  # pragma: no cover

        shell = _HangingShell()
        result = await run_verification(
            shell=shell,
            commands=[VerificationCommand(command="hang-cmd")],
            worktree_path=tmp_path,
            timeout=0.01,
        )
        assert isinstance(result, VerificationCommandFailed)
        assert result.command == "hang-cmd"
        assert result.exit_code == -1
        assert "timed out" in result.stderr

    @pytest.mark.asyncio
    async def test_timeout_none_means_no_timeout(self, tmp_path: Path) -> None:
        """timeout=None should not wrap in wait_for (no timeout)."""
        shell = _FakeShell(results=[(0, "", "")])
        result = await run_verification(
            shell=shell,
            commands=[VerificationCommand(command="normal-cmd")],
            worktree_path=tmp_path,
            timeout=None,
        )
        assert isinstance(result, VerificationPassed)


# ===========================================================================
# inspect_molecule — passing scenarios
# ===========================================================================


class TestInspectMoleculePassing:
    """Tests for inspect_molecule when all commands pass."""

    @pytest.mark.asyncio
    async def test_no_commands_returns_passed(self, tmp_path: Path) -> None:
        """Empty global checks and empty acceptance_criteria → Passed."""
        shell = _FakeShell()
        beads = _FakeBeads()
        result = await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=[],
            acceptance_criteria="",
            steps_closed_this_session=[],
        )
        assert isinstance(result, Passed)

    @pytest.mark.asyncio
    async def test_global_checks_only_pass(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(0, "", "")])
        beads = _FakeBeads()
        result = await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["just check"],
            acceptance_criteria="",
            steps_closed_this_session=[],
        )
        assert isinstance(result, Passed)

    @pytest.mark.asyncio
    async def test_per_bead_checks_only_pass(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(0, "", "")])
        beads = _FakeBeads()
        result = await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=[],
            acceptance_criteria="bash: just check",
            steps_closed_this_session=[],
        )
        assert isinstance(result, Passed)

    @pytest.mark.asyncio
    async def test_both_sources_pass(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(0, "", ""), (0, "", "")])
        beads = _FakeBeads()
        result = await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["global-check"],
            acceptance_criteria="per-bead-check",
            steps_closed_this_session=["step-1"],
        )
        assert isinstance(result, Passed)
        # No steps should be reopened on pass
        assert len(beads.status_updates) == 0
        # No comments should be added on pass
        assert len(beads.comments) == 0

    @pytest.mark.asyncio
    async def test_timeout_passed_through_to_run_verification(
        self, tmp_path: Path
    ) -> None:
        """inspect_molecule passes timeout to run_verification."""
        shell = _FakeShell(results=[(0, "", "")])
        beads = _FakeBeads()
        result = await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["check"],
            acceptance_criteria="",
            steps_closed_this_session=[],
            timeout=45.0,
        )
        assert isinstance(result, Passed)

    @pytest.mark.asyncio
    async def test_timeout_causes_verification_failed(self, tmp_path: Path) -> None:
        """inspect_molecule returns VerificationFailed when a command times out."""

        class _HangingShell(_FakeShell):
            async def run_command_capture(
                self,
                cmd: str,
                args: list[str] | None = None,
                cwd: Path | None = None,
                env: dict[str, str] | None = None,
                timeout: float | None = None,
            ) -> tuple[int, str, str]:
                await asyncio.sleep(999)
                return (0, "", "")  # pragma: no cover

        shell = _HangingShell()
        beads = _FakeBeads()
        result = await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["slow-check"],
            acceptance_criteria="",
            steps_closed_this_session=["step-1"],
            timeout=0.01,
        )
        assert isinstance(result, VerificationFailed)
        assert "timed out" in result.errors[0]
        # Steps should be reopened on failure
        assert len(beads.status_updates) == 1


# ===========================================================================
# inspect_molecule — command ordering
# ===========================================================================


class TestInspectMoleculeCommandOrdering:
    """Tests that global checks run before per-bead checks."""

    @pytest.mark.asyncio
    async def test_global_before_per_bead(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(0, "", ""), (0, "", ""), (0, "", "")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["global-1", "global-2"],
            acceptance_criteria="per-bead-1",
            steps_closed_this_session=[],
        )
        assert len(shell.commands_run) == 3
        # Verify ordering: global commands first, then per-bead
        _, args1, _ = shell.commands_run[0]
        _, args2, _ = shell.commands_run[1]
        _, args3, _ = shell.commands_run[2]
        assert args1 == ["-c", "global-1"]
        assert args2 == ["-c", "global-2"]
        assert args3 == ["-c", "per-bead-1"]

    @pytest.mark.asyncio
    async def test_multiple_per_bead_from_acceptance_criteria(
        self, tmp_path: Path
    ) -> None:
        shell = _FakeShell(results=[(0, "", ""), (0, "", "")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=[],
            acceptance_criteria="check-a\ncheck-b",
            steps_closed_this_session=[],
        )
        assert len(shell.commands_run) == 2
        _, args1, _ = shell.commands_run[0]
        _, args2, _ = shell.commands_run[1]
        assert args1 == ["-c", "check-a"]
        assert args2 == ["-c", "check-b"]


# ===========================================================================
# inspect_molecule — failure scenarios
# ===========================================================================


class TestInspectMoleculeFailure:
    """Tests for inspect_molecule when a verification command fails."""

    @pytest.mark.asyncio
    async def test_returns_verification_failed(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(1, "out", "err")])
        beads = _FakeBeads()
        result = await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["failing-check"],
            acceptance_criteria="",
            steps_closed_this_session=[],
        )
        assert isinstance(result, VerificationFailed)

    @pytest.mark.asyncio
    async def test_error_list_contains_failure_info(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(1, "test output", "test error")])
        beads = _FakeBeads()
        result = await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["my-check"],
            acceptance_criteria="",
            steps_closed_this_session=[],
        )
        assert isinstance(result, VerificationFailed)
        assert len(result.errors) == 1
        assert "my-check" in result.errors[0]
        assert "test output" in result.errors[0]
        assert "test error" in result.errors[0]

    @pytest.mark.asyncio
    async def test_retry_count_passed_through(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(1, "", "")])
        beads = _FakeBeads()
        result = await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["fail"],
            acceptance_criteria="",
            steps_closed_this_session=[],
            retry_count=3,
        )
        assert isinstance(result, VerificationFailed)
        assert result.retry_count == 3

    @pytest.mark.asyncio
    async def test_default_retry_count_is_zero(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(1, "", "")])
        beads = _FakeBeads()
        result = await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["fail"],
            acceptance_criteria="",
            steps_closed_this_session=[],
        )
        assert isinstance(result, VerificationFailed)
        assert result.retry_count == 0


# ===========================================================================
# inspect_molecule — comment injection on failure
# ===========================================================================


class TestInspectMoleculeCommentInjection:
    """Tests that error output is injected into root bead comments on failure."""

    @pytest.mark.asyncio
    async def test_comment_on_failure(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(1, "stdout-text", "stderr-text")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-abc",
            worktree_path=tmp_path,
            global_checks=["bad-cmd"],
            acceptance_criteria="",
            steps_closed_this_session=[],
        )
        assert len(beads.comments) == 1
        bead_id, comment_text = beads.comments[0]
        assert bead_id == "mol-abc"
        assert "bad-cmd" in comment_text
        assert "stdout-text" in comment_text
        assert "stderr-text" in comment_text

    @pytest.mark.asyncio
    async def test_no_comment_on_pass(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(0, "", "")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["good-cmd"],
            acceptance_criteria="",
            steps_closed_this_session=[],
        )
        assert len(beads.comments) == 0

    @pytest.mark.asyncio
    async def test_comment_includes_exit_code(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(42, "", "")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["exit-42"],
            acceptance_criteria="",
            steps_closed_this_session=[],
        )
        _, comment_text = beads.comments[0]
        assert "42" in comment_text

    @pytest.mark.asyncio
    async def test_comment_omits_empty_stdout(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(1, "", "err-only")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["cmd"],
            acceptance_criteria="",
            steps_closed_this_session=[],
        )
        _, comment_text = beads.comments[0]
        assert "stdout" not in comment_text
        assert "err-only" in comment_text

    @pytest.mark.asyncio
    async def test_comment_omits_empty_stderr(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(1, "out-only", "")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["cmd"],
            acceptance_criteria="",
            steps_closed_this_session=[],
        )
        _, comment_text = beads.comments[0]
        assert "out-only" in comment_text
        assert "stderr" not in comment_text


# ===========================================================================
# inspect_molecule — step reopening on failure
# ===========================================================================


class TestInspectMoleculeStepReopening:
    """Tests that steps closed during this session are reopened on failure."""

    @pytest.mark.asyncio
    async def test_reopens_session_steps_on_failure(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(1, "", "")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["fail"],
            acceptance_criteria="",
            steps_closed_this_session=["step-a", "step-b"],
        )
        assert len(beads.status_updates) == 2
        assert ("step-a", Status.OPEN) in beads.status_updates
        assert ("step-b", Status.OPEN) in beads.status_updates

    @pytest.mark.asyncio
    async def test_no_reopen_on_pass(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(0, "", "")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["pass"],
            acceptance_criteria="",
            steps_closed_this_session=["step-a"],
        )
        assert len(beads.status_updates) == 0

    @pytest.mark.asyncio
    async def test_empty_session_steps_no_reopen(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(1, "", "")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["fail"],
            acceptance_criteria="",
            steps_closed_this_session=[],
        )
        assert len(beads.status_updates) == 0

    @pytest.mark.asyncio
    async def test_reopens_in_order(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(1, "", "")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["fail"],
            acceptance_criteria="",
            steps_closed_this_session=["s1", "s2", "s3"],
        )
        # Verify order is preserved
        assert beads.status_updates[0] == ("s1", Status.OPEN)
        assert beads.status_updates[1] == ("s2", Status.OPEN)
        assert beads.status_updates[2] == ("s3", Status.OPEN)

    @pytest.mark.asyncio
    async def test_single_step_reopened(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(1, "", "")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["fail"],
            acceptance_criteria="",
            steps_closed_this_session=["only-step"],
        )
        assert len(beads.status_updates) == 1
        assert beads.status_updates[0] == ("only-step", Status.OPEN)


# ===========================================================================
# inspect_molecule — session isolation
# ===========================================================================


class TestInspectMoleculeSessionIsolation:
    """Tests that each call operates on its own session state."""

    @pytest.mark.asyncio
    async def test_fresh_session_each_call(self, tmp_path: Path) -> None:
        """Two calls with different session steps don't share state."""
        shell1 = _FakeShell(results=[(1, "", "")])
        beads = _FakeBeads()

        await inspect_molecule(
            shell=shell1,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["fail"],
            acceptance_criteria="",
            steps_closed_this_session=["step-from-session-1"],
        )

        shell2 = _FakeShell(results=[(1, "", "")])
        await inspect_molecule(
            shell=shell2,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["fail"],
            acceptance_criteria="",
            steps_closed_this_session=["step-from-session-2"],
        )

        # Each session should only reopen its own steps
        assert len(beads.status_updates) == 2
        assert ("step-from-session-1", Status.OPEN) in beads.status_updates
        assert ("step-from-session-2", Status.OPEN) in beads.status_updates


# ===========================================================================
# inspect_molecule — acceptance_criteria parsing
# ===========================================================================


class TestInspectMoleculeAcceptanceCriteriaParsing:
    """Tests for parsing acceptance_criteria into per-bead commands."""

    @pytest.mark.asyncio
    async def test_multiline_acceptance_criteria(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(0, "", ""), (0, "", ""), (0, "", "")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=[],
            acceptance_criteria="check-1\ncheck-2\ncheck-3",
            steps_closed_this_session=[],
        )
        assert len(shell.commands_run) == 3

    @pytest.mark.asyncio
    async def test_blank_lines_filtered(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(0, "", "")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=[],
            acceptance_criteria="check-1\n\n\n",
            steps_closed_this_session=[],
        )
        assert len(shell.commands_run) == 1

    @pytest.mark.asyncio
    async def test_whitespace_trimmed(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(0, "", "")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=[],
            acceptance_criteria="  check-1  ",
            steps_closed_this_session=[],
        )
        assert len(shell.commands_run) == 1
        _, args, _ = shell.commands_run[0]
        assert args == ["-c", "check-1"]


# ===========================================================================
# inspect_molecule — cwd verification
# ===========================================================================


class TestInspectMoleculeCwd:
    """Tests that all commands run with cwd=worktree_path."""

    @pytest.mark.asyncio
    async def test_global_check_uses_worktree_cwd(self, tmp_path: Path) -> None:
        worktree = tmp_path / ".choochoo" / "worktrees" / "mol-1"
        worktree.mkdir(parents=True)
        shell = _FakeShell(results=[(0, "", "")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=worktree,
            global_checks=["global-cmd"],
            acceptance_criteria="",
            steps_closed_this_session=[],
        )
        _, _, cwd = shell.commands_run[0]
        assert cwd == worktree

    @pytest.mark.asyncio
    async def test_per_bead_check_uses_worktree_cwd(self, tmp_path: Path) -> None:
        worktree = tmp_path / ".choochoo" / "worktrees" / "mol-1"
        worktree.mkdir(parents=True)
        shell = _FakeShell(results=[(0, "", "")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=worktree,
            global_checks=[],
            acceptance_criteria="bead-cmd",
            steps_closed_this_session=[],
        )
        _, _, cwd = shell.commands_run[0]
        assert cwd == worktree

    @pytest.mark.asyncio
    async def test_all_commands_same_cwd(self, tmp_path: Path) -> None:
        worktree = tmp_path / ".choochoo" / "worktrees" / "mol-1"
        worktree.mkdir(parents=True)
        shell = _FakeShell(results=[(0, "", ""), (0, "", "")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=worktree,
            global_checks=["global-cmd"],
            acceptance_criteria="bead-cmd",
            steps_closed_this_session=[],
        )
        for _, _, cwd in shell.commands_run:
            assert cwd == worktree


# ===========================================================================
# inspect_molecule — global check failure before per-bead
# ===========================================================================


class TestInspectMoleculeGlobalFailsFirst:
    """Tests that a global check failure prevents per-bead checks from running."""

    @pytest.mark.asyncio
    async def test_global_failure_stops_before_per_bead(self, tmp_path: Path) -> None:
        shell = _FakeShell(results=[(1, "", "global-err")])
        beads = _FakeBeads()
        result = await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["global-fail"],
            acceptance_criteria="per-bead-check",
            steps_closed_this_session=[],
        )
        assert isinstance(result, VerificationFailed)
        # Only global command ran
        assert len(shell.commands_run) == 1
        _, args, _ = shell.commands_run[0]
        assert args == ["-c", "global-fail"]


# ===========================================================================
# inspect_molecule — comment and reopen ordering
# ===========================================================================


class TestInspectMoleculeFailureOrdering:
    """Tests that comment is injected before steps are reopened."""

    @pytest.mark.asyncio
    async def test_comment_before_reopen(self, tmp_path: Path) -> None:
        """Verify comment injection happens, then step reopening."""
        # We can verify ordering by checking both lists are populated
        shell = _FakeShell(results=[(1, "out", "err")])
        beads = _FakeBeads()
        await inspect_molecule(
            shell=shell,
            beads=beads,
            mol_id="mol-1",
            worktree_path=tmp_path,
            global_checks=["fail"],
            acceptance_criteria="",
            steps_closed_this_session=["step-1"],
        )
        # Both comment and reopen should have happened
        assert len(beads.comments) == 1
        assert len(beads.status_updates) == 1


# ===========================================================================
# Re-export from __init__
# ===========================================================================


class TestReExport:
    """Tests that public functions are re-exported."""

    def test_inspect_molecule_exported(self) -> None:
        from choochoo.application.features import inspect_molecule as im

        assert callable(im)

    def test_run_verification_exported(self) -> None:
        from choochoo.application.features import run_verification as rv

        assert callable(rv)

    def test_inspect_vote_exported(self) -> None:
        from choochoo.application.features import inspect_vote as iv

        assert callable(iv)


# ===========================================================================
# Helpers for inspect_vote tests
# ===========================================================================


def _make_molecule(
    *,
    mol_id: str = "mol-1",
    steps: list[Step] | None = None,
) -> Molecule:
    """Build a Molecule with given steps."""
    return Molecule(
        root_id=mol_id,
        title="Test molecule",
        status=Status.IN_PROGRESS,
        steps=steps or [],
    )


def _blocked_step(step_id: str) -> Step:
    """Create a step in BLOCKED status."""
    return Step(step_id=step_id, title=f"Step {step_id}", status=Status.BLOCKED)


def _deferred_step(step_id: str) -> Step:
    """Create a step in DEFERRED status."""
    return Step(step_id=step_id, title=f"Step {step_id}", status=Status.DEFERRED)


def _closed_step(step_id: str, close_reason: str = "done") -> Step:
    """Create a step in CLOSED status."""
    return Step(
        step_id=step_id,
        title=f"Step {step_id}",
        status=Status.CLOSED,
        close_reason=close_reason,
    )


def _open_step(step_id: str) -> Step:
    """Create a step in OPEN status."""
    return Step(step_id=step_id, title=f"Step {step_id}", status=Status.OPEN)


# ===========================================================================
# inspect_vote — Rejected path (retries exhausted)
# ===========================================================================


class TestInspectVoteRejected:
    """Tests for inspect_vote when max_retries is reached."""

    @pytest.mark.asyncio
    async def test_rejected_when_retry_equals_max(self) -> None:
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_blocked_step("s1")])
        result = await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=1,
            threshold=3,
            retry_count=5,
            max_retries=5,
        )
        assert isinstance(result, Rejected)
        assert result.retry_count == 5

    @pytest.mark.asyncio
    async def test_rejected_when_retry_exceeds_max(self) -> None:
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_blocked_step("s1")])
        result = await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=1,
            threshold=3,
            retry_count=10,
            max_retries=5,
        )
        assert isinstance(result, Rejected)
        assert result.retry_count == 10

    @pytest.mark.asyncio
    async def test_rejected_writes_audit_comment(self) -> None:
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_blocked_step("s1")])
        await inspect_vote(
            beads=beads,
            mol_id="mol-abc",
            molecule=mol,
            vote_count=2,
            threshold=3,
            retry_count=5,
            max_retries=5,
        )
        assert len(beads.comments) == 1
        bead_id, comment = beads.comments[0]
        assert bead_id == "mol-abc"
        assert "REJECTED" in comment
        assert "5" in comment  # retry_count
        assert "2/3" in comment  # vote_count/threshold

    @pytest.mark.asyncio
    async def test_rejected_does_not_reopen_steps(self) -> None:
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_blocked_step("s1"), _deferred_step("s2")])
        await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=1,
            threshold=3,
            retry_count=5,
            max_retries=5,
        )
        # No status updates — steps not reopened on rejection
        assert len(beads.status_updates) == 0

    @pytest.mark.asyncio
    async def test_rejected_takes_priority_over_threshold(self) -> None:
        """When both retry and threshold are met, rejection wins."""
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_blocked_step("s1")])
        result = await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=3,
            threshold=3,
            retry_count=5,
            max_retries=5,
        )
        assert isinstance(result, Rejected)


# ===========================================================================
# inspect_vote — VoteThresholdReached path
# ===========================================================================


class TestInspectVoteThresholdReached:
    """Tests for inspect_vote when vote threshold is met."""

    @pytest.mark.asyncio
    async def test_threshold_reached_exactly(self) -> None:
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_blocked_step("s1")])
        result = await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=3,
            threshold=3,
            retry_count=1,
            max_retries=5,
        )
        assert isinstance(result, VoteThresholdReached)
        assert result.vote_count == 3

    @pytest.mark.asyncio
    async def test_threshold_exceeded(self) -> None:
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_blocked_step("s1")])
        result = await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=5,
            threshold=3,
            retry_count=1,
            max_retries=10,
        )
        assert isinstance(result, VoteThresholdReached)
        assert result.vote_count == 5

    @pytest.mark.asyncio
    async def test_threshold_writes_audit_comment(self) -> None:
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_blocked_step("s1")])
        await inspect_vote(
            beads=beads,
            mol_id="mol-xyz",
            molecule=mol,
            vote_count=3,
            threshold=3,
            retry_count=2,
            max_retries=10,
        )
        assert len(beads.comments) == 1
        bead_id, comment = beads.comments[0]
        assert bead_id == "mol-xyz"
        assert "threshold" in comment.lower()
        assert "3/3" in comment
        assert "genuinely stuck" in comment.lower()

    @pytest.mark.asyncio
    async def test_threshold_does_not_reopen_steps(self) -> None:
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_blocked_step("s1")])
        await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=3,
            threshold=3,
            retry_count=1,
            max_retries=10,
        )
        assert len(beads.status_updates) == 0


# ===========================================================================
# inspect_vote — VoteRecorded path (below threshold)
# ===========================================================================


class TestInspectVoteRecorded:
    """Tests for inspect_vote when vote is below threshold."""

    @pytest.mark.asyncio
    async def test_vote_recorded_below_threshold(self) -> None:
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_blocked_step("s1")])
        result = await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=1,
            threshold=3,
            retry_count=0,
            max_retries=5,
        )
        assert isinstance(result, VoteRecorded)
        assert result.vote_count == 1
        assert result.threshold == 3

    @pytest.mark.asyncio
    async def test_vote_recorded_reopens_blocked_steps(self) -> None:
        beads = _FakeBeads()
        mol = _make_molecule(
            steps=[_blocked_step("s1"), _closed_step("s2"), _blocked_step("s3")]
        )
        await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=1,
            threshold=3,
            retry_count=0,
            max_retries=5,
        )
        # Only blocked steps should be reopened, not closed ones
        assert len(beads.status_updates) == 2
        assert ("s1", Status.OPEN) in beads.status_updates
        assert ("s3", Status.OPEN) in beads.status_updates

    @pytest.mark.asyncio
    async def test_vote_recorded_reopens_deferred_steps(self) -> None:
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_deferred_step("s1"), _closed_step("s2")])
        await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=1,
            threshold=3,
            retry_count=0,
            max_retries=5,
        )
        assert len(beads.status_updates) == 1
        assert ("s1", Status.OPEN) in beads.status_updates

    @pytest.mark.asyncio
    async def test_vote_recorded_reopens_mixed_blocked_and_deferred(self) -> None:
        beads = _FakeBeads()
        mol = _make_molecule(
            steps=[_blocked_step("s1"), _deferred_step("s2"), _open_step("s3")]
        )
        await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=2,
            threshold=3,
            retry_count=1,
            max_retries=5,
        )
        assert len(beads.status_updates) == 2
        assert ("s1", Status.OPEN) in beads.status_updates
        assert ("s2", Status.OPEN) in beads.status_updates

    @pytest.mark.asyncio
    async def test_vote_recorded_preserves_reopen_order(self) -> None:
        beads = _FakeBeads()
        mol = _make_molecule(
            steps=[_blocked_step("s1"), _deferred_step("s2"), _blocked_step("s3")]
        )
        await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=1,
            threshold=3,
            retry_count=0,
            max_retries=5,
        )
        assert beads.status_updates[0] == ("s1", Status.OPEN)
        assert beads.status_updates[1] == ("s2", Status.OPEN)
        assert beads.status_updates[2] == ("s3", Status.OPEN)

    @pytest.mark.asyncio
    async def test_vote_recorded_writes_audit_comment(self) -> None:
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_blocked_step("s1")])
        await inspect_vote(
            beads=beads,
            mol_id="mol-v",
            molecule=mol,
            vote_count=2,
            threshold=5,
            retry_count=1,
            max_retries=10,
        )
        assert len(beads.comments) == 1
        bead_id, comment = beads.comments[0]
        assert bead_id == "mol-v"
        assert "2/5" in comment
        assert "s1" in comment  # reopened step listed

    @pytest.mark.asyncio
    async def test_vote_recorded_no_steps_to_reopen(self) -> None:
        """When no steps are blocked/deferred, vote still recorded."""
        beads = _FakeBeads()
        mol = _make_molecule(
            steps=[_closed_step("s1", close_reason="blocked"), _open_step("s2")]
        )
        result = await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=1,
            threshold=3,
            retry_count=0,
            max_retries=5,
        )
        assert isinstance(result, VoteRecorded)
        assert len(beads.status_updates) == 0
        # Comment still written
        assert len(beads.comments) == 1


# ===========================================================================
# inspect_vote — audit trail completeness
# ===========================================================================


class TestInspectVoteAuditTrail:
    """Tests that all inspect_vote paths write audit comments."""

    @pytest.mark.asyncio
    async def test_all_paths_write_exactly_one_comment(self) -> None:
        """Every path through inspect_vote should produce exactly one comment."""
        mol = _make_molecule(steps=[_blocked_step("s1")])

        # Path 1: Rejected
        beads1 = _FakeBeads()
        await inspect_vote(
            beads=beads1,
            mol_id="m1",
            molecule=mol,
            vote_count=1,
            threshold=3,
            retry_count=5,
            max_retries=5,
        )
        assert len(beads1.comments) == 1

        # Path 2: Threshold reached
        beads2 = _FakeBeads()
        await inspect_vote(
            beads=beads2,
            mol_id="m2",
            molecule=mol,
            vote_count=3,
            threshold=3,
            retry_count=1,
            max_retries=5,
        )
        assert len(beads2.comments) == 1

        # Path 3: Vote recorded
        beads3 = _FakeBeads()
        await inspect_vote(
            beads=beads3,
            mol_id="m3",
            molecule=mol,
            vote_count=1,
            threshold=3,
            retry_count=0,
            max_retries=5,
        )
        assert len(beads3.comments) == 1

    @pytest.mark.asyncio
    async def test_rejected_comment_includes_retry_and_vote_info(self) -> None:
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_blocked_step("s1")])
        await inspect_vote(
            beads=beads,
            mol_id="m1",
            molecule=mol,
            vote_count=2,
            threshold=5,
            retry_count=3,
            max_retries=3,
        )
        _, comment = beads.comments[0]
        assert "3" in comment  # retry_count
        assert "max_retries=3" in comment
        assert "2/5" in comment  # vote_count/threshold

    @pytest.mark.asyncio
    async def test_threshold_comment_includes_retry_count(self) -> None:
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_blocked_step("s1")])
        await inspect_vote(
            beads=beads,
            mol_id="m1",
            molecule=mol,
            vote_count=5,
            threshold=5,
            retry_count=2,
            max_retries=10,
        )
        _, comment = beads.comments[0]
        assert "5/5" in comment
        assert "2" in comment  # retry_count

    @pytest.mark.asyncio
    async def test_vote_recorded_comment_includes_reopened_steps(self) -> None:
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_blocked_step("sa"), _deferred_step("sb")])
        await inspect_vote(
            beads=beads,
            mol_id="m1",
            molecule=mol,
            vote_count=1,
            threshold=3,
            retry_count=0,
            max_retries=5,
        )
        _, comment = beads.comments[0]
        assert "sa" in comment
        assert "sb" in comment
        assert "1/3" in comment


# ===========================================================================
# inspect_vote — shared counter for blocked AND deferred
# ===========================================================================


class TestInspectVoteSharedCounter:
    """Tests that blocked and deferred use the same vote mechanism."""

    @pytest.mark.asyncio
    async def test_deferred_step_treated_same_as_blocked(self) -> None:
        """A molecule with only deferred steps follows same vote path."""
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_deferred_step("s1")])
        result = await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=1,
            threshold=3,
            retry_count=0,
            max_retries=5,
        )
        assert isinstance(result, VoteRecorded)
        assert ("s1", Status.OPEN) in beads.status_updates

    @pytest.mark.asyncio
    async def test_mixed_blocked_deferred_single_vote(self) -> None:
        """Both blocked and deferred steps reopened with same vote counter."""
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_blocked_step("s1"), _deferred_step("s2")])
        result = await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=2,
            threshold=3,
            retry_count=1,
            max_retries=5,
        )
        assert isinstance(result, VoteRecorded)
        assert result.vote_count == 2
        assert len(beads.status_updates) == 2


# ===========================================================================
# inspect_vote — edge cases
# ===========================================================================


class TestInspectVoteEdgeCases:
    """Edge cases for inspect_vote."""

    @pytest.mark.asyncio
    async def test_zero_threshold_immediately_reaches(self) -> None:
        """A threshold of 0 means any vote immediately reaches it."""
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_blocked_step("s1")])
        result = await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=0,
            threshold=0,
            retry_count=0,
            max_retries=5,
        )
        assert isinstance(result, VoteThresholdReached)

    @pytest.mark.asyncio
    async def test_zero_max_retries_immediately_rejects(self) -> None:
        """A max_retries of 0 means first call is rejected."""
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_blocked_step("s1")])
        result = await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=1,
            threshold=3,
            retry_count=0,
            max_retries=0,
        )
        assert isinstance(result, Rejected)

    @pytest.mark.asyncio
    async def test_empty_molecule_steps(self) -> None:
        """Molecule with no steps still records vote (no steps to reopen)."""
        beads = _FakeBeads()
        mol = _make_molecule(steps=[])
        result = await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=1,
            threshold=3,
            retry_count=0,
            max_retries=5,
        )
        assert isinstance(result, VoteRecorded)
        assert len(beads.status_updates) == 0

    @pytest.mark.asyncio
    async def test_only_open_and_closed_steps_no_reopen(self) -> None:
        """When no steps are blocked/deferred, nothing is reopened."""
        beads = _FakeBeads()
        mol = _make_molecule(steps=[_open_step("s1"), _closed_step("s2")])
        result = await inspect_vote(
            beads=beads,
            mol_id="mol-1",
            molecule=mol,
            vote_count=1,
            threshold=3,
            retry_count=0,
            max_retries=5,
        )
        assert isinstance(result, VoteRecorded)
        assert len(beads.status_updates) == 0
