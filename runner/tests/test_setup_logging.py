"""Unit tests for setup_logging() in choochoo.cli."""

from __future__ import annotations

import logging
from io import StringIO

import pytest
from rich.console import Console
from rich.logging import RichHandler

from choochoo.cli import setup_logging


@pytest.fixture(autouse=True)
def _restore_choochoo_logger() -> None:  # noqa: PT004
    """Save and restore the choochoo logger state around every test."""
    choochoo_logger = logging.getLogger("choochoo")
    original_handlers = list(choochoo_logger.handlers)
    original_level = choochoo_logger.level
    yield  # type: ignore[misc]
    choochoo_logger.handlers = original_handlers
    choochoo_logger.setLevel(original_level)


def _make_console() -> Console:
    """Create a Console that writes to a StringIO buffer."""
    return Console(file=StringIO(), stderr=False)


# ---------------------------------------------------------------------------
# Default log level
# ---------------------------------------------------------------------------


class TestDefaultLogLevel:
    """Default LOGLEVEL (WARNING) produces NullHandler and no output."""

    def test_default_level_is_warning(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("LOGLEVEL", raising=False)
        setup_logging(_make_console())

        choochoo_logger = logging.getLogger("choochoo")
        assert choochoo_logger.level == logging.WARNING

    def test_default_attaches_null_handler(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("LOGLEVEL", raising=False)
        setup_logging(_make_console())

        choochoo_logger = logging.getLogger("choochoo")
        assert len(choochoo_logger.handlers) == 1
        assert isinstance(choochoo_logger.handlers[0], logging.NullHandler)

    def test_default_produces_no_output(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("LOGLEVEL", raising=False)
        buf = StringIO()
        console = Console(file=buf, stderr=False)
        setup_logging(console)

        logging.getLogger("choochoo").warning("should be swallowed")
        assert buf.getvalue() == ""


# ---------------------------------------------------------------------------
# DEBUG log level
# ---------------------------------------------------------------------------


class TestDebugLogLevel:
    """LOGLEVEL=DEBUG attaches RichHandler."""

    def test_debug_level_is_set(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LOGLEVEL", "DEBUG")
        setup_logging(_make_console())

        assert logging.getLogger("choochoo").level == logging.DEBUG

    def test_debug_attaches_rich_handler(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LOGLEVEL", "DEBUG")
        setup_logging(_make_console())

        choochoo_logger = logging.getLogger("choochoo")
        assert len(choochoo_logger.handlers) == 1
        assert isinstance(choochoo_logger.handlers[0], RichHandler)

    def test_debug_rich_handler_shows_time(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LOGLEVEL", "DEBUG")
        setup_logging(_make_console())

        handler = logging.getLogger("choochoo").handlers[0]
        assert isinstance(handler, RichHandler)
        assert handler._log_render.show_time is True


# ---------------------------------------------------------------------------
# INFO log level
# ---------------------------------------------------------------------------


class TestInfoLogLevel:
    """LOGLEVEL=INFO attaches RichHandler."""

    def test_info_level_is_set(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LOGLEVEL", "INFO")
        setup_logging(_make_console())

        assert logging.getLogger("choochoo").level == logging.INFO

    def test_info_attaches_rich_handler(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LOGLEVEL", "INFO")
        setup_logging(_make_console())

        choochoo_logger = logging.getLogger("choochoo")
        assert len(choochoo_logger.handlers) == 1
        assert isinstance(choochoo_logger.handlers[0], RichHandler)

    def test_info_rich_handler_shows_time(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LOGLEVEL", "INFO")
        setup_logging(_make_console())

        handler = logging.getLogger("choochoo").handlers[0]
        assert isinstance(handler, RichHandler)
        assert handler._log_render.show_time is True


# ---------------------------------------------------------------------------
# WARNING log level (explicit)
# ---------------------------------------------------------------------------


class TestWarningLogLevel:
    """LOGLEVEL=WARNING attaches NullHandler."""

    def test_warning_attaches_null_handler(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LOGLEVEL", "WARNING")
        setup_logging(_make_console())

        choochoo_logger = logging.getLogger("choochoo")
        assert len(choochoo_logger.handlers) == 1
        assert isinstance(choochoo_logger.handlers[0], logging.NullHandler)


# ---------------------------------------------------------------------------
# Root logger is not modified
# ---------------------------------------------------------------------------


class TestRootLoggerUnmodified:
    """setup_logging does not touch the root logger."""

    def test_root_logger_handlers_unchanged(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LOGLEVEL", "DEBUG")
        root = logging.getLogger()
        handlers_before = list(root.handlers)
        level_before = root.level

        setup_logging(_make_console())

        assert root.handlers == handlers_before
        assert root.level == level_before


# ---------------------------------------------------------------------------
# Only choochoo logger is configured
# ---------------------------------------------------------------------------


class TestOnlyChoochooConfigured:
    """setup_logging only configures the 'choochoo' namespace logger."""

    def test_choochoo_logger_has_handler(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LOGLEVEL", "DEBUG")
        setup_logging(_make_console())

        assert len(logging.getLogger("choochoo").handlers) == 1

    def test_unrelated_logger_not_affected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LOGLEVEL", "DEBUG")
        other = logging.getLogger("some_other_logger")
        handlers_before = list(other.handlers)

        setup_logging(_make_console())

        assert other.handlers == handlers_before


# ---------------------------------------------------------------------------
# Library loggers do not leak output
# ---------------------------------------------------------------------------


class TestLibraryLoggersSilent:
    """Library loggers (aiosqlite, asyncio) are not affected by setup_logging."""

    @pytest.mark.parametrize("lib_name", ["aiosqlite", "asyncio"])
    def test_library_logger_has_no_choochoo_handlers(
        self, monkeypatch: pytest.MonkeyPatch, lib_name: str
    ) -> None:
        monkeypatch.setenv("LOGLEVEL", "DEBUG")
        setup_logging(_make_console())

        lib_logger = logging.getLogger(lib_name)
        for handler in lib_logger.handlers:
            assert not isinstance(handler, RichHandler)
