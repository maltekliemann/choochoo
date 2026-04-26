"""Status enum and failure keywords for the Choo Choo domain layer."""

from enum import Enum


class Status(Enum):
    """Unified status enum for molecules and steps."""

    OPEN = "open"
    IN_PROGRESS = "in_progress"
    BLOCKED = "blocked"
    DEFERRED = "deferred"
    CLOSED = "closed"

    @classmethod
    def molecule_statuses(cls) -> frozenset["Status"]:
        """Return the subset of statuses valid for molecules."""
        return frozenset({cls.OPEN, cls.IN_PROGRESS, cls.CLOSED})

    @classmethod
    def step_statuses(cls) -> frozenset["Status"]:
        """Return the subset of statuses valid for steps."""
        return frozenset(
            {cls.OPEN, cls.IN_PROGRESS, cls.BLOCKED, cls.DEFERRED, cls.CLOSED}
        )

    @classmethod
    def from_string(cls, value: str) -> "Status":
        """Parse a status from a string, case-insensitively."""
        normalised = value.strip().lower()
        for member in cls:
            if member.value == normalised:
                return member
        raise ValueError(f"Invalid status: {value!r}")


FAILURE_KEYWORDS: frozenset[str] = frozenset(
    {"blocked", "escalated", "deferred", "abandoned", "error", "timeout"}
)


def is_failure_keyword(word: str) -> bool:
    """Check whether a word is a failure keyword (case-insensitive)."""
    return word.strip().lower() in FAILURE_KEYWORDS
