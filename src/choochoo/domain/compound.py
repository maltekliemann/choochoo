"""Compound domain model — a linear chain of molecules."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Compound:
    """A linear chain of molecule root IDs linked by dependency order.

    Each molecule blocks exactly one downstream molecule.  The cursor tracks
    the current position in the chain.
    """

    molecules: list[str] = field(default_factory=list)
    cursor_index: int = 0

    @property
    def current_molecule(self) -> str | None:
        """Return root ID at cursor, or None if chain is empty/complete."""
        if not self.molecules or self.cursor_index >= len(self.molecules):
            return None
        return self.molecules[self.cursor_index]

    @property
    def next_molecule(self) -> str | None:
        """Return the root ID after the cursor, or ``None`` if there is none."""
        next_idx = self.cursor_index + 1
        if not self.molecules or next_idx >= len(self.molecules):
            return None
        return self.molecules[next_idx]

    def advance_cursor(self) -> None:
        """Move the cursor forward by one position.

        Raises ``IndexError`` if the compound is already complete or empty.
        """
        if not self.molecules or self.cursor_index >= len(self.molecules):
            raise IndexError("Cannot advance cursor: compound is already complete")
        self.cursor_index += 1

    @property
    def is_complete(self) -> bool:
        """True when the cursor has moved past the last molecule."""
        if not self.molecules:
            return True
        return self.cursor_index >= len(self.molecules)

    @property
    def remaining_count(self) -> int:
        """Number of molecules from the cursor to the end (inclusive)."""
        if not self.molecules:
            return 0
        return max(0, len(self.molecules) - self.cursor_index)
