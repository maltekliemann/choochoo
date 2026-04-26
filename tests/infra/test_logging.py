"""Tests for choochoo.logging — NDJSON log file management and diagnostic logging."""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from unittest.mock import patch

from choochoo.logging import (
    default_log_dir,
    reset_diagnostic_logging,
    resolve_log_dir,
    session_log_path,
    setup_diagnostic_logging,
)

# ------------------------------------------------------------------
# NDJSON log-file path generation
# ------------------------------------------------------------------


class TestDefaultLogDir:
    """Tests for default_log_dir()."""

    def test_returns_path(self) -> None:
        result = default_log_dir()
        assert isinstance(result, Path)

    def test_path_contains_choochoo(self) -> None:
        result = default_log_dir()
        assert "choochoo" in str(result).lower()

    def test_uses_platformdirs(self) -> None:
        with patch("choochoo.logging.platformdirs.user_log_dir") as mock_uld:
            mock_uld.return_value = "/mock/logs/choochoo"
            result = default_log_dir()
            mock_uld.assert_called_once_with("choochoo", ensure_exists=True)
            assert result == Path("/mock/logs/choochoo")


class TestResolveLogDir:
    """Tests for resolve_log_dir()."""

    def test_override_returns_override(self, tmp_path: Path) -> None:
        custom = tmp_path / "my-logs"
        result = resolve_log_dir(custom)
        assert result == custom

    def test_override_creates_directory(self, tmp_path: Path) -> None:
        custom = tmp_path / "nested" / "logs"
        assert not custom.exists()
        result = resolve_log_dir(custom)
        assert result.is_dir()

    def test_none_falls_back_to_default(self) -> None:
        with patch("choochoo.logging.default_log_dir") as mock_dld:
            mock_dld.return_value = Path("/tmp/choochoo-test-fallback")
            with patch.object(Path, "mkdir"):
                result = resolve_log_dir(None)
            mock_dld.assert_called_once()
            assert result == Path("/tmp/choochoo-test-fallback")

    def test_existing_directory_no_error(self, tmp_path: Path) -> None:
        existing = tmp_path / "existing"
        existing.mkdir()
        result = resolve_log_dir(existing)
        assert result == existing
        assert result.is_dir()

    def test_creates_parent_directories(self, tmp_path: Path) -> None:
        deep = tmp_path / "a" / "b" / "c"
        result = resolve_log_dir(deep)
        assert result.is_dir()


class TestSessionLogPath:
    """Tests for session_log_path()."""

    def test_returns_path_in_log_dir(self, tmp_path: Path) -> None:
        result = session_log_path(tmp_path, "mol-abc")
        assert result.parent == tmp_path

    def test_filename_starts_with_mol_id(self, tmp_path: Path) -> None:
        result = session_log_path(tmp_path, "mol-abc")
        assert result.name.startswith("mol-abc-")

    def test_filename_ends_with_ndjson(self, tmp_path: Path) -> None:
        result = session_log_path(tmp_path, "mol-abc")
        assert result.suffix == ".ndjson"

    def test_filename_has_uuid_segment(self, tmp_path: Path) -> None:
        result = session_log_path(tmp_path, "mol-abc")
        # Pattern: mol-abc-<12 hex chars>.ndjson
        name = result.name
        assert re.match(r"^mol-abc-[0-9a-f]{12}\.ndjson$", name)

    def test_unique_per_call(self, tmp_path: Path) -> None:
        """Each call produces a unique path (no collisions)."""
        paths = {session_log_path(tmp_path, "mol-xyz") for _ in range(100)}
        assert len(paths) == 100

    def test_different_mol_ids_different_prefixes(self, tmp_path: Path) -> None:
        p1 = session_log_path(tmp_path, "mol-aaa")
        p2 = session_log_path(tmp_path, "mol-bbb")
        assert p1.name.startswith("mol-aaa-")
        assert p2.name.startswith("mol-bbb-")

    def test_handoff_produces_multiple_files(self, tmp_path: Path) -> None:
        """A molecule with 2 handoffs should produce 3 log files."""
        mol_id = "mol-hand"
        paths = [session_log_path(tmp_path, mol_id) for _ in range(3)]
        # All unique
        assert len(set(paths)) == 3
        # All for same molecule
        for p in paths:
            assert p.name.startswith(f"{mol_id}-")
            assert p.suffix == ".ndjson"

    def test_mol_id_with_special_chars(self, tmp_path: Path) -> None:
        """Molecule IDs may contain hyphens and alphanumerics."""
        result = session_log_path(tmp_path, "choochoo-v1-mol-t9q6")
        assert result.name.startswith("choochoo-v1-mol-t9q6-")
        assert result.suffix == ".ndjson"


# ------------------------------------------------------------------
# Directory creation
# ------------------------------------------------------------------


class TestDirectoryCreation:
    """Tests for log directory creation behaviour."""

    def test_resolve_creates_missing_dir(self, tmp_path: Path) -> None:
        target = tmp_path / "fresh-logs"
        assert not target.exists()
        resolve_log_dir(target)
        assert target.is_dir()

    def test_resolve_creates_nested_missing_dirs(self, tmp_path: Path) -> None:
        target = tmp_path / "l1" / "l2" / "l3"
        assert not target.exists()
        resolve_log_dir(target)
        assert target.is_dir()

    def test_resolve_idempotent(self, tmp_path: Path) -> None:
        target = tmp_path / "logs"
        resolve_log_dir(target)
        resolve_log_dir(target)
        assert target.is_dir()


# ------------------------------------------------------------------
# Diagnostic logging
# ------------------------------------------------------------------


class TestSetupDiagnosticLogging:
    """Tests for setup_diagnostic_logging()."""

    def setup_method(self) -> None:
        """Reset diagnostic logging state before each test."""
        reset_diagnostic_logging()

    def teardown_method(self) -> None:
        """Clean up root logger handlers after each test."""
        reset_diagnostic_logging()
        root = logging.getLogger()
        root.handlers.clear()
        root.setLevel(logging.WARNING)

    def test_configures_root_logger(self) -> None:
        setup_diagnostic_logging()
        root = logging.getLogger()
        assert root.handlers  # at least one handler installed

    def test_default_level_is_warning(self) -> None:
        env = os.environ.copy()
        env.pop("LOGLEVEL", None)
        with patch.dict(os.environ, env, clear=True):
            setup_diagnostic_logging()
        root = logging.getLogger()
        assert root.level == logging.WARNING

    def test_loglevel_env_var_debug(self) -> None:
        with patch.dict(os.environ, {"LOGLEVEL": "DEBUG"}):
            setup_diagnostic_logging()
        root = logging.getLogger()
        assert root.level == logging.DEBUG

    def test_loglevel_env_var_info(self) -> None:
        with patch.dict(os.environ, {"LOGLEVEL": "info"}):
            setup_diagnostic_logging()
        root = logging.getLogger()
        assert root.level == logging.INFO

    def test_loglevel_env_var_error(self) -> None:
        with patch.dict(os.environ, {"LOGLEVEL": "ERROR"}):
            setup_diagnostic_logging()
        root = logging.getLogger()
        assert root.level == logging.ERROR

    def test_invalid_loglevel_falls_back_to_warning(self) -> None:
        with patch.dict(os.environ, {"LOGLEVEL": "BANANAS"}):
            setup_diagnostic_logging()
        root = logging.getLogger()
        assert root.level == logging.WARNING

    def test_idempotent(self) -> None:
        setup_diagnostic_logging()
        root = logging.getLogger()
        count = len(root.handlers)
        setup_diagnostic_logging()
        assert len(root.handlers) == count

    def test_uses_rich_handler(self) -> None:
        from rich.logging import RichHandler

        setup_diagnostic_logging()
        root = logging.getLogger()
        rich_handlers = [h for h in root.handlers if isinstance(h, RichHandler)]
        assert len(rich_handlers) >= 1

    def test_reset_allows_reconfiguration(self) -> None:
        setup_diagnostic_logging()
        root = logging.getLogger()
        root.handlers.clear()
        reset_diagnostic_logging()
        setup_diagnostic_logging()
        assert root.handlers  # re-configured after reset
