"""Configuration data model for choochoo."""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

if sys.version_info >= (3, 11):
    import tomllib
else:
    try:
        import tomli as tomllib  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ImportError("Python <3.11 requires the 'tomli' package: pip install tomli") from exc


@dataclass
class BackendConfig:
    """Per-backend configuration."""

    args: list[str] = field(default_factory=list)


def _default_backends() -> dict[str, BackendConfig]:
    """Return the default per-backend configuration."""
    return {
        "claude": BackendConfig(args=["--dangerously-skip-permissions"]),
        "codex": BackendConfig(args=["--full-auto"]),
        "cursor": BackendConfig(args=["--force"]),
    }


@dataclass
class HealthCheckConfig:
    """Pre-flight health check configuration."""

    checks: list[str] = field(default_factory=list)
    enabled: bool = True
    timeout: float = 120.0
    allow_dirty_worktree: bool = False


@dataclass
class VerificationConfig:
    """Post-iteration verification configuration."""

    checks: list[str] = field(default_factory=list)
    max_retries: int = 3
    enabled: bool = True
    timeout: float = 120.0


_CONFIG_FIELDS = {
    "backend",
    "max_iterations",
    "verbose",
    "quiet",
    "assignee",
    "timestamps",
    "max_startup_orphan_resets",
}


@dataclass
class Config:
    """Application-wide configuration with sensible defaults."""

    backend: str = "claude"
    max_iterations: int = 100
    verbose: bool = False
    quiet: bool = False
    assignee: str = "ralph"
    timestamps: bool | None = None
    max_startup_orphan_resets: int = 0
    backends: dict[str, BackendConfig] = field(default_factory=_default_backends)
    health_check: HealthCheckConfig = field(default_factory=HealthCheckConfig)
    verification: VerificationConfig = field(default_factory=VerificationConfig)
    state_file: str = ".choochoo/state.md"
    result_file_dir: str = ".choochoo/"


def _as_string_list(value: Any) -> list[str]:
    """Coerce a TOML value to a list of strings."""
    if isinstance(value, list):
        return [str(v) for v in value]
    return []


def _parse_backends(
    raw: dict[str, Any], defaults: dict[str, BackendConfig]
) -> dict[str, BackendConfig]:
    """Parse the [backends.*] sections from TOML data, merging with defaults."""
    result = dict(defaults)
    for name, section in raw.items():
        if not isinstance(section, dict):
            continue
        args = section.get("args", [])
        if not isinstance(args, list):
            args = [str(args)]
        result[name] = BackendConfig(args=[str(a) for a in args])
    return result


def merge_cli_overrides(config: Config, **cli_kwargs: Any) -> Config:
    """Merge explicitly-set CLI flags over a file-loaded config.

    Only keys present in *cli_kwargs* override the corresponding
    ``Config`` field.  Keys whose value is ``None`` are skipped so that
    unset CLI flags don't clobber file values.

    Returns a **new** ``Config`` instance (the original is not mutated).
    """
    updates: dict[str, Any] = {}
    for key, value in cli_kwargs.items():
        if value is None:
            continue
        if key in _CONFIG_FIELDS:
            updates[key] = value

    if not updates:
        logger.debug("No CLI overrides applied")
        return config

    logger.debug("CLI overrides: %s", ", ".join(f"{k}={v!r}" for k, v in updates.items()))

    # Build a new Config, starting from the existing one
    return Config(
        backend=updates.get("backend", config.backend),
        max_iterations=updates.get("max_iterations", config.max_iterations),
        verbose=updates.get("verbose", config.verbose),
        quiet=updates.get("quiet", config.quiet),
        assignee=updates.get("assignee", config.assignee),
        timestamps=updates.get("timestamps", config.timestamps),
        max_startup_orphan_resets=updates.get(
            "max_startup_orphan_resets", config.max_startup_orphan_resets
        ),
        backends=config.backends,
        health_check=config.health_check,
        verification=config.verification,
        state_file=config.state_file,
        result_file_dir=config.result_file_dir,
    )


def load_config(path: Path | None = None) -> Config:
    """Load configuration from a TOML file.

    Args:
        path: Path to the TOML file. Defaults to ``choochoo.toml`` in the
              current working directory.

    Returns:
        A ``Config`` instance populated from the file, or defaults if the
        file does not exist.

    Raises:
        ValueError: If the TOML file contains invalid syntax.
    """
    if path is None:
        path = Path.cwd() / "choochoo.toml"

    if not path.is_file():
        logger.debug("No config file found at %s; using defaults", path)
        return Config()

    try:
        with open(path, "rb") as f:
            data: dict[str, Any] = tomllib.load(f)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"Invalid TOML in {path}: {exc}") from exc

    kwargs: dict[str, Any] = {}
    for key in _CONFIG_FIELDS:
        if key in data:
            kwargs[key] = data[key]

    defaults = _default_backends()
    if "backends" in data and isinstance(data["backends"], dict):
        kwargs["backends"] = _parse_backends(data["backends"], defaults)

    # Parse [health_check] section.
    if "health_check" in data and isinstance(data["health_check"], dict):
        hc = data["health_check"]
        kwargs["health_check"] = HealthCheckConfig(
            checks=_as_string_list(hc.get("checks", [])),
            enabled=bool(hc.get("enabled", True)),
            timeout=float(hc.get("timeout", 120.0)),
            allow_dirty_worktree=bool(hc.get("allow_dirty_worktree", False)),
        )

    # Parse [verification] section.
    if "verification" in data and isinstance(data["verification"], dict):
        vc = data["verification"]
        kwargs["verification"] = VerificationConfig(
            checks=_as_string_list(vc.get("checks", [])),
            max_retries=int(vc.get("max_retries", 3)),
            enabled=bool(vc.get("enabled", True)),
            timeout=float(vc.get("timeout", 120.0)),
        )

    # Scalar path overrides.
    if "state_file" in data and isinstance(data["state_file"], str):
        kwargs["state_file"] = data["state_file"]
    if "result_file_dir" in data and isinstance(data["result_file_dir"], str):
        kwargs["result_file_dir"] = data["result_file_dir"]

    config = Config(**kwargs)
    logger.debug("Config loaded from %s", path)
    return config
