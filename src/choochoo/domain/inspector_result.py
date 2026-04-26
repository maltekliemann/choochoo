"""InspectorResult domain model — outcome of molecule inspection."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Union


@dataclass(frozen=True)
class Passed:
    """Inspection passed — molecule is ready for processing."""


@dataclass(frozen=True)
class VerificationFailed:
    """Verification checks failed — may be retried."""

    errors: list[str]
    retry_count: int


@dataclass(frozen=True)
class Rejected:
    """Molecule rejected after exhausting retries."""

    retry_count: int


@dataclass(frozen=True)
class VoteRecorded:
    """A vote was recorded but threshold not yet reached."""

    vote_count: int
    threshold: int


@dataclass(frozen=True)
class VoteThresholdReached:
    """Vote threshold has been reached."""

    vote_count: int


InspectorResult = Union[
    Passed, VerificationFailed, Rejected, VoteRecorded, VoteThresholdReached
]
