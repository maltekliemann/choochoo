"""VerificationCommand domain model — shell commands parsed from acceptance criteria."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class VerificationCommand:
    """A single shell command to be executed via ``sh -c``."""

    command: str

    @staticmethod
    def parse(acceptance_criteria: str) -> list[VerificationCommand]:
        """Parse newline-separated acceptance criteria into verification commands.

        Parsing rules:
        - Split on newlines
        - Trim whitespace from each line
        - Filter out empty lines
        """
        commands: list[VerificationCommand] = []
        for line in acceptance_criteria.split("\n"):
            stripped = line.strip()
            if stripped:
                commands.append(VerificationCommand(command=stripped))
        return commands
