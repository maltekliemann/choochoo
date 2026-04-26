"""Tests for Molecule domain model — lifecycle and claimability."""

import pytest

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


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


class TestMoleculeConstruction:
    def test_defaults(self) -> None:
        mol = Molecule(root_id="m-1", title="My mol")
        assert mol.root_id == "m-1"
        assert mol.title == "My mol"
        assert mol.status is Status.OPEN
        assert mol.assignee is None
        assert mol.description == ""
        assert mol.acceptance_criteria == ""
        assert mol.steps == []

    def test_all_fields(self) -> None:
        steps = [_step("s-1"), _step("s-2")]
        mol = Molecule(
            root_id="m-2",
            title="Full mol",
            status=Status.IN_PROGRESS,
            assignee="alice",
            description="desc",
            acceptance_criteria="AC",
            steps=steps,
        )
        assert mol.root_id == "m-2"
        assert mol.status is Status.IN_PROGRESS
        assert mol.assignee == "alice"
        assert mol.description == "desc"
        assert mol.acceptance_criteria == "AC"
        assert len(mol.steps) == 2


# ---------------------------------------------------------------------------
# is_complete
# ---------------------------------------------------------------------------


class TestIsComplete:
    def test_no_steps_is_not_complete(self) -> None:
        mol = Molecule(root_id="m-1", title="t")
        assert mol.is_complete is False

    def test_all_steps_closed(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            steps=[_closed_step("s-1"), _closed_step("s-2")],
        )
        assert mol.is_complete is True

    def test_one_open_step(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            steps=[_closed_step("s-1"), _step("s-2", status=Status.OPEN)],
        )
        assert mol.is_complete is False

    def test_single_closed_step(self) -> None:
        mol = Molecule(root_id="m-1", title="t", steps=[_closed_step("s-1")])
        assert mol.is_complete is True

    def test_one_in_progress_step(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            steps=[_closed_step("s-1"), _step("s-2", status=Status.IN_PROGRESS)],
        )
        assert mol.is_complete is False


# ---------------------------------------------------------------------------
# is_partially_complete
# ---------------------------------------------------------------------------


class TestIsPartiallyComplete:
    def test_no_steps(self) -> None:
        mol = Molecule(root_id="m-1", title="t")
        assert mol.is_partially_complete is False

    def test_none_closed(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            steps=[_step("s-1"), _step("s-2")],
        )
        assert mol.is_partially_complete is False

    def test_all_closed(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            steps=[_closed_step("s-1"), _closed_step("s-2")],
        )
        assert mol.is_partially_complete is False

    def test_some_closed(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            steps=[_closed_step("s-1"), _step("s-2")],
        )
        assert mol.is_partially_complete is True

    def test_single_open_step(self) -> None:
        mol = Molecule(root_id="m-1", title="t", steps=[_step("s-1")])
        assert mol.is_partially_complete is False

    def test_single_closed_step(self) -> None:
        mol = Molecule(root_id="m-1", title="t", steps=[_closed_step("s-1")])
        assert mol.is_partially_complete is False


# ---------------------------------------------------------------------------
# is_blocked
# ---------------------------------------------------------------------------


class TestIsBlocked:
    def test_no_steps(self) -> None:
        mol = Molecule(root_id="m-1", title="t")
        assert mol.is_blocked is False

    def test_no_blocked_steps(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            steps=[_step("s-1"), _closed_step("s-2")],
        )
        assert mol.is_blocked is False

    def test_one_blocked_step(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            steps=[_step("s-1", status=Status.BLOCKED), _step("s-2")],
        )
        assert mol.is_blocked is True

    def test_one_deferred_step(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            steps=[_step("s-1", status=Status.DEFERRED), _step("s-2")],
        )
        assert mol.is_blocked is True

    def test_blocked_and_deferred(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            steps=[
                _step("s-1", status=Status.BLOCKED),
                _step("s-2", status=Status.DEFERRED),
            ],
        )
        assert mol.is_blocked is True


# ---------------------------------------------------------------------------
# has_failure_keywords
# ---------------------------------------------------------------------------


class TestHasFailureKeywords:
    def test_no_steps(self) -> None:
        mol = Molecule(root_id="m-1", title="t")
        assert mol.has_failure_keywords is False

    def test_no_close_reasons(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            steps=[_closed_step("s-1"), _closed_step("s-2")],
        )
        assert mol.has_failure_keywords is False

    def test_non_failure_close_reason(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            steps=[_closed_step("s-1", close_reason="success")],
        )
        assert mol.has_failure_keywords is False

    @pytest.mark.parametrize(
        "keyword",
        ["blocked", "escalated", "deferred", "abandoned", "error", "timeout"],
    )
    def test_failure_keyword_detected(self, keyword: str) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            steps=[_closed_step("s-1", close_reason=keyword)],
        )
        assert mol.has_failure_keywords is True

    def test_failure_keyword_case_insensitive(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            steps=[_closed_step("s-1", close_reason="BLOCKED")],
        )
        assert mol.has_failure_keywords is True

    def test_mixed_reasons_one_failure(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            steps=[
                _closed_step("s-1", close_reason="success"),
                _closed_step("s-2", close_reason="timeout"),
            ],
        )
        assert mol.has_failure_keywords is True

    def test_open_step_with_no_close_reason(self) -> None:
        """Open steps have no close_reason; should not trigger."""
        mol = Molecule(
            root_id="m-1",
            title="t",
            steps=[_step("s-1")],
        )
        assert mol.has_failure_keywords is False


# ---------------------------------------------------------------------------
# is_claimable — Rule (a): status=open, not blocked, no assignee
# ---------------------------------------------------------------------------


class TestClaimableRuleA:
    def test_open_unblocked_unassigned(self) -> None:
        mol = Molecule(root_id="m-1", title="t", status=Status.OPEN)
        assert mol.is_claimable() is True

    def test_open_unblocked_unassigned_with_steps(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            status=Status.OPEN,
            steps=[_step("s-1"), _step("s-2")],
        )
        assert mol.is_claimable() is True

    def test_open_but_blocked(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            status=Status.OPEN,
            steps=[_step("s-1", status=Status.BLOCKED)],
        )
        assert mol.is_claimable() is False

    def test_open_but_deferred_step(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            status=Status.OPEN,
            steps=[_step("s-1", status=Status.DEFERRED)],
        )
        assert mol.is_claimable() is False

    def test_open_but_assigned(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            status=Status.OPEN,
            assignee="someone",
        )
        assert mol.is_claimable() is False

    def test_closed_not_claimable(self) -> None:
        mol = Molecule(root_id="m-1", title="t", status=Status.CLOSED)
        assert mol.is_claimable() is False

    def test_in_progress_not_claimable_without_recover(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            status=Status.IN_PROGRESS,
            assignee="ralph-choochoo",
        )
        assert mol.is_claimable() is False


# ---------------------------------------------------------------------------
# is_claimable — Rule (b): in_progress, assignee=ralph-choochoo, recover
# ---------------------------------------------------------------------------


class TestClaimableRuleB:
    def test_in_progress_ralph_recover(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            status=Status.IN_PROGRESS,
            assignee="ralph-choochoo",
        )
        assert mol.is_claimable(recover=True) is True

    def test_in_progress_ralph_no_recover(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            status=Status.IN_PROGRESS,
            assignee="ralph-choochoo",
        )
        assert mol.is_claimable(recover=False) is False

    def test_in_progress_different_assignee_recover(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            status=Status.IN_PROGRESS,
            assignee="someone-else",
        )
        assert mol.is_claimable(recover=True) is True

    def test_in_progress_no_assignee_recover(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            status=Status.IN_PROGRESS,
            assignee=None,
        )
        assert mol.is_claimable(recover=True) is True

    def test_open_ralph_recover_uses_rule_a(self) -> None:
        """Open + ralph + recover → rule (a) applies (assignee blocks it)."""
        mol = Molecule(
            root_id="m-1",
            title="t",
            status=Status.OPEN,
            assignee="ralph-choochoo",
        )
        assert mol.is_claimable(recover=True) is False

    def test_closed_ralph_recover(self) -> None:
        mol = Molecule(
            root_id="m-1",
            title="t",
            status=Status.CLOSED,
            assignee="ralph-choochoo",
        )
        assert mol.is_claimable(recover=True) is False


# ---------------------------------------------------------------------------
# Lifecycle integration
# ---------------------------------------------------------------------------


class TestLifecycleIntegration:
    def test_molecule_becomes_complete_when_all_steps_close(self) -> None:
        steps = [_step("s-1"), _step("s-2")]
        mol = Molecule(root_id="m-1", title="t", steps=steps)
        assert mol.is_complete is False
        assert mol.is_partially_complete is False

        steps[0].transition(Status.IN_PROGRESS)
        steps[0].transition(Status.CLOSED, close_reason="done")
        assert mol.is_partially_complete is True
        assert mol.is_complete is False

        steps[1].transition(Status.IN_PROGRESS)
        steps[1].transition(Status.CLOSED, close_reason="done")
        assert mol.is_complete is True
        assert mol.is_partially_complete is False

    def test_blocking_step_blocks_molecule(self) -> None:
        steps = [_step("s-1"), _step("s-2")]
        mol = Molecule(root_id="m-1", title="t", steps=steps)
        assert mol.is_blocked is False

        steps[0].transition(Status.IN_PROGRESS)
        steps[0].transition(Status.BLOCKED)
        assert mol.is_blocked is True

        steps[0].transition(Status.OPEN)
        assert mol.is_blocked is False

    def test_failure_keyword_emerges_on_close(self) -> None:
        steps = [_step("s-1")]
        mol = Molecule(root_id="m-1", title="t", steps=steps)
        assert mol.has_failure_keywords is False

        steps[0].transition(Status.IN_PROGRESS)
        steps[0].transition(Status.CLOSED, close_reason="timeout")
        assert mol.has_failure_keywords is True
