"""Tests for ExitDiagnosis — all 7 evaluation rules."""

import pytest

from choochoo.domain.exit_diagnosis import ExitDiagnosis, diagnose_exit
from choochoo.domain.molecule import Molecule
from choochoo.domain.status import Status
from choochoo.domain.step import Step

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _step(
    sid: str = "s-1",
    status: Status = Status.OPEN,
    close_reason: str | None = None,
) -> Step:
    return Step(
        step_id=sid, title=f"Step {sid}", status=status, close_reason=close_reason
    )


def _closed_step(sid: str = "s-1", close_reason: str | None = None) -> Step:
    return _step(sid=sid, status=Status.CLOSED, close_reason=close_reason)


def _molecule_with_steps(*steps: Step) -> Molecule:
    return Molecule(root_id="m-1", title="test", steps=list(steps))


# ---------------------------------------------------------------------------
# Rule 1: SIGUSR1 + steps remaining → Handoff
# ---------------------------------------------------------------------------


class TestRule1Handoff:
    def test_sigusr1_with_open_steps(self) -> None:
        mol = _molecule_with_steps(_step("s-1"), _step("s-2"))
        result = diagnose_exit(
            sigusr1_received=True,
            exit_code=0,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.HANDOFF

    def test_sigusr1_with_partially_complete(self) -> None:
        mol = _molecule_with_steps(_closed_step("s-1"), _step("s-2"))
        result = diagnose_exit(
            sigusr1_received=True,
            exit_code=0,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.HANDOFF

    def test_sigusr1_all_complete_does_not_handoff(self) -> None:
        """SIGUSR1 but all steps closed → falls through to later rules."""
        mol = _molecule_with_steps(_closed_step("s-1"), _closed_step("s-2"))
        result = diagnose_exit(
            sigusr1_received=True,
            exit_code=0,
            timeout_flag=False,
            molecule=mol,
        )
        # All steps closed, no failure keywords → Completion (rule 6)
        assert result is ExitDiagnosis.COMPLETION

    def test_sigusr1_with_nonzero_exit_still_handoff(self) -> None:
        """SIGUSR1 takes priority over non-zero exit code."""
        mol = _molecule_with_steps(_step("s-1"))
        result = diagnose_exit(
            sigusr1_received=True,
            exit_code=1,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.HANDOFF


# ---------------------------------------------------------------------------
# Rule 2: Timeout flag → Timeout
# ---------------------------------------------------------------------------


class TestRule2Timeout:
    def test_timeout_flag_set(self) -> None:
        mol = _molecule_with_steps(_step("s-1"))
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=0,
            timeout_flag=True,
            molecule=mol,
        )
        assert result is ExitDiagnosis.TIMEOUT

    def test_timeout_with_nonzero_exit(self) -> None:
        """Timeout MUST be checked BEFORE non-zero exit."""
        mol = _molecule_with_steps(_step("s-1"))
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=137,
            timeout_flag=True,
            molecule=mol,
        )
        assert result is ExitDiagnosis.TIMEOUT

    def test_timeout_with_complete_molecule(self) -> None:
        mol = _molecule_with_steps(_closed_step("s-1"))
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=0,
            timeout_flag=True,
            molecule=mol,
        )
        assert result is ExitDiagnosis.TIMEOUT


# ---------------------------------------------------------------------------
# Rule 3: Non-zero exit → Crash
# ---------------------------------------------------------------------------


class TestRule3Crash:
    def test_nonzero_exit_code(self) -> None:
        mol = _molecule_with_steps(_step("s-1"))
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=1,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.CRASH

    def test_exit_code_137(self) -> None:
        mol = _molecule_with_steps(_step("s-1"))
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=137,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.CRASH

    def test_negative_exit_code(self) -> None:
        mol = _molecule_with_steps(_step("s-1"))
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=-1,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.CRASH


# ---------------------------------------------------------------------------
# Rule 4: Any step blocked or deferred → Blocked
# ---------------------------------------------------------------------------


class TestRule4BlockedSteps:
    def test_blocked_step(self) -> None:
        mol = _molecule_with_steps(_step("s-1", status=Status.BLOCKED))
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=0,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.BLOCKED

    def test_deferred_step(self) -> None:
        mol = _molecule_with_steps(_step("s-1", status=Status.DEFERRED))
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=0,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.BLOCKED

    def test_mixed_blocked_and_open(self) -> None:
        mol = _molecule_with_steps(
            _step("s-1", status=Status.BLOCKED),
            _step("s-2", status=Status.OPEN),
        )
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=0,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.BLOCKED


# ---------------------------------------------------------------------------
# Rule 5: All steps closed + failure keyword in close_reason → Blocked
# ---------------------------------------------------------------------------


class TestRule5FailureKeywords:
    def test_all_closed_with_failure_keyword(self) -> None:
        mol = _molecule_with_steps(
            _closed_step("s-1", close_reason="blocked"),
        )
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=0,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.BLOCKED

    def test_all_closed_mixed_reasons_one_failure(self) -> None:
        mol = _molecule_with_steps(
            _closed_step("s-1", close_reason="done"),
            _closed_step("s-2", close_reason="escalated"),
        )
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=0,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.BLOCKED

    def test_failure_keyword_case_insensitive(self) -> None:
        """Close reason matching is case-insensitive."""
        mol = _molecule_with_steps(
            _closed_step("s-1", close_reason="TIMEOUT"),
        )
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=0,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.BLOCKED

    @pytest.mark.parametrize(
        "keyword",
        ["blocked", "escalated", "deferred", "abandoned", "error", "timeout"],
    )
    def test_each_failure_keyword(self, keyword: str) -> None:
        mol = _molecule_with_steps(_closed_step("s-1", close_reason=keyword))
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=0,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.BLOCKED


# ---------------------------------------------------------------------------
# Rule 6: All steps closed, no failure keywords → Completion
# ---------------------------------------------------------------------------


class TestRule6Completion:
    def test_all_closed_no_failure(self) -> None:
        mol = _molecule_with_steps(
            _closed_step("s-1", close_reason="done"),
            _closed_step("s-2", close_reason="success"),
        )
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=0,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.COMPLETION

    def test_all_closed_no_close_reasons(self) -> None:
        mol = _molecule_with_steps(
            _closed_step("s-1"),
            _closed_step("s-2"),
        )
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=0,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.COMPLETION

    def test_single_closed_step(self) -> None:
        mol = _molecule_with_steps(_closed_step("s-1", close_reason="done"))
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=0,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.COMPLETION


# ---------------------------------------------------------------------------
# Rule 7: Exit 0 + steps remaining + none blocked + no SIGUSR1 → UnexpectedExit
# ---------------------------------------------------------------------------


class TestRule7UnexpectedExit:
    def test_exit_zero_steps_remaining(self) -> None:
        mol = _molecule_with_steps(_step("s-1"), _step("s-2"))
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=0,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.UNEXPECTED_EXIT

    def test_partially_complete_no_signal(self) -> None:
        mol = _molecule_with_steps(_closed_step("s-1"), _step("s-2"))
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=0,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.UNEXPECTED_EXIT

    def test_in_progress_step_no_signal(self) -> None:
        mol = _molecule_with_steps(_step("s-1", status=Status.IN_PROGRESS))
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=0,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.UNEXPECTED_EXIT


# ---------------------------------------------------------------------------
# Edge cases and priority ordering
# ---------------------------------------------------------------------------


class TestEdgeCases:
    def test_sigusr1_takes_priority_over_timeout(self) -> None:
        """Rule 1 beats Rule 2 when both signals present."""
        mol = _molecule_with_steps(_step("s-1"))
        result = diagnose_exit(
            sigusr1_received=True,
            exit_code=0,
            timeout_flag=True,
            molecule=mol,
        )
        assert result is ExitDiagnosis.HANDOFF

    def test_timeout_takes_priority_over_crash(self) -> None:
        """Rule 2 beats Rule 3 — killing agent on timeout produces non-zero exit."""
        mol = _molecule_with_steps(_step("s-1"))
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=137,
            timeout_flag=True,
            molecule=mol,
        )
        assert result is ExitDiagnosis.TIMEOUT

    def test_no_steps_molecule_is_unexpected_exit(self) -> None:
        """A molecule with no steps is not complete → UnexpectedExit."""
        mol = Molecule(root_id="m-1", title="t")
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=0,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.UNEXPECTED_EXIT

    def test_close_reason_not_a_keyword_is_completion(self) -> None:
        """Close reasons that don't match failure keywords → Completion."""
        mol = _molecule_with_steps(
            _closed_step("s-1", close_reason="finished successfully"),
        )
        result = diagnose_exit(
            sigusr1_received=False,
            exit_code=0,
            timeout_flag=False,
            molecule=mol,
        )
        assert result is ExitDiagnosis.COMPLETION
