"""Tests for Step domain model and state transitions."""

import pytest

from choochoo.domain.status import Status
from choochoo.domain.step import InvalidTransitionError, Step


class TestStepConstruction:
    def test_default_status_is_open(self) -> None:
        step = Step(step_id="s-1", title="Do the thing")
        assert step.status is Status.OPEN

    def test_default_close_reason_is_none(self) -> None:
        step = Step(step_id="s-1", title="Do the thing")
        assert step.close_reason is None

    def test_fields_stored(self) -> None:
        step = Step(
            step_id="s-42",
            title="My step",
            status=Status.BLOCKED,
            close_reason="reason",
        )
        assert step.step_id == "s-42"
        assert step.title == "My step"
        assert step.status is Status.BLOCKED
        assert step.close_reason == "reason"


class TestValidTransitions:
    def test_open_to_in_progress(self) -> None:
        step = Step(step_id="s-1", title="t")
        step.transition(Status.IN_PROGRESS)
        assert step.status is Status.IN_PROGRESS

    def test_in_progress_to_closed(self) -> None:
        step = Step(step_id="s-1", title="t", status=Status.IN_PROGRESS)
        step.transition(Status.CLOSED, close_reason="done")
        assert step.status is Status.CLOSED
        assert step.close_reason == "done"

    def test_in_progress_to_blocked(self) -> None:
        step = Step(step_id="s-1", title="t", status=Status.IN_PROGRESS)
        step.transition(Status.BLOCKED)
        assert step.status is Status.BLOCKED

    def test_in_progress_to_deferred(self) -> None:
        step = Step(step_id="s-1", title="t", status=Status.IN_PROGRESS)
        step.transition(Status.DEFERRED)
        assert step.status is Status.DEFERRED

    def test_closed_to_open(self) -> None:
        step = Step(step_id="s-1", title="t", status=Status.CLOSED, close_reason="done")
        step.transition(Status.OPEN)
        assert step.status is Status.OPEN
        assert step.close_reason is None

    def test_blocked_to_open(self) -> None:
        step = Step(step_id="s-1", title="t", status=Status.BLOCKED)
        step.transition(Status.OPEN)
        assert step.status is Status.OPEN

    def test_deferred_to_open(self) -> None:
        step = Step(step_id="s-1", title="t", status=Status.DEFERRED)
        step.transition(Status.OPEN)
        assert step.status is Status.OPEN


class TestInvalidTransitions:
    @pytest.mark.parametrize(
        ("from_status", "to_status"),
        [
            (Status.OPEN, Status.CLOSED),
            (Status.OPEN, Status.BLOCKED),
            (Status.OPEN, Status.DEFERRED),
            (Status.OPEN, Status.OPEN),
            (Status.IN_PROGRESS, Status.OPEN),
            (Status.IN_PROGRESS, Status.IN_PROGRESS),
            (Status.CLOSED, Status.IN_PROGRESS),
            (Status.CLOSED, Status.BLOCKED),
            (Status.CLOSED, Status.DEFERRED),
            (Status.CLOSED, Status.CLOSED),
            (Status.BLOCKED, Status.IN_PROGRESS),
            (Status.BLOCKED, Status.CLOSED),
            (Status.BLOCKED, Status.DEFERRED),
            (Status.BLOCKED, Status.BLOCKED),
            (Status.DEFERRED, Status.IN_PROGRESS),
            (Status.DEFERRED, Status.CLOSED),
            (Status.DEFERRED, Status.BLOCKED),
            (Status.DEFERRED, Status.DEFERRED),
        ],
    )
    def test_invalid_transition_raises(
        self, from_status: Status, to_status: Status
    ) -> None:
        step = Step(step_id="s-1", title="t", status=from_status)
        with pytest.raises(InvalidTransitionError) as exc_info:
            step.transition(to_status)
        assert exc_info.value.from_status is from_status
        assert exc_info.value.to_status is to_status


class TestCloseReasonBehaviour:
    def test_close_reason_set_on_close(self) -> None:
        step = Step(step_id="s-1", title="t", status=Status.IN_PROGRESS)
        step.transition(Status.CLOSED, close_reason="all done")
        assert step.close_reason == "all done"

    def test_close_reason_none_when_not_provided(self) -> None:
        step = Step(step_id="s-1", title="t", status=Status.IN_PROGRESS)
        step.transition(Status.CLOSED)
        assert step.close_reason is None

    def test_close_reason_cleared_on_reopen(self) -> None:
        step = Step(step_id="s-1", title="t", status=Status.CLOSED, close_reason="done")
        step.transition(Status.OPEN)
        assert step.close_reason is None


class TestInvalidTransitionError:
    def test_is_value_error(self) -> None:
        assert issubclass(InvalidTransitionError, ValueError)

    def test_message_contains_statuses(self) -> None:
        err = InvalidTransitionError(Status.OPEN, Status.CLOSED)
        assert "open" in str(err)
        assert "closed" in str(err)

    def test_attributes_stored(self) -> None:
        err = InvalidTransitionError(Status.BLOCKED, Status.DEFERRED)
        assert err.from_status is Status.BLOCKED
        assert err.to_status is Status.DEFERRED


class TestHappyPathSequence:
    def test_full_happy_path(self) -> None:
        """open → in_progress → closed"""
        step = Step(step_id="s-1", title="Happy step")
        step.transition(Status.IN_PROGRESS)
        step.transition(Status.CLOSED, close_reason="success")
        assert step.status is Status.CLOSED
        assert step.close_reason == "success"

    def test_reopen_after_close(self) -> None:
        """open → in_progress → closed → open → in_progress → closed"""
        step = Step(step_id="s-1", title="Reopened step")
        step.transition(Status.IN_PROGRESS)
        step.transition(Status.CLOSED, close_reason="first pass")
        step.transition(Status.OPEN)
        step.transition(Status.IN_PROGRESS)
        step.transition(Status.CLOSED, close_reason="second pass")
        assert step.status is Status.CLOSED
        assert step.close_reason == "second pass"

    def test_block_then_reopen(self) -> None:
        """open → in_progress → blocked → open → in_progress → closed"""
        step = Step(step_id="s-1", title="Blocked step")
        step.transition(Status.IN_PROGRESS)
        step.transition(Status.BLOCKED)
        step.transition(Status.OPEN)
        step.transition(Status.IN_PROGRESS)
        step.transition(Status.CLOSED)
        assert step.status is Status.CLOSED

    def test_defer_then_reopen(self) -> None:
        """open → in_progress → deferred → open → in_progress → closed"""
        step = Step(step_id="s-1", title="Deferred step")
        step.transition(Status.IN_PROGRESS)
        step.transition(Status.DEFERRED)
        step.transition(Status.OPEN)
        step.transition(Status.IN_PROGRESS)
        step.transition(Status.CLOSED)
        assert step.status is Status.CLOSED
