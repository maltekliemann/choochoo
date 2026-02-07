"""Iteration result data model for runner-driven orchestration."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

logger = logging.getLogger(__name__)


class Outcome(Enum):
    """Possible outcomes of a single runner iteration."""

    DONE = "done"
    NOT_DONE = "not_done"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class IterationResult:
    """Structured result the agent writes before exiting.

    The runner reads this from ``iteration-result-{bead_id}.json`` after
    the agent subprocess exits. It is the **source of truth** for whether
    the iteration succeeded — not the subprocess exit code.
    """

    bead_id: str
    outcome: Outcome
    steps_completed: list[str] = field(default_factory=list)
    files_changed: list[str] = field(default_factory=list)
    commit_message: str = ""
    notes: str = ""

    @classmethod
    def from_file(cls, path: Path) -> IterationResult | None:
        """Parse a result JSON file.

        Returns ``None`` if the file is missing or contains invalid JSON.
        Raises ``ValueError`` for structurally valid JSON with bad field
        values (e.g. unknown outcome).
        """
        if not path.is_file():
            logger.warning("Result file not found: %s", path)
            return None

        try:
            text = path.read_text(encoding="utf-8")
            data = json.loads(text)
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Failed to read result file %s: %s", path, exc)
            return None

        if not isinstance(data, dict):
            logger.warning(
                "Result file %s: expected JSON object, got %s", path, type(data).__name__
            )
            return None

        bead_id = data.get("bead_id")
        if not isinstance(bead_id, str) or not bead_id:
            raise ValueError(f"Result file {path}: missing or invalid 'bead_id'")

        outcome_raw = data.get("outcome")
        try:
            outcome = Outcome(outcome_raw)
        except ValueError:
            raise ValueError(
                f"Result file {path}: unknown outcome {outcome_raw!r}; "
                f"expected one of {[o.value for o in Outcome]}"
            ) from None

        steps_completed = data.get("steps_completed", [])
        if not isinstance(steps_completed, list):
            steps_completed = []

        files_changed = data.get("files_changed", [])
        if not isinstance(files_changed, list):
            files_changed = []

        commit_message = data.get("commit_message", "")
        if not isinstance(commit_message, str):
            commit_message = str(commit_message)

        notes = data.get("notes", "")
        if not isinstance(notes, str):
            notes = str(notes)

        return cls(
            bead_id=bead_id,
            outcome=outcome,
            steps_completed=[str(s) for s in steps_completed],
            files_changed=[str(f) for f in files_changed],
            commit_message=commit_message,
            notes=notes,
        )

    @staticmethod
    def result_path(result_dir: str | Path, bead_id: str) -> Path:
        """Return the canonical result file path for a given bead ID."""
        return Path(result_dir) / f"iteration-result-{bead_id}.json"
