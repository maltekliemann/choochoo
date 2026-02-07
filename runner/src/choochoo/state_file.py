"""State file management for inter-iteration context persistence."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

_HEADER_PATTERN = re.compile(
    r"<!--\s*choochoo-state"
    r"\s+commit:(?P<commit>\S+)"
    r"\s+timestamp:(?P<timestamp>\S+)"
    r"\s*-->"
)


@dataclass
class StateFile:
    """Represents the ``.choochoo/state.md`` file.

    The file has an HTML comment header that the runner manages
    (commit hash, timestamp) and a free-text markdown body that the
    agent maintains.

    File format::

        <!-- choochoo-state commit:abc1234 timestamp:2026-01-31T12:00:00Z -->

        ## Environment
        - venv: runner/.venv
        ...
    """

    commit_hash: str
    timestamp: str
    body: str

    @classmethod
    def read(cls, path: Path) -> StateFile | None:
        """Parse a state file from disk.

        Returns ``None`` if the file does not exist.
        Raises ``ValueError`` if the file exists but has no valid header.
        """
        if not path.is_file():
            return None

        text = path.read_text(encoding="utf-8")
        match = _HEADER_PATTERN.search(text)
        if match is None:
            raise ValueError(f"State file {path}: missing or invalid header")

        # Body is everything after the header line.
        header_end = match.end()
        body = text[header_end:].lstrip("\n")

        return cls(
            commit_hash=match.group("commit"),
            timestamp=match.group("timestamp"),
            body=body,
        )

    @classmethod
    def create_empty(cls, commit_hash: str) -> StateFile:
        """Create a new empty state file for the given commit."""
        return cls(
            commit_hash=commit_hash,
            timestamp=datetime.now(timezone.utc).isoformat(),
            body="",
        )

    def write(self, path: Path) -> None:
        """Write the state file to disk (header + body)."""
        path.parent.mkdir(parents=True, exist_ok=True)
        header = f"<!-- choochoo-state commit:{self.commit_hash} timestamp:{self.timestamp} -->"
        content = header + "\n"
        if self.body:
            content += "\n" + self.body
            if not content.endswith("\n"):
                content += "\n"
        path.write_text(content, encoding="utf-8")

    def update_commit_hash(self, path: Path, new_hash: str) -> None:
        """Update only the commit hash and timestamp in an existing file.

        Reads the current file, replaces the header, and writes it back.
        This preserves any body content the agent may have written.
        """
        if not path.is_file():
            logger.warning("State file not found for hash update: %s", path)
            return

        text = path.read_text(encoding="utf-8")
        new_ts = datetime.now(timezone.utc).isoformat()
        new_header = f"<!-- choochoo-state commit:{new_hash} timestamp:{new_ts} -->"

        new_text, count = _HEADER_PATTERN.subn(new_header, text, count=1)
        if count == 0:
            logger.warning("State file %s: no header found to update", path)
            return

        path.write_text(new_text, encoding="utf-8")
        self.commit_hash = new_hash
        self.timestamp = new_ts
