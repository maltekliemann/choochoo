"""Molecule domain model with lifecycle and claimability."""

from __future__ import annotations

from dataclasses import dataclass, field

from choochoo.domain.status import Status, is_failure_keyword
from choochoo.domain.step import Step


@dataclass
class Molecule:
    """A work molecule composed of steps, with lifecycle and claimability rules."""

    root_id: str
    title: str
    status: Status = Status.OPEN
    assignee: str | None = None
    description: str = ""
    acceptance_criteria: str = ""
    steps: list[Step] = field(default_factory=list)

    @property
    def is_complete(self) -> bool:
        """True when every step is closed."""
        if not self.steps:
            return False
        return all(s.status is Status.CLOSED for s in self.steps)

    @property
    def is_partially_complete(self) -> bool:
        """True when at least one step is closed but not all."""
        if not self.steps:
            return False
        closed = sum(1 for s in self.steps if s.status is Status.CLOSED)
        return 0 < closed < len(self.steps)

    @property
    def is_blocked(self) -> bool:
        """True when any step is blocked or deferred."""
        return any(s.status in (Status.BLOCKED, Status.DEFERRED) for s in self.steps)

    @property
    def has_failure_keywords(self) -> bool:
        """True when any closed step has a close_reason matching a failure keyword."""
        return any(
            s.close_reason is not None and is_failure_keyword(s.close_reason)
            for s in self.steps
        )

    def is_claimable(self, *, recover: bool = False) -> bool:
        """Check whether this molecule can be claimed.

        Claimability rules:
        (a) status=open AND not blocked AND assignee is empty, OR
        (b) status=in_progress AND recover flag set.
        """
        # Rule (a): open, not blocked, no assignee
        if self.status is Status.OPEN and not self.is_blocked and not self.assignee:
            return True

        # Rule (b): in-progress, recover flag (any assignee)
        if self.status is Status.IN_PROGRESS and recover:
            return True

        return False
