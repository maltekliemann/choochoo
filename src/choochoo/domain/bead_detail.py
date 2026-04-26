"""Bead detail and dependency domain models for bd show output."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Dependency:
    """A single dependency relationship between beads."""

    bead_id: str
    dependency_type: str


@dataclass(frozen=True)
class BeadDetail:
    """Full detail of a bead as returned by ``bd show``.

    Includes dependency/dependent relationships so the application layer
    can resolve ordering and parentage without a second round-trip.
    """

    bead_id: str
    title: str
    status: str
    description: str = ""
    acceptance_criteria: str = ""
    assignee: str = ""
    issue_type: str = ""
    dependencies: list[Dependency] = field(default_factory=list)
    dependents: list[Dependency] = field(default_factory=list)

    _CHAIN_DEP_TYPES = frozenset(("blocks", "needs"))

    @property
    def step_dependents(self) -> list[Dependency]:
        """Dependents that are child steps (not inter-molecule chain links)."""
        return [
            d for d in self.dependents if d.dependency_type not in self._CHAIN_DEP_TYPES
        ]

    @property
    def step_count(self) -> int:
        """Number of child step dependents."""
        return len(self.step_dependents)
