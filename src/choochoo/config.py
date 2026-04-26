"""Configuration loading from TOML files with CLI override merging.

Searches for ``config.toml`` in two locations (local takes precedence):

1. ``~/.choochoo/config.toml``  (global / user-level)
2. ``./.choochoo/config.toml``  (project-local)

Config keys use snake_case and match CLI flag names.

Backend-specific sections live under ``[backends.<name>]``.
A ``[verification]`` section controls post-iteration verification.

Uses :mod:`tomllib` (stdlib 3.11+) with a ``tomli`` fallback for 3.10.
"""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib
else:
    try:
        import tomli as tomllib  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ImportError(
            "Python <3.11 requires the 'tomli' package: pip install tomli"
        ) from exc

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BackendConfig:
    """Per-backend configuration (e.g. ``[backends.claude]``)."""

    args: list[str] = field(default_factory=list)
    output_timeout: int | None = None


@dataclass(frozen=True)
class VerificationConfig:
    """``[verification]`` section of the config file."""

    checks: list[str] = field(default_factory=list)
    max_retries: int = 3
    enabled: bool = True
    timeout: float | None = None


# Top-level scalar fields that can be overridden from the CLI.
_SCALAR_FIELDS: set[str] = {
    "backend",
    "keep_worktrees",
    "never_keep_worktrees",
    "log_dir",
    "quiet_agent",
    "agent_args",
    "recover",
    "timeout",
    "max_retries",
    "block_threshold",
}


@dataclass
class Config:
    """Application-wide configuration with sensible defaults.

    Field names mirror the CLI flags (snake_case).
    """

    backend: str = "claude"
    keep_worktrees: bool = False
    never_keep_worktrees: bool = False
    log_dir: str | None = None
    quiet_agent: bool = False
    agent_args: str | None = None
    recover: bool = False
    timeout: int | None = None
    max_retries: int = 3
    block_threshold: int = 2
    backends: dict[str, BackendConfig] = field(default_factory=dict)
    verification: VerificationConfig = field(default_factory=VerificationConfig)


# ---------------------------------------------------------------------------
# TOML parsing helpers
# ---------------------------------------------------------------------------


def _as_string_list(value: Any) -> list[str]:
    """Coerce a TOML value to a list of strings."""
    if isinstance(value, list):
        return [str(v) for v in value]
    return []


def _parse_backend_section(raw: dict[str, Any]) -> BackendConfig:
    """Parse a single ``[backends.<name>]`` table."""
    args = raw.get("args", [])
    if not isinstance(args, list):
        args = [str(args)]
    output_timeout = raw.get("output_timeout")
    return BackendConfig(
        args=[str(a) for a in args],
        output_timeout=int(output_timeout) if output_timeout is not None else None,
    )


def _parse_backends(raw: dict[str, Any]) -> dict[str, BackendConfig]:
    """Parse all ``[backends.*]`` sections from TOML data."""
    result: dict[str, BackendConfig] = {}
    for name, section in raw.items():
        if isinstance(section, dict):
            result[name] = _parse_backend_section(section)
    return result


def _parse_verification(raw: dict[str, Any]) -> VerificationConfig:
    """Parse the ``[verification]`` section from TOML data."""
    return VerificationConfig(
        checks=_as_string_list(raw.get("checks", [])),
        max_retries=int(raw.get("max_retries", 3)),
        enabled=bool(raw.get("enabled", True)),
        timeout=float(raw["timeout"]) if "timeout" in raw else None,
    )


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def _locate_config_files() -> list[Path]:
    """Return candidate config file paths in precedence order (last wins)."""
    global_path = Path.home() / ".choochoo" / "config.toml"
    local_path = Path.cwd() / ".choochoo" / "config.toml"
    return [global_path, local_path]


def _load_toml(path: Path) -> dict[str, Any]:
    """Read and parse a single TOML file.

    Raises ``ValueError`` on malformed TOML.
    """
    try:
        with open(path, "rb") as fh:
            data: dict[str, Any] = tomllib.load(fh)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"Invalid TOML in {path}: {exc}") from exc
    return data


def _apply_toml_data(config: Config, data: dict[str, Any]) -> Config:
    """Overlay parsed TOML data onto an existing ``Config``, returning a new one."""
    updates: dict[str, Any] = {}

    # Scalar fields
    for key in _SCALAR_FIELDS:
        if key in data:
            updates[key] = data[key]

    # Backends
    backends = dict(config.backends)
    if "backends" in data and isinstance(data["backends"], dict):
        backends.update(_parse_backends(data["backends"]))
    updates["backends"] = backends

    # Verification
    if "verification" in data and isinstance(data["verification"], dict):
        updates["verification"] = _parse_verification(data["verification"])
    else:
        updates.setdefault("verification", config.verification)

    return Config(
        backend=updates.get("backend", config.backend),
        keep_worktrees=updates.get("keep_worktrees", config.keep_worktrees),
        never_keep_worktrees=updates.get(
            "never_keep_worktrees", config.never_keep_worktrees
        ),
        log_dir=updates.get("log_dir", config.log_dir),
        quiet_agent=updates.get("quiet_agent", config.quiet_agent),
        agent_args=updates.get("agent_args", config.agent_args),
        recover=updates.get("recover", config.recover),
        timeout=updates.get("timeout", config.timeout),
        max_retries=updates.get("max_retries", config.max_retries),
        block_threshold=updates.get("block_threshold", config.block_threshold),
        backends=updates["backends"],
        verification=updates["verification"],
    )


def load_config(
    *,
    paths: list[Path] | None = None,
) -> Config:
    """Load configuration from TOML files.

    By default, searches global (``~/.choochoo/config.toml``) then local
    (``./.choochoo/config.toml``).  Local values override global values.

    If no files exist, returns a ``Config`` with defaults.

    Parameters
    ----------
    paths:
        Override the default search paths.  Useful for testing.

    Raises
    ------
    ValueError
        If a TOML file exists but contains invalid syntax.
    """
    candidates = paths if paths is not None else _locate_config_files()
    config = Config()

    for path in candidates:
        if path.is_file():
            logger.debug("Loading config from %s", path)
            data = _load_toml(path)
            config = _apply_toml_data(config, data)
        else:
            logger.debug("Config file not found: %s", path)

    logger.debug(
        "Loaded config: backend=%s, max_retries=%d, block_threshold=%d, "
        "verification_checks=%d",
        config.backend,
        config.max_retries,
        config.block_threshold,
        len(config.verification.checks),
    )
    return config


# ---------------------------------------------------------------------------
# CLI override merging
# ---------------------------------------------------------------------------


def merge_cli_overrides(config: Config, **cli_kwargs: Any) -> Config:
    """Merge explicitly-set CLI flags over a file-loaded config.

    Only keys present in *cli_kwargs* whose value is not ``None`` (and
    not ``False`` for boolean flags) override the corresponding field.
    This ensures that unset CLI flags don't clobber file values.

    Returns a **new** ``Config`` instance (the original is not mutated).
    """
    updates: dict[str, Any] = {}
    for key, value in cli_kwargs.items():
        if value is None:
            continue
        # For boolean flags, only override when True (CLI flags default
        # to False, so False means "not provided").
        if isinstance(value, bool) and not value:
            continue
        if key in _SCALAR_FIELDS:
            updates[key] = value

    if not updates:
        logger.debug("No CLI overrides to merge")
        return config

    logger.debug("Merging CLI overrides: %s", updates)
    return Config(
        backend=updates.get("backend", config.backend),
        keep_worktrees=updates.get("keep_worktrees", config.keep_worktrees),
        never_keep_worktrees=updates.get(
            "never_keep_worktrees", config.never_keep_worktrees
        ),
        log_dir=updates.get("log_dir", config.log_dir),
        quiet_agent=updates.get("quiet_agent", config.quiet_agent),
        agent_args=updates.get("agent_args", config.agent_args),
        recover=updates.get("recover", config.recover),
        timeout=updates.get("timeout", config.timeout),
        max_retries=updates.get("max_retries", config.max_retries),
        block_threshold=updates.get("block_threshold", config.block_threshold),
        backends=config.backends,
        verification=config.verification,
    )
