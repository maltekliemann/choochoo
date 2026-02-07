"""Backend implementations for Choo Choo Ralph runner.

Provides a registry for looking up backend classes by name.
"""

from __future__ import annotations

import logging

from choochoo.backend import Backend

logger = logging.getLogger(__name__)
from choochoo.backends.claude import ClaudeBackend
from choochoo.backends.codex import CodexBackend
from choochoo.backends.cursor import CursorBackend

__all__ = ["ClaudeBackend", "CodexBackend", "CursorBackend", "get_backend"]

_REGISTRY: dict[str, type[Backend]] = {
    "claude": ClaudeBackend,
    "codex": CodexBackend,
    "cursor": CursorBackend,
}


def get_backend(name: str) -> Backend:
    """Return a backend instance for the given *name*.

    Args:
        name: Backend identifier (e.g. ``"claude"``, ``"cursor"``).

    Returns:
        An instance of the requested backend.

    Raises:
        ValueError: If *name* does not match a registered backend.
    """
    cls = _REGISTRY.get(name)
    if cls is None:
        available = ", ".join(sorted(_REGISTRY))
        raise ValueError(f"Unknown backend {name!r}. Available backends: {available}")
    logger.debug("Instantiating backend: %s", name)
    return cls()
