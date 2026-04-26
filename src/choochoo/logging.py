"""Logging infrastructure for the Choo Choo runner.

Two independent concerns:

1. **NDJSON log files** — each agent session writes to a unique file at
   ``<log_dir>/<mol-id>-<uuid>.ndjson``.  The default *log_dir* is
   ``platformdirs.user_log_dir('choochoo')``, overridable with ``--log-dir``.
   A molecule with 2 handoffs produces 3 log files (one per session).

2. **Diagnostic logging** — standard :mod:`logging` output to *stderr*
   via Rich :class:`~rich.logging.RichHandler`.  The ``LOGLEVEL`` env var
   controls the level (default ``WARNING``).  Completely independent from
   the CLI display layer (``OutputFormatterProtocol``).
"""

from __future__ import annotations

import logging
import os
import uuid
from pathlib import Path

import platformdirs
from rich.console import Console
from rich.logging import RichHandler

# ------------------------------------------------------------------
# NDJSON log-file path generation
# ------------------------------------------------------------------


def default_log_dir() -> Path:
    """Return the platform-appropriate log directory for choochoo.

    Uses :func:`platformdirs.user_log_dir` with ``ensure_exists=True``
    so the directory is created automatically if missing.
    """
    return Path(platformdirs.user_log_dir("choochoo", ensure_exists=True))


def resolve_log_dir(override: Path | None = None) -> Path:
    """Return the effective log directory.

    Parameters
    ----------
    override:
        Explicit path from ``--log-dir``.  When *None*, falls back to
        :func:`default_log_dir`.

    The directory is created (including parents) if it does not exist.
    """
    log_dir = override if override is not None else default_log_dir()
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir


def session_log_path(log_dir: Path, mol_id: str) -> Path:
    """Generate a unique NDJSON log-file path for one agent session.

    The filename is ``<mol_id>-<uuid4>.ndjson``.  Each call produces a
    new UUID so that every session (including handoffs) gets its own file.

    Parameters
    ----------
    log_dir:
        Parent directory for log files.
    mol_id:
        Molecule identifier (e.g. ``mol-abc``).

    Returns
    -------
    Path
        Absolute path to the new (not yet created) log file.
    """
    unique = uuid.uuid4().hex[:12]
    return log_dir / f"{mol_id}-{unique}.ndjson"


# ------------------------------------------------------------------
# Diagnostic logging (stderr via Rich)
# ------------------------------------------------------------------

_DIAGNOSTIC_CONFIGURED = False


def setup_diagnostic_logging() -> None:
    """Configure the root logger to emit to *stderr* via Rich.

    Reads the ``LOGLEVEL`` environment variable (default ``WARNING``)
    and installs a :class:`~rich.logging.RichHandler`.  Idempotent —
    calling more than once is a no-op.

    This is deliberately independent from the ``OutputFormatterProtocol``
    CLI display layer.
    """
    global _DIAGNOSTIC_CONFIGURED  # noqa: PLW0603
    if _DIAGNOSTIC_CONFIGURED:
        return

    level_name = os.environ.get("LOGLEVEL", "WARNING").upper()
    level = getattr(logging, level_name, logging.WARNING)

    root = logging.getLogger()
    root.setLevel(level)
    handler = RichHandler(
        console=Console(stderr=True),
        rich_tracebacks=True,
        show_time=True,
    )
    handler.setFormatter(logging.Formatter("%(message)s", datefmt="[%X]"))
    root.addHandler(handler)

    _DIAGNOSTIC_CONFIGURED = True

    # Log the resolved level so it's visible in the diagnostic output itself.
    logging.getLogger(__name__).debug("Diagnostic logging: level=%s", level_name)


def reset_diagnostic_logging() -> None:
    """Reset the diagnostic logging flag.

    Intended for testing only — allows :func:`setup_diagnostic_logging`
    to be invoked again with fresh state.
    """
    global _DIAGNOSTIC_CONFIGURED  # noqa: PLW0603
    _DIAGNOSTIC_CONFIGURED = False
