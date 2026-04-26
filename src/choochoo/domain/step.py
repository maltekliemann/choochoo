"""Step domain model with state transitions."""

from __future__ import annotations

from dataclasses import dataclass

from choochoo.domain.status import Status

# Valid (from_status, to_status) pairs for steps.
_VALID_TRANSITIONS: frozenset[tuple[Status, Status]] = frozenset(
    {
        (Status.OPEN, Status.IN_PROGRESS),
        (Status.IN_PROGRESS, Status.CLOSED),
        (Status.IN_PROGRESS, Status.BLOCKED),
        (Status.IN_PROGRESS, Status.DEFERRED),
        (Status.CLOSED, Status.OPEN),
        (Status.BLOCKED, Status.OPEN),
        (Status.DEFERRED, Status.OPEN),
    }
)


class InvalidTransitionError(ValueError):
    """Raised when a step status transition is not allowed."""

    def __init__(self, from_status: Status, to_status: Status) -> None:
        super().__init__(
            f"Invalid transition: {from_status.value!r} → {to_status.value!r}"
        )
        self.from_status = from_status
        self.to_status = to_status


@dataclass
class Step:
    """A single actionable step within a molecule."""

    step_id: str
    title: str
    status: Status = Status.OPEN
    close_reason: str | None = None

    def transition(self, to_status: Status, *, close_reason: str | None = None) -> None:
        """Transition this step to *to_status*, enforcing valid transitions.

        Raises ``InvalidTransitionError`` if the transition is not allowed.
        """
        if (self.status, to_status) not in _VALID_TRANSITIONS:
            raise InvalidTransitionError(self.status, to_status)
        self.status = to_status
        if to_status is Status.CLOSED:
            self.close_reason = close_reason
        elif to_status is Status.OPEN:
            self.close_reason = None
