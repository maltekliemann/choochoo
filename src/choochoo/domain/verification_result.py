"""VerificationResult domain model — outcome of running a verification command."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Union


@dataclass(frozen=True)
class VerificationPassed:
    """Verification command succeeded."""


@dataclass(frozen=True)
class VerificationCommandFailed:
    """Verification command failed."""

    command: str
    exit_code: int
    stdout: str
    stderr: str


VerificationResult = Union[VerificationPassed, VerificationCommandFailed]
