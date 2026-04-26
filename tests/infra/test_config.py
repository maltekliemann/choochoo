"""Tests for TOML config loading and CLI override merging."""

from __future__ import annotations

from pathlib import Path

import pytest

from choochoo.config import (
    BackendConfig,
    Config,
    VerificationConfig,
    _apply_toml_data,
    _as_string_list,
    _parse_backend_section,
    _parse_backends,
    _parse_verification,
    load_config,
    merge_cli_overrides,
)

# ---------------------------------------------------------------------------
# Helper: write a TOML file into tmp_path
# ---------------------------------------------------------------------------


def _write_toml(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


# ===================================================================
# Defaults
# ===================================================================


class TestConfigDefaults:
    """Config() with no arguments produces sane defaults."""

    def test_default_backend(self) -> None:
        assert Config().backend == "claude"

    def test_default_keep_worktrees(self) -> None:
        assert Config().keep_worktrees is False

    def test_default_never_keep_worktrees(self) -> None:
        assert Config().never_keep_worktrees is False

    def test_default_log_dir(self) -> None:
        assert Config().log_dir is None

    def test_default_quiet_agent(self) -> None:
        assert Config().quiet_agent is False

    def test_default_agent_args(self) -> None:
        assert Config().agent_args is None

    def test_default_recover(self) -> None:
        assert Config().recover is False

    def test_default_timeout(self) -> None:
        assert Config().timeout is None

    def test_default_max_retries(self) -> None:
        assert Config().max_retries == 3

    def test_default_block_threshold(self) -> None:
        assert Config().block_threshold == 2

    def test_default_backends_empty(self) -> None:
        assert Config().backends == {}

    def test_default_verification(self) -> None:
        v = Config().verification
        assert v.checks == []
        assert v.max_retries == 3
        assert v.enabled is True
        assert v.timeout is None


# ===================================================================
# BackendConfig
# ===================================================================


class TestBackendConfig:
    """BackendConfig is frozen and holds args + output_timeout."""

    def test_default_args(self) -> None:
        assert BackendConfig().args == []

    def test_default_output_timeout(self) -> None:
        assert BackendConfig().output_timeout is None

    def test_custom_args(self) -> None:
        bc = BackendConfig(args=["--fast", "--model", "opus"])
        assert bc.args == ["--fast", "--model", "opus"]

    def test_output_timeout(self) -> None:
        bc = BackendConfig(output_timeout=30)
        assert bc.output_timeout == 30

    def test_frozen(self) -> None:
        bc = BackendConfig()
        with pytest.raises(AttributeError):
            bc.output_timeout = 10  # type: ignore[misc]


# ===================================================================
# VerificationConfig
# ===================================================================


class TestVerificationConfig:
    """VerificationConfig defaults and frozen behaviour."""

    def test_defaults(self) -> None:
        vc = VerificationConfig()
        assert vc.checks == []
        assert vc.max_retries == 3
        assert vc.enabled is True
        assert vc.timeout is None

    def test_custom_values(self) -> None:
        vc = VerificationConfig(
            checks=["pytest", "mypy"],
            max_retries=5,
            enabled=False,
            timeout=60.0,
        )
        assert vc.checks == ["pytest", "mypy"]
        assert vc.max_retries == 5
        assert vc.enabled is False
        assert vc.timeout == 60.0

    def test_frozen(self) -> None:
        vc = VerificationConfig()
        with pytest.raises(AttributeError):
            vc.enabled = False  # type: ignore[misc]


# ===================================================================
# Parsing helpers
# ===================================================================


class TestAsStringList:
    """_as_string_list coercion."""

    def test_list_of_strings(self) -> None:
        assert _as_string_list(["a", "b"]) == ["a", "b"]

    def test_list_of_ints(self) -> None:
        assert _as_string_list([1, 2]) == ["1", "2"]

    def test_non_list_returns_empty(self) -> None:
        assert _as_string_list("scalar") == []

    def test_none_returns_empty(self) -> None:
        assert _as_string_list(None) == []


class TestParseBackendSection:
    """_parse_backend_section handles a single [backends.X] table."""

    def test_empty_table(self) -> None:
        bc = _parse_backend_section({})
        assert bc.args == []
        assert bc.output_timeout is None

    def test_args_list(self) -> None:
        bc = _parse_backend_section({"args": ["--fast"]})
        assert bc.args == ["--fast"]

    def test_args_scalar_coerced(self) -> None:
        bc = _parse_backend_section({"args": "--single"})
        assert bc.args == ["--single"]

    def test_output_timeout(self) -> None:
        bc = _parse_backend_section({"output_timeout": 45})
        assert bc.output_timeout == 45

    def test_output_timeout_none_when_absent(self) -> None:
        bc = _parse_backend_section({"args": []})
        assert bc.output_timeout is None


class TestParseBackends:
    """_parse_backends handles the full [backends] table."""

    def test_empty(self) -> None:
        assert _parse_backends({}) == {}

    def test_multiple_backends(self) -> None:
        raw = {
            "claude": {"args": ["--dangerously-skip-permissions"]},
            "cursor": {"args": ["--force"], "output_timeout": 30},
        }
        result = _parse_backends(raw)
        assert "claude" in result
        assert result["claude"].args == ["--dangerously-skip-permissions"]
        assert "cursor" in result
        assert result["cursor"].output_timeout == 30

    def test_skips_non_dict_entries(self) -> None:
        raw = {"claude": {"args": []}, "bad": "not a dict"}
        result = _parse_backends(raw)
        assert "claude" in result
        assert "bad" not in result


class TestParseVerification:
    """_parse_verification handles the [verification] section."""

    def test_defaults(self) -> None:
        vc = _parse_verification({})
        assert vc.checks == []
        assert vc.max_retries == 3
        assert vc.enabled is True
        assert vc.timeout is None

    def test_custom(self) -> None:
        raw = {
            "checks": ["just check", "cargo test"],
            "max_retries": 5,
            "enabled": False,
            "timeout": 60,
        }
        vc = _parse_verification(raw)
        assert vc.checks == ["just check", "cargo test"]
        assert vc.max_retries == 5
        assert vc.enabled is False
        assert vc.timeout == 60.0


# ===================================================================
# _apply_toml_data
# ===================================================================


class TestApplyTomlData:
    """_apply_toml_data overlays TOML data onto a Config."""

    def test_scalar_override(self) -> None:
        cfg = _apply_toml_data(Config(), {"backend": "codex", "max_retries": 5})
        assert cfg.backend == "codex"
        assert cfg.max_retries == 5

    def test_non_overridden_fields_preserved(self) -> None:
        cfg = _apply_toml_data(Config(), {"backend": "codex"})
        assert cfg.block_threshold == 2  # default preserved

    def test_backends_merged(self) -> None:
        base = Config(backends={"claude": BackendConfig(args=["--a"])})
        data = {"backends": {"codex": {"args": ["--b"]}}}
        cfg = _apply_toml_data(base, data)
        assert "claude" in cfg.backends
        assert "codex" in cfg.backends

    def test_verification_override(self) -> None:
        data = {"verification": {"checks": ["pytest"], "max_retries": 1}}
        cfg = _apply_toml_data(Config(), data)
        assert cfg.verification.checks == ["pytest"]
        assert cfg.verification.max_retries == 1

    def test_verification_preserved_when_absent(self) -> None:
        vc = VerificationConfig(checks=["mypy"])
        base = Config(verification=vc)
        cfg = _apply_toml_data(base, {"backend": "mock"})
        assert cfg.verification.checks == ["mypy"]


# ===================================================================
# load_config — file loading
# ===================================================================


class TestLoadConfig:
    """load_config reads TOML files and returns a Config."""

    def test_no_files_returns_defaults(self, tmp_path: Path) -> None:
        # Point to a directory with no config files
        cfg = load_config(paths=[tmp_path / "nonexistent.toml"])
        assert cfg == Config()

    def test_single_file(self, tmp_path: Path) -> None:
        toml = tmp_path / "config.toml"
        _write_toml(
            toml,
            """\
backend = "codex"
max_retries = 7
""",
        )
        cfg = load_config(paths=[toml])
        assert cfg.backend == "codex"
        assert cfg.max_retries == 7

    def test_local_overrides_global(self, tmp_path: Path) -> None:
        global_toml = tmp_path / "global" / "config.toml"
        local_toml = tmp_path / "local" / "config.toml"
        _write_toml(
            global_toml,
            """\
backend = "codex"
max_retries = 5
""",
        )
        _write_toml(
            local_toml,
            """\
backend = "cursor"
""",
        )
        cfg = load_config(paths=[global_toml, local_toml])
        assert cfg.backend == "cursor"  # local wins
        assert cfg.max_retries == 5  # inherited from global

    def test_backends_section(self, tmp_path: Path) -> None:
        toml = tmp_path / "config.toml"
        _write_toml(
            toml,
            """\
[backends.claude]
args = ["--dangerously-skip-permissions"]

[backends.cursor]
args = ["--force"]
output_timeout = 30

[backends.mock]
args = []
""",
        )
        cfg = load_config(paths=[toml])
        assert cfg.backends["claude"].args == ["--dangerously-skip-permissions"]
        assert cfg.backends["cursor"].output_timeout == 30
        assert cfg.backends["mock"].args == []

    def test_verification_section(self, tmp_path: Path) -> None:
        toml = tmp_path / "config.toml"
        _write_toml(
            toml,
            """\
[verification]
checks = ["just check", "cargo test"]
max_retries = 2
enabled = false
timeout = 45
""",
        )
        cfg = load_config(paths=[toml])
        assert cfg.verification.checks == ["just check", "cargo test"]
        assert cfg.verification.max_retries == 2
        assert cfg.verification.enabled is False
        assert cfg.verification.timeout == 45.0

    def test_full_config(self, tmp_path: Path) -> None:
        toml = tmp_path / "config.toml"
        _write_toml(
            toml,
            """\
backend = "codex"
quiet_agent = true
timeout = 300
max_retries = 5
block_threshold = 4

[backends.claude]
args = ["--dangerously-skip-permissions"]

[backends.codex]
args = ["--full-auto"]

[verification]
checks = ["just check"]
max_retries = 2
enabled = true
timeout = 60
""",
        )
        cfg = load_config(paths=[toml])
        assert cfg.backend == "codex"
        assert cfg.quiet_agent is True
        assert cfg.timeout == 300
        assert cfg.max_retries == 5
        assert cfg.block_threshold == 4
        assert "claude" in cfg.backends
        assert cfg.verification.checks == ["just check"]

    def test_invalid_toml_raises_value_error(self, tmp_path: Path) -> None:
        toml = tmp_path / "bad.toml"
        _write_toml(toml, "not valid [[[toml")
        with pytest.raises(ValueError, match="Invalid TOML"):
            load_config(paths=[toml])

    def test_missing_file_skipped(self, tmp_path: Path) -> None:
        missing = tmp_path / "does_not_exist.toml"
        real = tmp_path / "config.toml"
        _write_toml(real, 'backend = "mock"\n')
        cfg = load_config(paths=[missing, real])
        assert cfg.backend == "mock"

    def test_empty_file(self, tmp_path: Path) -> None:
        toml = tmp_path / "config.toml"
        _write_toml(toml, "")
        cfg = load_config(paths=[toml])
        assert cfg == Config()

    def test_backends_accumulate_across_files(self, tmp_path: Path) -> None:
        global_cfg = tmp_path / "g.toml"
        local_cfg = tmp_path / "l.toml"
        _write_toml(global_cfg, '[backends.claude]\nargs = ["--a"]\n')
        _write_toml(local_cfg, '[backends.codex]\nargs = ["--b"]\n')
        cfg = load_config(paths=[global_cfg, local_cfg])
        assert "claude" in cfg.backends
        assert "codex" in cfg.backends


# ===================================================================
# merge_cli_overrides
# ===================================================================


class TestMergeCLIOverrides:
    """merge_cli_overrides applies explicit CLI flags over file config."""

    def test_none_values_skipped(self) -> None:
        cfg = Config(backend="codex")
        merged = merge_cli_overrides(cfg, backend=None)
        assert merged.backend == "codex"

    def test_false_booleans_skipped(self) -> None:
        cfg = Config(keep_worktrees=True)
        merged = merge_cli_overrides(cfg, keep_worktrees=False)
        assert merged.keep_worktrees is True

    def test_true_boolean_overrides(self) -> None:
        cfg = Config(quiet_agent=False)
        merged = merge_cli_overrides(cfg, quiet_agent=True)
        assert merged.quiet_agent is True

    def test_string_override(self) -> None:
        cfg = Config(backend="claude")
        merged = merge_cli_overrides(cfg, backend="mock")
        assert merged.backend == "mock"

    def test_int_override(self) -> None:
        cfg = Config(max_retries=3)
        merged = merge_cli_overrides(cfg, max_retries=10)
        assert merged.max_retries == 10

    def test_timeout_override(self) -> None:
        cfg = Config(timeout=100)
        merged = merge_cli_overrides(cfg, timeout=200)
        assert merged.timeout == 200

    def test_no_overrides_returns_same_values(self) -> None:
        cfg = Config(backend="codex", max_retries=7)
        merged = merge_cli_overrides(cfg)
        assert merged.backend == "codex"
        assert merged.max_retries == 7

    def test_unknown_keys_ignored(self) -> None:
        cfg = Config()
        merged = merge_cli_overrides(cfg, nonexistent_flag="val")
        assert merged == cfg

    def test_backends_not_overridden(self) -> None:
        """CLI merge never changes the backends dict."""
        bc = {"claude": BackendConfig(args=["--a"])}
        cfg = Config(backends=bc)
        merged = merge_cli_overrides(cfg, backend="mock")
        assert merged.backends is bc

    def test_verification_not_overridden(self) -> None:
        """CLI merge never changes the verification section."""
        vc = VerificationConfig(checks=["mypy"])
        cfg = Config(verification=vc)
        merged = merge_cli_overrides(cfg, max_retries=10)
        assert merged.verification is vc

    def test_multiple_overrides(self) -> None:
        cfg = Config()
        merged = merge_cli_overrides(
            cfg,
            backend="codex",
            timeout=300,
            max_retries=5,
            quiet_agent=True,
        )
        assert merged.backend == "codex"
        assert merged.timeout == 300
        assert merged.max_retries == 5
        assert merged.quiet_agent is True

    def test_original_not_mutated(self) -> None:
        cfg = Config(backend="claude")
        merge_cli_overrides(cfg, backend="mock")
        assert cfg.backend == "claude"

    def test_block_threshold_override(self) -> None:
        cfg = Config(block_threshold=2)
        merged = merge_cli_overrides(cfg, block_threshold=5)
        assert merged.block_threshold == 5

    def test_recover_override(self) -> None:
        cfg = Config(recover=False)
        merged = merge_cli_overrides(cfg, recover=True)
        assert merged.recover is True
