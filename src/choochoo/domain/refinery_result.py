"""RefineryResult domain model — outcome of molecule refinement."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Union


@dataclass(frozen=True)
class Merged:
    """Refinement succeeded — changes merged."""

    commit_sha: str


@dataclass(frozen=True)
class MergeConflict:
    """Refinement failed due to a merge conflict."""

    error: str


@dataclass(frozen=True)
class RebaseConflict:
    """Refinement failed because the trivial rebase had conflicts."""

    error: str


RefineryResult = Union[Merged, MergeConflict, RebaseConflict]
