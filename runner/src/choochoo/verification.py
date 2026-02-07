"""Verification check abstraction and DSL parser for Choo Choo Ralph.

The runner executes verification checks at two points:

1. **Pre-flight health checks** — from ``choochoo.toml`` ``[health_check]``.
2. **Post-iteration verification** — global checks from config merged with
   per-task checks parsed from the bead's ``acceptance_criteria`` field.

Checks are specified using a simple colon-prefix DSL::

    bash: just check
    file_exists: runner/src/choochoo/verification.py
    file_not_exists: runner/src/choochoo/old_module.py
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from choochoo.subprocess_utils import run_command


@dataclass(frozen=True)
class VerificationResult:
    """Outcome of a single verification check."""

    passed: bool
    message: str
    check_name: str


class VerificationCheck(ABC):
    """A single verification check the runner can execute."""

    @abstractmethod
    async def run(self, cwd: str) -> VerificationResult:
        """Execute the check and return its result."""
        ...

    @abstractmethod
    def describe(self) -> str:
        """Human-readable description for error messages."""
        ...


class BashCheck(VerificationCheck):
    """Run a shell command. Passes if exit code == 0."""

    def __init__(self, command: str, timeout: float = 120.0) -> None:
        self._command = command
        self._timeout = timeout

    async def run(self, cwd: str) -> VerificationResult:
        # Split command string for shell execution via sh -c
        returncode, stdout, stderr = await run_command(
            ["sh", "-c", self._command],
            cwd=cwd,
            timeout=self._timeout,
        )
        output = (stderr or stdout).strip()
        return VerificationResult(
            passed=returncode == 0,
            message=output if output else f"exit code {returncode}",
            check_name=self.describe(),
        )

    def describe(self) -> str:
        return f"bash: {self._command}"


class FileExistsCheck(VerificationCheck):
    """Check that a file exists at the given path."""

    def __init__(self, path: str) -> None:
        self._path = path

    async def run(self, cwd: str) -> VerificationResult:
        full = Path(cwd) / self._path
        exists = full.is_file()
        return VerificationResult(
            passed=exists,
            message="" if exists else f"File not found: {self._path}",
            check_name=self.describe(),
        )

    def describe(self) -> str:
        return f"file_exists: {self._path}"


class FileNotExistsCheck(VerificationCheck):
    """Check that a file does NOT exist (for deletion tasks)."""

    def __init__(self, path: str) -> None:
        self._path = path

    async def run(self, cwd: str) -> VerificationResult:
        full = Path(cwd) / self._path
        absent = not full.exists()
        return VerificationResult(
            passed=absent,
            message="" if absent else f"File still exists: {self._path}",
            check_name=self.describe(),
        )

    def describe(self) -> str:
        return f"file_not_exists: {self._path}"


# ---------------------------------------------------------------------------
# DSL parser
# ---------------------------------------------------------------------------

# Matches known DSL prefixes, even if malformed.
_DSL_LIKE_PATTERN = re.compile(r"^(?P<check>bash|file_exists|file_not_exists):", re.IGNORECASE)

# Matches: check_type: args...
_DSL_PATTERN = re.compile(r"^(?P<check>\w+):\s+(?P<args>.+)$")


def parse_check(line: str, timeout: float = 120.0) -> VerificationCheck:
    """Parse a single DSL line into a VerificationCheck.

    Raises ``ValueError`` for unrecognised or malformed check specs.
    """
    match = _DSL_PATTERN.match(line.strip())
    if match is None:
        raise ValueError(f"Invalid check specification: {line!r}")

    check_type = match.group("check").lower()
    args_raw = match.group("args").strip()

    if check_type == "bash":
        if not args_raw:
            raise ValueError(f"bash check requires a command: {line!r}")
        return BashCheck(command=args_raw, timeout=timeout)

    if check_type == "file_exists":
        if not args_raw:
            raise ValueError(f"file_exists check requires a path: {line!r}")
        return FileExistsCheck(path=args_raw)

    if check_type == "file_not_exists":
        if not args_raw:
            raise ValueError(f"file_not_exists check requires a path: {line!r}")
        return FileNotExistsCheck(path=args_raw)

    raise ValueError(f"Unknown check type {check_type!r}: {line!r}")


def parse_acceptance_criteria(criteria: str, timeout: float = 120.0) -> list[VerificationCheck]:
    """Parse acceptance_criteria text into VerificationCheck instances.

    Each line is: ``check_type: args``.
    Lines starting with ``#`` are comments. Blank lines are skipped.
    Non-DSL lines (e.g. plain English criteria) are silently skipped.
    Known DSL-like lines are parsed strictly; malformed checks raise
    ``ValueError`` so callers can fail fast.
    """
    checks: list[VerificationCheck] = []
    for line_no, line in enumerate(criteria.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        # Parse known DSL-like lines strictly; plain text lines are ignored.
        if not _DSL_LIKE_PATTERN.match(stripped):
            continue

        try:
            checks.append(parse_check(stripped, timeout=timeout))
        except ValueError as exc:
            raise ValueError(
                f"Invalid verification DSL at line {line_no}: {stripped!r}: {exc}"
            ) from exc

    return checks
