"""Tests for TOML config file loading."""

from __future__ import annotations

from pathlib import Path
from textwrap import dedent

import pytest

from choochoo.config import (
    BackendConfig,
    Config,
    HealthCheckConfig,
    VerificationConfig,
    load_config,
    merge_cli_overrides,
)


@pytest.fixture()
def toml_file(tmp_path: Path) -> Path:
    """Return a path to a TOML file inside tmp_path."""
    return tmp_path / "choochoo.toml"


class TestDefaultValues:
    """Config() returns sensible defaults for every field."""

    def test_default_backend(self) -> None:
        assert Config().backend == "claude"

    def test_default_max_iterations(self) -> None:
        assert Config().max_iterations == 100

    def test_default_verbose(self) -> None:
        assert Config().verbose is False

    def test_default_quiet(self) -> None:
        assert Config().quiet is False

    def test_default_assignee(self) -> None:
        assert Config().assignee == "ralph"

    def test_default_max_startup_orphan_resets(self) -> None:
        assert Config().max_startup_orphan_resets == 0

    def test_default_backends(self) -> None:
        cfg = Config()
        assert "claude" in cfg.backends
        assert "codex" in cfg.backends
        assert "cursor" in cfg.backends
        assert cfg.backends["claude"].args == ["--dangerously-skip-permissions"]
        assert cfg.backends["codex"].args == ["--full-auto"]
        assert cfg.backends["cursor"].args == ["--force"]


class TestLoadConfigFromFile:
    """Config loads from choochoo.toml when present."""

    def test_loads_basic_fields(self, toml_file: Path) -> None:
        toml_file.write_text(dedent("""\
            backend = "cursor"
            max_iterations = 50
            verbose = true
            quiet = false
            assignee = "alice"
        """))
        cfg = load_config(toml_file)
        assert cfg.backend == "cursor"
        assert cfg.max_iterations == 50
        assert cfg.verbose is True
        assert cfg.quiet is False
        assert cfg.assignee == "alice"


class TestMissingConfigReturnsDefaults:
    """Missing config file returns defaults without error."""

    def test_missing_file_returns_defaults(self, tmp_path: Path) -> None:
        cfg = load_config(tmp_path / "nonexistent.toml")
        expected = Config()
        assert cfg.backend == expected.backend
        assert cfg.max_iterations == expected.max_iterations
        assert cfg.verbose == expected.verbose
        assert cfg.quiet == expected.quiet
        assert cfg.assignee == expected.assignee

    def test_default_cwd_fallback(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.chdir(tmp_path)
        cfg = load_config()
        assert cfg == Config()


class TestAllFieldsParsed:
    """All config fields are correctly parsed from TOML."""

    def test_partial_config(self, toml_file: Path) -> None:
        toml_file.write_text('backend = "cursor"\n')
        cfg = load_config(toml_file)
        assert cfg.backend == "cursor"
        # Other fields should be defaults
        assert cfg.max_iterations == 100
        assert cfg.verbose is False

    def test_int_field(self, toml_file: Path) -> None:
        toml_file.write_text("max_iterations = 200\n")
        cfg = load_config(toml_file)
        assert cfg.max_iterations == 200

    def test_bool_fields(self, toml_file: Path) -> None:
        toml_file.write_text("verbose = true\nquiet = true\n")
        cfg = load_config(toml_file)
        assert cfg.verbose is True
        assert cfg.quiet is True

    def test_orphan_reset_limit_field(self, toml_file: Path) -> None:
        toml_file.write_text("max_startup_orphan_resets = 2\n")
        cfg = load_config(toml_file)
        assert cfg.max_startup_orphan_resets == 2


class TestPerBackendSections:
    """Per-backend sections (e.g., [backends.claude]) are parsed."""

    def test_backend_args(self, toml_file: Path) -> None:
        toml_file.write_text(dedent("""\
            [backends.claude]
            args = ["--model", "opus"]

            [backends.cursor]
            args = ["--fast"]
        """))
        cfg = load_config(toml_file)
        assert cfg.backends["claude"].args == ["--model", "opus"]
        assert cfg.backends["cursor"].args == ["--fast"]

    def test_custom_backend(self, toml_file: Path) -> None:
        toml_file.write_text(dedent("""\
            [backends.mybackend]
            args = ["--custom"]
        """))
        cfg = load_config(toml_file)
        assert cfg.backends["mybackend"].args == ["--custom"]
        # Defaults for unmentioned backends are preserved
        assert "claude" in cfg.backends
        assert "codex" in cfg.backends
        assert "cursor" in cfg.backends

    def test_empty_backend_section(self, toml_file: Path) -> None:
        toml_file.write_text(dedent("""\
            [backends.claude]
        """))
        cfg = load_config(toml_file)
        assert cfg.backends["claude"].args == []


class TestInvalidToml:
    """Invalid TOML produces a clear error message."""

    def test_malformed_toml(self, toml_file: Path) -> None:
        toml_file.write_text("this is not valid = = toml [[[")
        with pytest.raises(ValueError, match="Invalid TOML"):
            load_config(toml_file)

    def test_error_includes_path(self, toml_file: Path) -> None:
        toml_file.write_text("[invalid\n")
        with pytest.raises(ValueError, match=str(toml_file)):
            load_config(toml_file)


class TestUnknownKeysIgnored:
    """Unknown keys are ignored gracefully."""

    def test_unknown_top_level_keys(self, toml_file: Path) -> None:
        toml_file.write_text(dedent("""\
            backend = "claude"
            unknown_key = "should be ignored"
            another_unknown = 42
        """))
        cfg = load_config(toml_file)
        assert cfg.backend == "claude"
        assert not hasattr(cfg, "unknown_key")

    def test_unknown_backend_keys(self, toml_file: Path) -> None:
        toml_file.write_text(dedent("""\
            [backends.claude]
            args = ["--fast"]
            unknown_option = true
        """))
        cfg = load_config(toml_file)
        assert cfg.backends["claude"].args == ["--fast"]


class TestMergeCliOverrides:
    """CLI overrides are merged correctly over file-loaded config."""

    def test_explicit_values_override(self) -> None:
        base = Config(backend="claude", max_iterations=100, assignee="ralph")
        merged = merge_cli_overrides(base, backend="cursor", max_iterations=50)
        assert merged.backend == "cursor"
        assert merged.max_iterations == 50
        assert merged.assignee == "ralph"  # not overridden

    def test_none_values_do_not_override(self) -> None:
        base = Config(backend="cursor", max_iterations=50, assignee="alice")
        merged = merge_cli_overrides(base, backend=None, max_iterations=None)
        assert merged.backend == "cursor"
        assert merged.max_iterations == 50
        assert merged.assignee == "alice"

    def test_empty_overrides_return_original(self) -> None:
        base = Config(backend="cursor", max_iterations=50)
        merged = merge_cli_overrides(base)
        assert merged is base  # exact same object when no overrides

    def test_all_none_overrides_return_original(self) -> None:
        base = Config()
        merged = merge_cli_overrides(
            base, backend=None, max_iterations=None, verbose=None, quiet=None
        )
        assert merged is base

    def test_bool_fields_can_be_overridden(self) -> None:
        base = Config(verbose=False, quiet=False)
        merged = merge_cli_overrides(base, verbose=True, quiet=True)
        assert merged.verbose is True
        assert merged.quiet is True

    def test_orphan_reset_limit_can_be_overridden(self) -> None:
        base = Config(max_startup_orphan_resets=0)
        merged = merge_cli_overrides(base, max_startup_orphan_resets=3)
        assert merged.max_startup_orphan_resets == 3

    def test_unknown_keys_are_ignored(self) -> None:
        base = Config()
        merged = merge_cli_overrides(base, unknown_key="value")
        assert merged is base
        assert not hasattr(merged, "unknown_key")

    def test_backends_preserved_from_base(self) -> None:
        base = Config(backends={"claude": BackendConfig(args=["--model", "opus"])})
        merged = merge_cli_overrides(base, backend="cursor")
        assert merged.backends == base.backends

    def test_precedence_cli_over_file(self, tmp_path: Path) -> None:
        """CLI > config file > defaults precedence."""
        toml_file = tmp_path / "choochoo.toml"
        toml_file.write_text(dedent("""\
            backend = "cursor"
            max_iterations = 50
            assignee = "alice"
        """))
        file_cfg = load_config(toml_file)
        merged = merge_cli_overrides(file_cfg, max_iterations=200)
        # CLI overrides file
        assert merged.max_iterations == 200
        # File overrides defaults
        assert merged.backend == "cursor"
        assert merged.assignee == "alice"


class TestHealthCheckConfig:
    """Health check configuration is parsed correctly."""

    def test_defaults(self) -> None:
        cfg = Config()
        assert cfg.health_check.checks == []
        assert cfg.health_check.enabled is True
        assert cfg.health_check.allow_dirty_worktree is False

    def test_from_toml(self, toml_file: Path) -> None:
        toml_file.write_text(dedent("""\
            [health_check]
            checks = ["bash: just check", "file_exists: .beads/beads.db"]
            enabled = false
            allow_dirty_worktree = true
        """))
        cfg = load_config(toml_file)
        assert cfg.health_check.checks == ["bash: just check", "file_exists: .beads/beads.db"]
        assert cfg.health_check.enabled is False
        assert cfg.health_check.allow_dirty_worktree is True

    def test_empty_section(self, toml_file: Path) -> None:
        toml_file.write_text(dedent("""\
            [health_check]
        """))
        cfg = load_config(toml_file)
        assert cfg.health_check.checks == []
        assert cfg.health_check.enabled is True
        assert cfg.health_check.allow_dirty_worktree is False


class TestVerificationConfig:
    """Verification configuration is parsed correctly."""

    def test_defaults(self) -> None:
        cfg = Config()
        assert cfg.verification.checks == []
        assert cfg.verification.max_retries == 3
        assert cfg.verification.enabled is True
        assert cfg.verification.timeout == 120.0

    def test_from_toml(self, toml_file: Path) -> None:
        toml_file.write_text(dedent("""\
            [verification]
            checks = ["bash: just check"]
            max_retries = 5
            timeout = 300.0
        """))
        cfg = load_config(toml_file)
        assert cfg.verification.checks == ["bash: just check"]
        assert cfg.verification.max_retries == 5
        assert cfg.verification.timeout == 300.0

    def test_disabled(self, toml_file: Path) -> None:
        toml_file.write_text(dedent("""\
            [verification]
            enabled = false
        """))
        cfg = load_config(toml_file)
        assert cfg.verification.enabled is False


class TestStateAndResultPaths:
    """State file and result file directory paths are parsed."""

    def test_defaults(self) -> None:
        cfg = Config()
        assert cfg.state_file == ".choochoo/state.md"
        assert cfg.result_file_dir == ".choochoo/"

    def test_from_toml(self, toml_file: Path) -> None:
        toml_file.write_text(dedent("""\
            state_file = "custom/state.md"
            result_file_dir = "custom/"
        """))
        cfg = load_config(toml_file)
        assert cfg.state_file == "custom/state.md"
        assert cfg.result_file_dir == "custom/"

    def test_preserved_through_merge(self) -> None:
        cfg = Config(
            state_file="custom/state.md",
            result_file_dir="custom/",
            health_check=HealthCheckConfig(checks=["bash: true"]),
            verification=VerificationConfig(max_retries=5),
        )
        merged = merge_cli_overrides(cfg, backend="cursor")
        assert merged.state_file == "custom/state.md"
        assert merged.result_file_dir == "custom/"
        assert merged.health_check.checks == ["bash: true"]
        assert merged.verification.max_retries == 5
