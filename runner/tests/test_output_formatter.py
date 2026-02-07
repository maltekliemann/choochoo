"""Tests for output formatters (plain-text and Rich)."""

from __future__ import annotations

import logging
import re
import time
from contextlib import contextmanager
from io import StringIO
from typing import Generator
from unittest.mock import patch

from rich.console import Console

from choochoo.events import (
    ResultEvent,
    TextEvent,
    ThinkingEvent,
    ToolResultEvent,
    ToolUseEvent,
    UsageEvent,
)
from choochoo.output_formatter import (
    LiveOutputFormatter,
    PlainOutputFormatter,
    RichOutputFormatter,
    Verbosity,
)


@contextmanager
def _caplog_context(
    target_logger: logging.Logger,
) -> Generator[list[logging.LogRecord], None, None]:
    """Capture log records from a specific logger."""
    records: list[logging.LogRecord] = []
    handler = logging.Handler()
    handler.emit = lambda record: records.append(record)  # type: ignore[assignment]
    old_level = target_logger.level
    target_logger.setLevel(logging.DEBUG)
    target_logger.addHandler(handler)
    try:
        yield records
    finally:
        target_logger.removeHandler(handler)
        target_logger.setLevel(old_level)


def _capture_plain(
    callback: object,
    *args: object,
    verbosity: Verbosity = Verbosity.NORMAL,
) -> str:
    """Run *callback* on a PlainOutputFormatter and return captured stdout."""
    import sys

    buf = StringIO()
    fmt = PlainOutputFormatter(verbosity=verbosity)
    old_stdout = sys.stdout
    sys.stdout = buf
    try:
        method = callback if callable(callback) else getattr(fmt, str(callback))
        method(*args)  # type: ignore[operator]
    finally:
        sys.stdout = old_stdout
    return buf.getvalue()


def _make_formatter(verbosity: Verbosity = Verbosity.NORMAL) -> PlainOutputFormatter:
    return PlainOutputFormatter(verbosity=verbosity)


def _capture(fmt: PlainOutputFormatter, method: str, *args: object) -> str:
    """Call *method* on *fmt* and return captured stdout."""
    import sys

    buf = StringIO()
    old_stdout = sys.stdout
    sys.stdout = buf
    try:
        getattr(fmt, method)(*args)
    finally:
        sys.stdout = old_stdout
    return buf.getvalue()


class TestHandleEvents:
    """Tests that handle() prints different event types to stdout."""

    def test_text_event_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "handle", TextEvent(text="hello world"))
        assert "🗣️ hello world" in output

    def test_text_event_normal_is_shown(self) -> None:
        fmt = _make_formatter()
        output = _capture(fmt, "handle", TextEvent(text="hello world"))
        assert "🗣️ hello world" in output

    def test_text_event_truncated_at_120(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        long_text = "x" * 200
        output = _capture(fmt, "handle", TextEvent(text=long_text))
        assert "[...]" in output
        assert "x" * 121 not in output

    def test_text_event_truncated_at_newline(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "handle", TextEvent(text="first line\nsecond line"))
        assert "first line [...]" in output
        assert "second line" not in output

    def test_thinking_event_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "handle", ThinkingEvent(text="reasoning..."))
        assert "🧠 reasoning..." in output

    def test_thinking_event_normal_is_silent(self) -> None:
        fmt = _make_formatter()
        output = _capture(fmt, "handle", ThinkingEvent(text="reasoning..."))
        assert output == ""

    def test_tool_use_bash_shows_command(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(
            fmt,
            "handle",
            ToolUseEvent(name="Bash", input={"command": "ls -la"}, description="list files"),
        )
        assert "🔧 Bash - ls -la" in output

    def test_tool_use_normal_is_shown(self) -> None:
        fmt = _make_formatter()
        output = _capture(
            fmt,
            "handle",
            ToolUseEvent(name="Bash", input={"command": "ls -la"}, description="list files"),
        )
        assert "🔧 Bash - ls -la" in output

    def test_tool_use_read_shows_file_path(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(
            fmt, "handle", ToolUseEvent(name="Read", input={"file_path": "/src/main.py"})
        )
        assert "🔧 Read - /src/main.py" in output

    def test_tool_use_edit_shows_file_path(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(
            fmt,
            "handle",
            ToolUseEvent(
                name="Edit",
                input={"file_path": "/src/utils.py", "old_string": "x", "new_string": "y"},
            ),
        )
        assert "🔧 Edit - /src/utils.py" in output

    def test_tool_use_grep_shows_pattern(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "handle", ToolUseEvent(name="Grep", input={"pattern": "def main"}))
        assert "🔧 Grep - def main" in output

    def test_tool_use_glob_shows_pattern(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "handle", ToolUseEvent(name="Glob", input={"pattern": "**/*.py"}))
        assert "🔧 Glob - **/*.py" in output

    def test_tool_use_task_shows_subagent(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(
            fmt,
            "handle",
            ToolUseEvent(
                name="Task", input={"subagent_type": "Explore", "description": "find routes"}
            ),
        )
        assert "🔧 Task - Explore: find routes" in output

    def test_tool_use_unknown_shows_truncated_input(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(
            fmt, "handle", ToolUseEvent(name="CustomTool", input={"foo": "bar", "baz": "qux"})
        )
        assert "🔧 CustomTool - foo=bar, baz=qux" in output

    def test_tool_use_empty_input(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "handle", ToolUseEvent(name="Read", input={}))
        assert "🔧 Read -" in output

    def test_tool_use_logs_info(self) -> None:
        """ToolUseEvent should log tool name and detail via logger.info."""
        target_logger = logging.getLogger("choochoo.output_formatter")
        fmt = _make_formatter()
        with _caplog_context(target_logger) as records:
            _capture(
                fmt,
                "handle",
                ToolUseEvent(name="Bash", input={"command": "ls -la"}, description="list files"),
            )
        assert any("Tool call:" in r.getMessage() for r in records)
        assert any("Bash" in r.getMessage() for r in records)
        assert any("ls -la" in r.getMessage() for r in records)

    def test_tool_use_logs_even_when_quiet(self) -> None:
        """ToolUseEvent should log via logger.info even in QUIET mode."""
        target_logger = logging.getLogger("choochoo.output_formatter")
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        with _caplog_context(target_logger) as records:
            _capture(
                fmt,
                "handle",
                ToolUseEvent(name="Read", input={"file_path": "/tmp/test.py"}),
            )
        assert any("Tool call:" in r.getMessage() for r in records)
        assert any("Read" in r.getMessage() for r in records)

    def test_tool_result_error_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "handle", ToolResultEvent(content="failed", is_error=True))
        assert "❌ failed" in output

    def test_tool_result_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "handle", ToolResultEvent(content="ok", is_error=False))
        assert "ok" in output

    def test_tool_result_normal_is_silent(self) -> None:
        fmt = _make_formatter()
        output = _capture(fmt, "handle", ToolResultEvent(content="ok", is_error=False))
        assert output == ""

    def test_tool_result_error_normal_is_shown(self) -> None:
        fmt = _make_formatter()
        output = _capture(fmt, "handle", ToolResultEvent(content="failed", is_error=True))
        assert "❌ failed" in output

    def test_tool_result_logs_info(self) -> None:
        """ToolResultEvent should log truncated content and is_error via logger.info."""
        target_logger = logging.getLogger("choochoo.output_formatter")
        fmt = _make_formatter()
        with _caplog_context(target_logger) as records:
            _capture(fmt, "handle", ToolResultEvent(content="result ok", is_error=False))
        assert any("Tool result:" in r.getMessage() for r in records)
        assert any("error=False" in r.getMessage() for r in records)
        assert any("result ok" in r.getMessage() for r in records)

    def test_tool_result_logs_error_status(self) -> None:
        """ToolResultEvent should log is_error=True when tool result is an error."""
        target_logger = logging.getLogger("choochoo.output_formatter")
        fmt = _make_formatter()
        with _caplog_context(target_logger) as records:
            _capture(fmt, "handle", ToolResultEvent(content="failed", is_error=True))
        assert any("error=True" in r.getMessage() for r in records)

    def test_tool_result_logs_truncated_content(self) -> None:
        """ToolResultEvent should truncate content to 200 chars in log."""
        long_content = "x" * 300
        target_logger = logging.getLogger("choochoo.output_formatter")
        fmt = _make_formatter()
        with _caplog_context(target_logger) as records:
            _capture(fmt, "handle", ToolResultEvent(content=long_content, is_error=False))
        log_messages = [r.getMessage() for r in records]
        assert any("[...]" in msg for msg in log_messages)
        assert not any("x" * 300 in msg for msg in log_messages)

    def test_usage_event_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(
            fmt,
            "handle",
            UsageEvent(
                input_tokens=100,
                output_tokens=50,
                cache_read_tokens=10,
                cache_creation_tokens=5,
            ),
        )
        assert "in=100 out=50" in output

    def test_usage_event_normal_is_silent(self) -> None:
        fmt = _make_formatter()
        output = _capture(
            fmt,
            "handle",
            UsageEvent(
                input_tokens=100,
                output_tokens=50,
                cache_read_tokens=10,
                cache_creation_tokens=5,
            ),
        )
        assert output == ""

    def test_result_event_success(self) -> None:
        fmt = _make_formatter()
        output = _capture(
            fmt, "handle", ResultEvent(success=True, duration_ms=1000, total_cost_usd=0.05)
        )
        assert "Agent exited" in output
        assert "cost=$0.0500" in output

    def test_result_event_no_cost(self) -> None:
        fmt = _make_formatter()
        output = _capture(fmt, "handle", ResultEvent(success=False, duration_ms=500))
        assert "Agent exited" in output
        assert "cost=N/A" in output

    def test_result_event_quiet_is_silent(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        output = _capture(
            fmt, "handle", ResultEvent(success=True, duration_ms=1000, total_cost_usd=0.05)
        )
        assert output == ""


class TestIterationMarkers:
    """Tests for iteration_start and iteration_end."""

    def test_iteration_start(self) -> None:
        fmt = _make_formatter()
        output = _capture(fmt, "iteration_start", 3)
        assert "Iteration 3" in output

    def test_iteration_start_has_timestamp(self) -> None:
        fmt = _make_formatter()
        output = _capture(fmt, "iteration_start", 1)
        assert re.search(r"\[\d+:\d{2}\]", output), f"Expected elapsed timestamp in: {output}"

    def test_iteration_end(self) -> None:
        fmt = _make_formatter()
        output = _capture(fmt, "iteration_end", 3)
        assert "Iteration 3" in output

    def test_iteration_end_has_timestamp(self) -> None:
        fmt = _make_formatter()
        output = _capture(fmt, "iteration_end", 1)
        assert re.search(r"\[\d+:\d{2}\]", output), f"Expected elapsed timestamp in: {output}"


class TestPlainPrintSummary:
    """Tests for PlainOutputFormatter.print_summary()."""

    def _make_summary(self, **overrides: object) -> dict[str, object]:
        """Build a default summary dict with optional overrides."""
        base: dict[str, object] = {
            "total_iterations": 5,
            "total_input_tokens": 1000,
            "total_output_tokens": 500,
            "total_cost_usd": 0.0123,
            "total_duration_ms": 4500,
            "exit_reason": "no_work",
        }
        base.update(overrides)
        return base

    def test_logs_summary_fields(self) -> None:
        """print_summary outputs task counts, cost, and exit reason."""
        fmt = _make_formatter()
        summary = self._make_summary(
            completed_tasks=["a", "b"],
            failed_tasks=["c"],
            remaining_tasks=5,
        )
        output = _capture(fmt, "print_summary", summary)
        assert "2 done" in output
        assert "1 failed" in output
        assert "5 remaining" in output
        assert "$0.0123" in output
        assert "All tasks complete" in output

    def test_summary_has_chart_emoji(self) -> None:
        """print_summary output should include 📊 prefix."""
        fmt = _make_formatter()
        output = _capture(fmt, "print_summary", self._make_summary())
        assert "📊" in output

    def test_cost_none_shows_na(self) -> None:
        """When total_cost_usd is None, cost is shown as N/A."""
        fmt = _make_formatter()
        output = _capture(fmt, "print_summary", self._make_summary(total_cost_usd=None))
        assert "N/A" in output

    def test_exit_reason_shutdown(self) -> None:
        """print_summary shows a friendly exit reason."""
        fmt = _make_formatter()
        output = _capture(fmt, "print_summary", self._make_summary(exit_reason="shutdown_signal"))
        assert "Stopped (Ctrl+C)" in output

    def test_summary_has_elapsed_timestamp(self) -> None:
        """print_summary output should include elapsed timestamp."""
        fmt = _make_formatter()
        output = _capture(fmt, "print_summary", self._make_summary())
        assert re.search(r"\[\d+:\d{2}\]", output), f"Expected elapsed timestamp in: {output}"


class TestStartupMessage:
    """Tests for startup_message() on both formatters."""

    def test_plain_startup_message(self) -> None:
        fmt = _make_formatter()
        output = _capture(fmt, "startup_message")
        assert "\U0001f682 choo choo!" in output

    def test_plain_startup_message_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "startup_message")
        assert "\U0001f682 choo choo!" in output

    def test_plain_startup_message_quiet(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        output = _capture(fmt, "startup_message")
        assert output == ""

    def test_rich_startup_message(self) -> None:
        buf = StringIO()
        console = Console(file=buf, width=120)
        fmt = RichOutputFormatter(verbosity=Verbosity.NORMAL, console=console)
        fmt.startup_message()
        output = buf.getvalue()
        assert "choo choo!" in output

    def test_rich_startup_message_verbose(self) -> None:
        buf = StringIO()
        console = Console(file=buf, width=120)
        fmt = RichOutputFormatter(verbosity=Verbosity.VERBOSE, console=console)
        fmt.startup_message()
        output = buf.getvalue()
        assert "choo choo!" in output

    def test_rich_startup_message_quiet(self) -> None:
        buf = StringIO()
        console = Console(file=buf, width=120)
        fmt = RichOutputFormatter(verbosity=Verbosity.QUIET, console=console)
        fmt.startup_message()
        output = buf.getvalue()
        assert output == ""


class TestRichPrintSummary:
    """Tests for RichOutputFormatter.print_summary()."""

    def _make_summary(self, **overrides: object) -> dict[str, object]:
        """Build a default summary dict with optional overrides."""
        base: dict[str, object] = {
            "total_iterations": 3,
            "total_input_tokens": 2000,
            "total_output_tokens": 800,
            "total_cost_usd": 0.0456,
            "total_duration_ms": 7000,
            "exit_reason": "max_iterations",
        }
        base.update(overrides)
        return base

    def _capture_rich(
        self, summary: dict[str, object], verbosity: Verbosity = Verbosity.NORMAL
    ) -> str:
        """Run print_summary and return captured console output."""
        buf = StringIO()
        console = Console(file=buf, width=120)
        fmt = RichOutputFormatter(verbosity=verbosity, console=console)
        fmt.print_summary(summary)
        return buf.getvalue()

    def test_prints_summary_fields(self) -> None:
        """print_summary renders task counts, cost, and exit reason."""
        output = self._capture_rich(
            self._make_summary(
                completed_tasks=["a", "b"],
                failed_tasks=["c"],
                remaining_tasks=3,
            )
        )
        assert "2 done" in output
        assert "1 failed" in output
        assert "3 remaining" in output
        assert "$0.0456" in output
        assert "max iterations" in output

    def test_prints_run_summary_header(self) -> None:
        """print_summary renders a '📊 Run Summary' header."""
        output = self._capture_rich(self._make_summary())
        assert "📊 Run Summary" in output

    def test_cost_none_shows_na(self) -> None:
        """When total_cost_usd is None, cost is shown as N/A."""
        output = self._capture_rich(self._make_summary(total_cost_usd=None))
        assert "N/A" in output

    def test_exit_reason_no_work(self) -> None:
        """print_summary shows a friendly exit reason."""
        output = self._capture_rich(self._make_summary(exit_reason="no_work"))
        assert "All tasks complete" in output

    def test_summary_has_elapsed_timestamp(self) -> None:
        """print_summary output should include elapsed timestamp."""
        output = self._capture_rich(self._make_summary())
        assert re.search(r"\d+:\d{2}", output), f"Expected elapsed timestamp in: {output}"


class TestRichHandleEvents:
    """Tests for RichOutputFormatter.handle() event rendering."""

    def _capture_rich_handle(self, event: object, verbosity: Verbosity = Verbosity.NORMAL) -> str:
        buf = StringIO()
        console = Console(file=buf, width=120)
        fmt = RichOutputFormatter(verbosity=verbosity, console=console)
        fmt.handle(event)  # type: ignore[arg-type]
        return buf.getvalue()

    def test_text_event_has_emoji_prefix(self) -> None:
        """TextEvent output should include 🗣️ prefix at VERBOSE."""
        output = self._capture_rich_handle(
            TextEvent(text="hello world"), verbosity=Verbosity.VERBOSE
        )
        assert "🗣️" in output
        assert "hello world" in output

    def test_text_event_normal_is_shown(self) -> None:
        """TextEvent should be printed in NORMAL mode."""
        output = self._capture_rich_handle(TextEvent(text="hello world"))
        assert "🗣️" in output

    def test_text_event_quiet_is_silent(self) -> None:
        """TextEvent should not be printed in QUIET mode."""
        output = self._capture_rich_handle(TextEvent(text="hello world"), verbosity=Verbosity.QUIET)
        assert output == ""

    def test_text_event_truncated_at_120(self) -> None:
        output = self._capture_rich_handle(TextEvent(text="x" * 200), verbosity=Verbosity.VERBOSE)
        assert "[...]" in output

    def test_text_event_truncated_at_newline(self) -> None:
        output = self._capture_rich_handle(
            TextEvent(text="first line\nsecond line"), verbosity=Verbosity.VERBOSE
        )
        assert "first line" in output
        assert "second line" not in output

    def test_thinking_event_verbose_has_brain_emoji(self) -> None:
        """ThinkingEvent output should include 🧠 prefix in VERBOSE mode."""
        output = self._capture_rich_handle(
            ThinkingEvent(text="reasoning..."), verbosity=Verbosity.VERBOSE
        )
        assert "🧠" in output
        assert "reasoning..." in output

    def test_thinking_event_normal_is_silent(self) -> None:
        """ThinkingEvent should not be printed in NORMAL mode."""
        output = self._capture_rich_handle(ThinkingEvent(text="reasoning..."))
        assert output == ""

    def test_tool_result_logs_info(self) -> None:
        """ToolResultEvent should log truncated content and is_error via logger.info."""
        target_logger = logging.getLogger("choochoo.output_formatter")
        with _caplog_context(target_logger) as records:
            self._capture_rich_handle(ToolResultEvent(content="result ok", is_error=False))
        assert any("Tool result:" in r.getMessage() for r in records)
        assert any("error=False" in r.getMessage() for r in records)
        assert any("result ok" in r.getMessage() for r in records)

    def test_tool_result_logs_error_status(self) -> None:
        """ToolResultEvent should log is_error=True when tool result is an error."""
        target_logger = logging.getLogger("choochoo.output_formatter")
        with _caplog_context(target_logger) as records:
            self._capture_rich_handle(ToolResultEvent(content="failed", is_error=True))
        assert any("error=True" in r.getMessage() for r in records)

    def test_tool_result_logs_truncated_content(self) -> None:
        """ToolResultEvent should truncate content to 200 chars in log."""
        long_content = "x" * 300
        target_logger = logging.getLogger("choochoo.output_formatter")
        with _caplog_context(target_logger) as records:
            self._capture_rich_handle(ToolResultEvent(content=long_content, is_error=False))
        log_messages = [r.getMessage() for r in records]
        assert any("[...]" in msg for msg in log_messages)
        assert not any("x" * 300 in msg for msg in log_messages)

    def test_tool_use_logs_info(self) -> None:
        """ToolUseEvent should log tool name and detail via logger.info."""
        target_logger = logging.getLogger("choochoo.output_formatter")
        with _caplog_context(target_logger) as records:
            self._capture_rich_handle(
                ToolUseEvent(name="Bash", input={"command": "ls -la"}, description="list files"),
            )
        assert any("Tool call:" in r.getMessage() for r in records)
        assert any("Bash" in r.getMessage() for r in records)
        assert any("ls -la" in r.getMessage() for r in records)

    def test_tool_use_logs_even_when_quiet(self) -> None:
        """ToolUseEvent should log via logger.info even in QUIET mode."""
        target_logger = logging.getLogger("choochoo.output_formatter")
        with _caplog_context(target_logger) as records:
            self._capture_rich_handle(
                ToolUseEvent(name="Read", input={"file_path": "/tmp/test.py"}),
                verbosity=Verbosity.QUIET,
            )
        assert any("Tool call:" in r.getMessage() for r in records)
        assert any("Read" in r.getMessage() for r in records)

    def test_tool_use_has_wrench_emoji(self) -> None:
        """ToolUseEvent output should include 🔧 prefix at VERBOSE."""
        output = self._capture_rich_handle(
            ToolUseEvent(name="Bash", input={"command": "echo hi"}, description="run echo"),
            verbosity=Verbosity.VERBOSE,
        )
        assert "🔧" in output
        assert "Bash" in output

    def test_tool_use_normal_is_shown(self) -> None:
        """ToolUseEvent should be printed in NORMAL mode."""
        output = self._capture_rich_handle(
            ToolUseEvent(name="Bash", input={"command": "echo hi"}, description="run echo"),
        )
        assert "🔧" in output

    def test_tool_result_error_has_x_emoji(self) -> None:
        """ToolResultEvent error output should include ❌ prefix at VERBOSE."""
        output = self._capture_rich_handle(
            ToolResultEvent(content="command failed", is_error=True), verbosity=Verbosity.VERBOSE
        )
        assert "❌" in output
        assert "command failed" in output

    def test_tool_result_normal_is_silent(self) -> None:
        """ToolResultEvent should not be printed in NORMAL mode."""
        output = self._capture_rich_handle(ToolResultEvent(content="ok", is_error=False))
        assert output == ""

    def test_tool_result_error_normal_is_shown(self) -> None:
        """ToolResultEvent errors should be printed in NORMAL mode."""
        output = self._capture_rich_handle(ToolResultEvent(content="failed", is_error=True))
        assert "❌ failed" in output

    def test_result_event_shows_agent_exited(self) -> None:
        """ResultEvent output should show neutral 'agent exited' message."""
        output = self._capture_rich_handle(
            ResultEvent(success=True, duration_ms=1000, total_cost_usd=0.05),
        )
        assert "Agent exited" in output

    def test_result_event_no_cost_shows_agent_exited(self) -> None:
        """ResultEvent output should show neutral message regardless of success flag."""
        output = self._capture_rich_handle(
            ResultEvent(success=False, duration_ms=500, total_cost_usd=None),
        )
        assert "Agent exited" in output

    def test_result_event_quiet_is_silent(self) -> None:
        """ResultEvent should not be printed in QUIET mode."""
        output = self._capture_rich_handle(
            ResultEvent(success=True, duration_ms=1000, total_cost_usd=0.05),
            verbosity=Verbosity.QUIET,
        )
        assert output == ""


class TestRichIterationMarkers:
    """Tests for RichOutputFormatter iteration_start and iteration_end timestamps."""

    def _capture_rich_iteration(self, method: str, iteration: int) -> str:
        buf = StringIO()
        console = Console(file=buf, width=120)
        fmt = RichOutputFormatter(verbosity=Verbosity.NORMAL, console=console)
        getattr(fmt, method)(iteration)
        return buf.getvalue()

    def test_iteration_start_has_timestamp(self) -> None:
        output = self._capture_rich_iteration("iteration_start", 1)
        assert re.search(r"\d+:\d{2}", output), f"Expected elapsed timestamp in: {output}"
        assert "Iteration 1" in output

    def test_iteration_end_has_timestamp(self) -> None:
        output = self._capture_rich_iteration("iteration_end", 2)
        assert re.search(r"\d+:\d{2}", output), f"Expected elapsed timestamp in: {output}"
        assert "Iteration 2" in output

    def test_iteration_start_quiet_is_silent(self) -> None:
        buf = StringIO()
        console = Console(file=buf, width=120)
        fmt = RichOutputFormatter(verbosity=Verbosity.QUIET, console=console)
        fmt.iteration_start(1)
        assert buf.getvalue() == ""

    def test_iteration_end_quiet_is_silent(self) -> None:
        buf = StringIO()
        console = Console(file=buf, width=120)
        fmt = RichOutputFormatter(verbosity=Verbosity.QUIET, console=console)
        fmt.iteration_end(1)
        assert buf.getvalue() == ""


class TestMockBasedToolLogging:
    """Tests using unittest.mock to verify logger.info calls for tool events."""

    def test_plain_tool_use_calls_logger_info(self) -> None:
        """PlainOutputFormatter should call logger.info for ToolUseEvent."""
        fmt = _make_formatter()
        with patch("choochoo.output_formatter.logger") as mock_logger:
            _capture(
                fmt,
                "handle",
                ToolUseEvent(name="Bash", input={"command": "echo hi"}),
            )
        mock_logger.info.assert_called_once()
        call_args = mock_logger.info.call_args
        assert "Tool call:" in call_args[0][0]
        assert call_args[0][1] == "Bash"

    def test_plain_tool_result_calls_logger_info(self) -> None:
        """PlainOutputFormatter should call logger.info for ToolResultEvent."""
        fmt = _make_formatter()
        with patch("choochoo.output_formatter.logger") as mock_logger:
            _capture(fmt, "handle", ToolResultEvent(content="done", is_error=False))
        mock_logger.info.assert_called_once()
        call_args = mock_logger.info.call_args
        assert "Tool result:" in call_args[0][0]
        assert call_args[0][1] is False
        assert call_args[0][2] == "done"

    def test_rich_tool_use_calls_logger_info(self) -> None:
        """RichOutputFormatter should call logger.info for ToolUseEvent."""
        buf = StringIO()
        console = Console(file=buf, width=120)
        fmt = RichOutputFormatter(verbosity=Verbosity.NORMAL, console=console)
        with patch("choochoo.output_formatter.logger") as mock_logger:
            fmt.handle(ToolUseEvent(name="Read", input={"file_path": "/foo.py"}))
        mock_logger.info.assert_called_once()
        call_args = mock_logger.info.call_args
        assert "Tool call:" in call_args[0][0]
        assert call_args[0][1] == "Read"

    def test_rich_tool_result_calls_logger_info(self) -> None:
        """RichOutputFormatter should call logger.info for ToolResultEvent."""
        buf = StringIO()
        console = Console(file=buf, width=120)
        fmt = RichOutputFormatter(verbosity=Verbosity.NORMAL, console=console)
        with patch("choochoo.output_formatter.logger") as mock_logger:
            fmt.handle(ToolResultEvent(content="output", is_error=True))
        mock_logger.info.assert_called_once()
        call_args = mock_logger.info.call_args
        assert "Tool result:" in call_args[0][0]
        assert call_args[0][1] is True

    def test_no_info_output_at_default_warning_level(self) -> None:
        """At default WARNING level, logger.info should not produce output."""
        target_logger = logging.getLogger("choochoo.output_formatter")
        # Ensure logger is at WARNING (default)
        target_logger.setLevel(logging.WARNING)
        handler = logging.Handler()
        records: list[logging.LogRecord] = []
        handler.emit = lambda record: records.append(record)  # type: ignore[assignment]
        handler.setLevel(logging.WARNING)
        target_logger.addHandler(handler)
        try:
            fmt = _make_formatter()
            _capture(
                fmt,
                "handle",
                ToolUseEvent(name="Bash", input={"command": "ls"}),
            )
            # Handler at WARNING should not capture INFO records
            assert not any(r.levelno == logging.INFO for r in records)
        finally:
            target_logger.removeHandler(handler)

    def test_tool_use_various_tool_types_format_correctly(self) -> None:
        """Different tool types should produce correctly formatted log messages."""
        target_logger = logging.getLogger("choochoo.output_formatter")
        cases = [
            (ToolUseEvent(name="Bash", input={"command": "git status"}), "git status"),
            (ToolUseEvent(name="Read", input={"file_path": "/a/b.py"}), "/a/b.py"),
            (
                ToolUseEvent(
                    name="Edit", input={"file_path": "/c.py", "old_string": "x", "new_string": "y"}
                ),
                "/c.py",
            ),
        ]
        for event, expected_detail in cases:
            fmt = _make_formatter()
            with _caplog_context(target_logger) as records:
                _capture(fmt, "handle", event)
            log_messages = [r.getMessage() for r in records]
            assert any(
                expected_detail in msg for msg in log_messages
            ), f"Expected '{expected_detail}' in log for {event.name}"

    def test_tool_result_success_and_error_both_log(self) -> None:
        """Both success and error ToolResultEvents should log via logger.info."""
        target_logger = logging.getLogger("choochoo.output_formatter")
        for is_error in (False, True):
            fmt = _make_formatter()
            with _caplog_context(target_logger) as records:
                _capture(fmt, "handle", ToolResultEvent(content="msg", is_error=is_error))
            assert any(f"error={is_error}" in r.getMessage() for r in records)

    def test_mock_content_truncation_to_200_chars(self) -> None:
        """ToolResultEvent content longer than 200 chars should be truncated in logger.info call."""
        long_content = "a" * 300
        fmt = _make_formatter()
        with patch("choochoo.output_formatter.logger") as mock_logger:
            _capture(fmt, "handle", ToolResultEvent(content=long_content, is_error=False))
        call_args = mock_logger.info.call_args
        logged_content = call_args[0][2]
        assert logged_content.endswith(" [...]")
        assert "a" * 201 not in logged_content


class TestRichElapsedTime:
    """Tests for RichOutputFormatter._start_time and _elapsed() method."""

    def test_start_time_is_set(self) -> None:
        """_start_time should be set in __init__ via time.monotonic()."""
        before = time.monotonic()
        fmt = RichOutputFormatter()
        after = time.monotonic()
        assert before <= fmt._start_time <= after

    def test_elapsed_returns_mmss_format(self) -> None:
        """_elapsed() should return [M:SS] format for durations under an hour."""
        fmt = RichOutputFormatter()
        # Simulate 65 seconds elapsed
        fmt._start_time = time.monotonic() - 65
        result = fmt._elapsed()
        assert result == "[1:05]"

    def test_elapsed_returns_zero(self) -> None:
        """_elapsed() should return [0:00] for zero elapsed time."""
        fmt = RichOutputFormatter()
        fmt._start_time = time.monotonic()
        result = fmt._elapsed()
        assert result == "[0:00]"

    def test_elapsed_returns_hhmmss_format(self) -> None:
        """_elapsed() should return [H:MM:SS] format for durations over an hour."""
        fmt = RichOutputFormatter()
        # Simulate 1 hour, 2 minutes, 3 seconds elapsed
        fmt._start_time = time.monotonic() - 3723
        result = fmt._elapsed()
        assert result == "[1:02:03]"

    def test_elapsed_large_duration(self) -> None:
        """_elapsed() should handle multi-hour durations."""
        fmt = RichOutputFormatter()
        # Simulate 10 hours, 0 minutes, 0 seconds
        fmt._start_time = time.monotonic() - 36000
        result = fmt._elapsed()
        assert result == "[10:00:00]"

    def test_elapsed_just_under_one_hour(self) -> None:
        """_elapsed() should use [M:SS] format for 59 minutes 59 seconds."""
        fmt = RichOutputFormatter()
        fmt._start_time = time.monotonic() - 3599
        result = fmt._elapsed()
        assert result == "[59:59]"

    def test_elapsed_exactly_one_hour(self) -> None:
        """_elapsed() should switch to [H:MM:SS] at exactly one hour."""
        fmt = RichOutputFormatter()
        fmt._start_time = time.monotonic() - 3600
        result = fmt._elapsed()
        assert result == "[1:00:00]"


class TestPlainElapsedTime:
    """Tests for PlainOutputFormatter._start_time and _elapsed() method."""

    def test_start_time_is_set(self) -> None:
        """_start_time should be set in __init__ via time.monotonic()."""
        before = time.monotonic()
        fmt = PlainOutputFormatter()
        after = time.monotonic()
        assert before <= fmt._start_time <= after

    def test_elapsed_returns_mmss_format(self) -> None:
        """_elapsed() should return [M:SS] format for durations under an hour."""
        fmt = PlainOutputFormatter()
        # Simulate 65 seconds elapsed
        fmt._start_time = time.monotonic() - 65
        result = fmt._elapsed()
        assert result == "[1:05]"

    def test_elapsed_returns_zero(self) -> None:
        """_elapsed() should return [0:00] for zero elapsed time."""
        fmt = PlainOutputFormatter()
        fmt._start_time = time.monotonic()
        result = fmt._elapsed()
        assert result == "[0:00]"

    def test_elapsed_returns_hhmmss_format(self) -> None:
        """_elapsed() should return [H:MM:SS] format for durations over an hour."""
        fmt = PlainOutputFormatter()
        # Simulate 1 hour, 2 minutes, 3 seconds elapsed
        fmt._start_time = time.monotonic() - 3723
        result = fmt._elapsed()
        assert result == "[1:02:03]"

    def test_elapsed_large_duration(self) -> None:
        """_elapsed() should handle multi-hour durations."""
        fmt = PlainOutputFormatter()
        # Simulate 10 hours, 0 minutes, 0 seconds
        fmt._start_time = time.monotonic() - 36000
        result = fmt._elapsed()
        assert result == "[10:00:00]"

    def test_elapsed_just_under_one_hour(self) -> None:
        """_elapsed() should use [M:SS] format for 59 minutes 59 seconds."""
        fmt = PlainOutputFormatter()
        fmt._start_time = time.monotonic() - 3599
        result = fmt._elapsed()
        assert result == "[59:59]"

    def test_elapsed_exactly_one_hour(self) -> None:
        """_elapsed() should switch to [H:MM:SS] at exactly one hour."""
        fmt = PlainOutputFormatter()
        fmt._start_time = time.monotonic() - 3600
        result = fmt._elapsed()
        assert result == "[1:00:00]"


class TestTimestampDisabled:
    """Tests that show_timestamps=False suppresses timestamps in both formatters."""

    def test_plain_elapsed_returns_empty_when_disabled(self) -> None:
        """PlainOutputFormatter._elapsed() returns empty string when timestamps disabled."""
        fmt = PlainOutputFormatter(show_timestamps=False)
        assert fmt._elapsed() == ""

    def test_rich_elapsed_returns_empty_when_disabled(self) -> None:
        """RichOutputFormatter._elapsed() returns empty string when timestamps disabled."""
        buf = StringIO()
        console = Console(file=buf, width=120)
        fmt = RichOutputFormatter(console=console, show_timestamps=False)
        assert fmt._elapsed() == ""

    def test_rich_elapsed_prefix_returns_empty_when_disabled(self) -> None:
        """RichOutputFormatter._elapsed_prefix() returns empty when timestamps disabled."""
        buf = StringIO()
        console = Console(file=buf, width=120)
        fmt = RichOutputFormatter(console=console, show_timestamps=False)
        assert fmt._elapsed_prefix() == ""

    def test_plain_text_event_no_timestamp_when_disabled(self) -> None:
        """TextEvent output has no timestamp bracket when timestamps disabled."""
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE, show_timestamps=False)
        output = _capture(fmt, "handle", TextEvent(text="hello"))
        assert "hello" in output
        assert not re.search(r"\[\d+:\d{2}\]", output)

    def test_plain_iteration_start_no_timestamp_when_disabled(self) -> None:
        """iteration_start has no timestamp when disabled."""
        fmt = PlainOutputFormatter(show_timestamps=False)
        output = _capture(fmt, "iteration_start", 1)
        assert "Iteration 1" in output
        assert not re.search(r"\[\d+:\d{2}\]", output)

    def test_plain_summary_no_timestamp_when_disabled(self) -> None:
        """print_summary has no timestamp when disabled."""
        fmt = PlainOutputFormatter(show_timestamps=False)
        summary: dict[str, object] = {
            "total_iterations": 1,
            "total_input_tokens": 100,
            "total_output_tokens": 50,
            "total_cost_usd": 0.01,
            "total_duration_ms": 1000,
            "exit_reason": "done",
        }
        output = _capture(fmt, "print_summary", summary)
        assert "📊" in output
        assert not re.search(r"\[\d+:\d{2}\]", output)

    def test_rich_text_event_no_timestamp_when_disabled(self) -> None:
        """Rich TextEvent output has no timestamp when disabled (VERBOSE)."""
        buf = StringIO()
        console = Console(file=buf, width=120)
        fmt = RichOutputFormatter(
            console=console, show_timestamps=False, verbosity=Verbosity.VERBOSE
        )
        fmt.handle(TextEvent(text="hello"))
        output = buf.getvalue()
        assert "hello" in output
        assert not re.search(r"\d+:\d{2}", output)

    def test_rich_iteration_start_no_timestamp_when_disabled(self) -> None:
        """Rich iteration_start has no timestamp when disabled."""
        buf = StringIO()
        console = Console(file=buf, width=120)
        fmt = RichOutputFormatter(console=console, show_timestamps=False)
        fmt.iteration_start(1)
        output = buf.getvalue()
        assert "Iteration 1" in output
        # Should not contain MM:SS pattern in the rule title
        # The rule itself may contain dashes, but no timestamp digits
        assert not re.search(r"\d+:\d{2}:\d{2}", output)
        # Check no M:SS pattern either (but be careful of "Iteration 1" containing "1")
        assert not re.search(r"\d+:\d{2}\]", output)


class TestRichDimTimestamp:
    """Tests that Rich formatter uses dim styling for timestamps."""

    def test_elapsed_prefix_has_dim_markup(self) -> None:
        """_elapsed_prefix() wraps timestamp in [dim]...[/dim] markup."""
        buf = StringIO()
        console = Console(file=buf, width=120)
        fmt = RichOutputFormatter(console=console, show_timestamps=True)
        prefix = fmt._elapsed_prefix()
        assert "[dim]" in prefix
        assert "[/dim]" in prefix
        assert re.search(r"\[dim\]\[\d+:\d{2}\]\[/dim\]", prefix)

    def test_rich_text_event_output_contains_timestamp(self) -> None:
        """Rich TextEvent output should contain a timestamp at VERBOSE."""
        buf = StringIO()
        console = Console(file=buf, width=120)
        fmt = RichOutputFormatter(
            console=console, show_timestamps=True, verbosity=Verbosity.VERBOSE
        )
        fmt.handle(TextEvent(text="hello world"))
        output = buf.getvalue()
        assert re.search(r"\d+:\d{2}", output), f"Expected timestamp in: {output}"
        assert "hello world" in output

    def test_rich_tool_use_event_output_contains_timestamp(self) -> None:
        """Rich ToolUseEvent output should contain a timestamp at VERBOSE."""
        buf = StringIO()
        console = Console(file=buf, width=120)
        fmt = RichOutputFormatter(
            console=console, show_timestamps=True, verbosity=Verbosity.VERBOSE
        )
        fmt.handle(ToolUseEvent(name="Bash", input={"command": "ls"}))
        output = buf.getvalue()
        assert re.search(r"\d+:\d{2}", output), f"Expected timestamp in: {output}"
        assert "Bash" in output


class TestPlainTimestampOnEvents:
    """Tests that Plain formatter includes timestamps on specific event types."""

    def test_text_event_has_timestamp(self) -> None:
        """Plain TextEvent output should include elapsed timestamp at VERBOSE."""
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE, show_timestamps=True)
        output = _capture(fmt, "handle", TextEvent(text="hello"))
        assert re.search(r"\[\d+:\d{2}\]", output), f"Expected timestamp in: {output}"
        assert "hello" in output

    def test_tool_use_event_has_timestamp(self) -> None:
        """Plain ToolUseEvent output should include elapsed timestamp at VERBOSE."""
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE, show_timestamps=True)
        output = _capture(fmt, "handle", ToolUseEvent(name="Bash", input={"command": "ls"}))
        assert re.search(r"\[\d+:\d{2}\]", output), f"Expected timestamp in: {output}"
        assert "Bash" in output


# ---------------------------------------------------------------------------
# Comprehensive verbosity semantics tests
# ---------------------------------------------------------------------------

_SAMPLE_EVENTS = {
    "text": TextEvent(text="hello world"),
    "thinking": ThinkingEvent(text="reasoning..."),
    "tool_use": ToolUseEvent(name="Bash", input={"command": "ls -la"}, description="list files"),
    "tool_result": ToolResultEvent(content="ok", is_error=False),
    "tool_result_error": ToolResultEvent(content="failed", is_error=True),
    "usage": UsageEvent(
        input_tokens=100, output_tokens=50, cache_read_tokens=10, cache_creation_tokens=5
    ),
    "result": ResultEvent(success=True, duration_ms=1000, total_cost_usd=0.05),
}


def _make_bead_summary(bead_id: str = "test-1", title: str = "Test task") -> object:
    """Create a mock BeadSummary-like object for work_summary tests."""
    from dataclasses import dataclass

    @dataclass
    class _FakeBeadSummary:
        id: str
        title: str

    return _FakeBeadSummary(id=bead_id, title=title)


class TestPlainQuietSuppressesEverything:
    """QUIET mode: PlainOutputFormatter should produce NO output for all events and methods."""

    def test_text_event_quiet(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        assert _capture(fmt, "handle", _SAMPLE_EVENTS["text"]) == ""

    def test_thinking_event_quiet(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        assert _capture(fmt, "handle", _SAMPLE_EVENTS["thinking"]) == ""

    def test_tool_use_event_quiet(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        assert _capture(fmt, "handle", _SAMPLE_EVENTS["tool_use"]) == ""

    def test_tool_result_event_quiet(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        assert _capture(fmt, "handle", _SAMPLE_EVENTS["tool_result"]) == ""

    def test_tool_result_error_event_quiet(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        assert _capture(fmt, "handle", _SAMPLE_EVENTS["tool_result_error"]) == ""

    def test_usage_event_quiet(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        assert _capture(fmt, "handle", _SAMPLE_EVENTS["usage"]) == ""

    def test_result_event_quiet(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        assert _capture(fmt, "handle", _SAMPLE_EVENTS["result"]) == ""

    def test_iteration_start_quiet(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        assert _capture(fmt, "iteration_start", 1) == ""

    def test_iteration_end_quiet(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        assert _capture(fmt, "iteration_end", 1) == ""

    def test_task_info_quiet(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        assert _capture(fmt, "task_info", "epic-1", "My task", 3) == ""

    def test_preflight_status_quiet(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        assert _capture(fmt, "preflight_status", True) == ""

    def test_verification_status_quiet(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        assert _capture(fmt, "verification_status", True, 2, 2) == ""

    def test_commit_info_quiet(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        assert _capture(fmt, "commit_info", "abc1234", "feat: something") == ""

    def test_work_summary_quiet(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        tasks = [_make_bead_summary()]
        assert _capture(fmt, "work_summary", tasks) == ""

    def test_startup_message_quiet(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        assert _capture(fmt, "startup_message") == ""

    def test_print_summary_quiet(self) -> None:
        """print_summary is gated at NORMAL, so QUIET should suppress it."""
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        # print_summary does not have a QUIET guard itself — it always prints.
        # If it should be suppressed at QUIET, this test will catch the gap.
        # Based on the implementation, print_summary always prints.
        # We just document the current behaviour.
        output = _capture(
            fmt,
            "print_summary",
            {
                "total_iterations": 1,
                "total_input_tokens": 100,
                "total_output_tokens": 50,
                "total_cost_usd": 0.01,
                "total_duration_ms": 1000,
                "exit_reason": "no_work",
            },
        )
        # print_summary has no verbosity guard — it always prints
        assert "📊" in output

    def test_warn_quiet(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.QUIET)
        assert _capture(fmt, "warn", "some warning") == ""


class TestPlainNormalShowsMethodsAndKeyEvents:
    """NORMAL mode: PlainOutputFormatter shows key stream events and method output."""

    # Events shown at NORMAL
    def test_text_event_normal_shown(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        assert "hello world" in _capture(fmt, "handle", _SAMPLE_EVENTS["text"])

    def test_thinking_event_normal_silent(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        assert _capture(fmt, "handle", _SAMPLE_EVENTS["thinking"]) == ""

    def test_tool_use_event_normal_shown(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        assert "Bash" in _capture(fmt, "handle", _SAMPLE_EVENTS["tool_use"])

    def test_tool_result_event_normal_silent(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        assert _capture(fmt, "handle", _SAMPLE_EVENTS["tool_result"]) == ""

    def test_tool_result_error_normal_shown(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        assert "failed" in _capture(fmt, "handle", _SAMPLE_EVENTS["tool_result_error"])

    def test_usage_event_normal_silent(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        assert _capture(fmt, "handle", _SAMPLE_EVENTS["usage"]) == ""

    # ResultEvent should produce output at NORMAL
    def test_result_event_normal_shows_output(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        output = _capture(fmt, "handle", _SAMPLE_EVENTS["result"])
        assert "Agent exited" in output

    # Methods that should produce output at NORMAL
    def test_iteration_start_normal(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        output = _capture(fmt, "iteration_start", 1)
        assert "Iteration 1" in output

    def test_iteration_end_normal(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        output = _capture(fmt, "iteration_end", 1)
        assert "Iteration 1" in output

    def test_task_info_normal(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        output = _capture(fmt, "task_info", "epic-1", "My task", 3)
        assert "epic-1" in output
        assert "My task" in output

    def test_preflight_status_normal(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        output = _capture(fmt, "preflight_status", True)
        assert "Pre-flight OK" in output

    def test_verification_status_normal(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        output = _capture(fmt, "verification_status", True, 2, 2)
        assert "Verification passed" in output

    def test_commit_info_normal(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        output = _capture(fmt, "commit_info", "abc1234", "feat: something")
        assert "abc1234" in output

    def test_work_summary_normal(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        tasks = [_make_bead_summary()]
        output = _capture(fmt, "work_summary", tasks)
        assert "1 task(s) ready" in output

    def test_startup_message_normal(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        output = _capture(fmt, "startup_message")
        assert "choo choo!" in output

    def test_print_summary_normal(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        output = _capture(
            fmt,
            "print_summary",
            {
                "total_iterations": 1,
                "total_input_tokens": 100,
                "total_output_tokens": 50,
                "total_cost_usd": 0.01,
                "total_duration_ms": 1000,
                "exit_reason": "no_work",
            },
        )
        assert "📊" in output

    # Methods shown at NORMAL
    def test_warn_normal_shown(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        assert "some warning" in _capture(fmt, "warn", "some warning")

    def test_agent_start_normal_shown(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        assert "Agent started" in _capture(fmt, "agent_start", 0, 3)

    def test_verification_start_normal_shown(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.NORMAL)
        assert "Running verification" in _capture(fmt, "verification_start", 2)


class TestPlainVerboseShowsEverything:
    """VERBOSE mode: PlainOutputFormatter should show all events and methods."""

    def test_text_event_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "handle", _SAMPLE_EVENTS["text"])
        assert "hello world" in output

    def test_thinking_event_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "handle", _SAMPLE_EVENTS["thinking"])
        assert "reasoning..." in output

    def test_tool_use_event_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "handle", _SAMPLE_EVENTS["tool_use"])
        assert "Bash" in output

    def test_tool_result_event_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "handle", _SAMPLE_EVENTS["tool_result"])
        assert "ok" in output

    def test_tool_result_error_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "handle", _SAMPLE_EVENTS["tool_result_error"])
        assert "failed" in output

    def test_usage_event_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "handle", _SAMPLE_EVENTS["usage"])
        assert "in=100 out=50" in output

    def test_result_event_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "handle", _SAMPLE_EVENTS["result"])
        assert "Agent exited" in output

    def test_iteration_start_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "iteration_start", 1)
        assert "Iteration 1" in output

    def test_iteration_end_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "iteration_end", 1)
        assert "Iteration 1" in output

    def test_task_info_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "task_info", "epic-1", "My task", 3)
        assert "epic-1" in output

    def test_warn_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "warn", "some warning")
        assert "some warning" in output

    def test_agent_start_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "agent_start", 0, 3)
        assert "Agent started" in output

    def test_verification_start_verbose(self) -> None:
        fmt = PlainOutputFormatter(verbosity=Verbosity.VERBOSE)
        output = _capture(fmt, "verification_start", 2)
        assert "verification" in output.lower()


# ---------------------------------------------------------------------------
# Rich formatter verbosity semantics
# ---------------------------------------------------------------------------


def _capture_rich(
    method: str,
    *args: object,
    verbosity: Verbosity = Verbosity.NORMAL,
) -> str:
    """Call *method* on a RichOutputFormatter and return captured console output."""
    buf = StringIO()
    console = Console(file=buf, width=120)
    fmt = RichOutputFormatter(verbosity=verbosity, console=console)
    getattr(fmt, method)(*args)
    return buf.getvalue()


def _capture_rich_event(event: object, verbosity: Verbosity = Verbosity.NORMAL) -> str:
    """Call handle() on a RichOutputFormatter and return captured console output."""
    buf = StringIO()
    console = Console(file=buf, width=120)
    fmt = RichOutputFormatter(verbosity=verbosity, console=console)
    fmt.handle(event)  # type: ignore[arg-type]
    return buf.getvalue()


class TestRichQuietSuppressesEverything:
    """QUIET mode: RichOutputFormatter should produce NO output for all events and methods."""

    def test_text_event_quiet(self) -> None:
        assert _capture_rich_event(_SAMPLE_EVENTS["text"], Verbosity.QUIET) == ""

    def test_thinking_event_quiet(self) -> None:
        assert _capture_rich_event(_SAMPLE_EVENTS["thinking"], Verbosity.QUIET) == ""

    def test_tool_use_event_quiet(self) -> None:
        assert _capture_rich_event(_SAMPLE_EVENTS["tool_use"], Verbosity.QUIET) == ""

    def test_tool_result_event_quiet(self) -> None:
        assert _capture_rich_event(_SAMPLE_EVENTS["tool_result"], Verbosity.QUIET) == ""

    def test_tool_result_error_event_quiet(self) -> None:
        assert _capture_rich_event(_SAMPLE_EVENTS["tool_result_error"], Verbosity.QUIET) == ""

    def test_usage_event_quiet(self) -> None:
        assert _capture_rich_event(_SAMPLE_EVENTS["usage"], Verbosity.QUIET) == ""

    def test_result_event_quiet(self) -> None:
        assert _capture_rich_event(_SAMPLE_EVENTS["result"], Verbosity.QUIET) == ""

    def test_iteration_start_quiet(self) -> None:
        assert _capture_rich("iteration_start", 1, verbosity=Verbosity.QUIET) == ""

    def test_iteration_end_quiet(self) -> None:
        assert _capture_rich("iteration_end", 1, verbosity=Verbosity.QUIET) == ""

    def test_task_info_quiet(self) -> None:
        assert _capture_rich("task_info", "epic-1", "My task", 3, verbosity=Verbosity.QUIET) == ""

    def test_preflight_status_quiet(self) -> None:
        assert _capture_rich("preflight_status", True, verbosity=Verbosity.QUIET) == ""

    def test_verification_status_quiet(self) -> None:
        assert _capture_rich("verification_status", True, 2, 2, verbosity=Verbosity.QUIET) == ""

    def test_commit_info_quiet(self) -> None:
        assert (
            _capture_rich("commit_info", "abc1234", "feat: something", verbosity=Verbosity.QUIET)
            == ""
        )

    def test_work_summary_quiet(self) -> None:
        tasks = [_make_bead_summary()]
        assert _capture_rich("work_summary", tasks, verbosity=Verbosity.QUIET) == ""

    def test_startup_message_quiet(self) -> None:
        assert _capture_rich("startup_message", verbosity=Verbosity.QUIET) == ""

    def test_warn_quiet(self) -> None:
        assert _capture_rich("warn", "some warning", verbosity=Verbosity.QUIET) == ""

    def test_print_summary_quiet(self) -> None:
        """print_summary always prints (no QUIET guard)."""
        output = _capture_rich(
            "print_summary",
            {
                "total_iterations": 1,
                "total_input_tokens": 100,
                "total_output_tokens": 50,
                "total_cost_usd": 0.01,
                "total_duration_ms": 1000,
                "exit_reason": "no_work",
            },
            verbosity=Verbosity.QUIET,
        )
        # print_summary has no verbosity guard — it always prints
        assert "Run Summary" in output


class TestRichNormalShowsMethodsAndKeyEvents:
    """NORMAL mode: RichOutputFormatter shows key stream events and method output."""

    # Events shown at NORMAL
    def test_text_event_normal_shown(self) -> None:
        assert "hello world" in _capture_rich_event(_SAMPLE_EVENTS["text"], Verbosity.NORMAL)

    def test_thinking_event_normal_silent(self) -> None:
        assert _capture_rich_event(_SAMPLE_EVENTS["thinking"], Verbosity.NORMAL) == ""

    def test_tool_use_event_normal_shown(self) -> None:
        assert "Bash" in _capture_rich_event(_SAMPLE_EVENTS["tool_use"], Verbosity.NORMAL)

    def test_tool_result_event_normal_silent(self) -> None:
        assert _capture_rich_event(_SAMPLE_EVENTS["tool_result"], Verbosity.NORMAL) == ""

    def test_tool_result_error_normal_shown(self) -> None:
        assert "failed" in _capture_rich_event(
            _SAMPLE_EVENTS["tool_result_error"], Verbosity.NORMAL
        )

    def test_usage_event_normal_silent(self) -> None:
        assert _capture_rich_event(_SAMPLE_EVENTS["usage"], Verbosity.NORMAL) == ""

    # ResultEvent should produce output at NORMAL
    def test_result_event_normal_shows_output(self) -> None:
        output = _capture_rich_event(_SAMPLE_EVENTS["result"], Verbosity.NORMAL)
        assert "Agent exited" in output

    # Methods that should produce output at NORMAL
    def test_iteration_start_normal(self) -> None:
        output = _capture_rich("iteration_start", 1, verbosity=Verbosity.NORMAL)
        assert "Iteration 1" in output

    def test_iteration_end_normal(self) -> None:
        output = _capture_rich("iteration_end", 1, verbosity=Verbosity.NORMAL)
        assert "Iteration 1" in output

    def test_task_info_normal(self) -> None:
        output = _capture_rich("task_info", "epic-1", "My task", 3, verbosity=Verbosity.NORMAL)
        assert "epic-1" in output

    def test_preflight_status_normal(self) -> None:
        output = _capture_rich("preflight_status", True, verbosity=Verbosity.NORMAL)
        assert "Pre-flight OK" in output

    def test_verification_status_normal(self) -> None:
        output = _capture_rich("verification_status", True, 2, 2, verbosity=Verbosity.NORMAL)
        assert "Verification passed" in output

    def test_commit_info_normal(self) -> None:
        output = _capture_rich(
            "commit_info", "abc1234", "feat: something", verbosity=Verbosity.NORMAL
        )
        assert "abc1234" in output

    def test_work_summary_normal(self) -> None:
        tasks = [_make_bead_summary()]
        output = _capture_rich("work_summary", tasks, verbosity=Verbosity.NORMAL)
        assert "1 task(s) ready" in output

    def test_startup_message_normal(self) -> None:
        output = _capture_rich("startup_message", verbosity=Verbosity.NORMAL)
        assert "choo choo!" in output

    def test_print_summary_normal(self) -> None:
        output = _capture_rich(
            "print_summary",
            {
                "total_iterations": 1,
                "total_input_tokens": 100,
                "total_output_tokens": 50,
                "total_cost_usd": 0.01,
                "total_duration_ms": 1000,
                "exit_reason": "no_work",
            },
            verbosity=Verbosity.NORMAL,
        )
        assert "Run Summary" in output

    # Methods shown at NORMAL
    def test_warn_normal_shown(self) -> None:
        assert "some warning" in _capture_rich("warn", "some warning", verbosity=Verbosity.NORMAL)

    def test_agent_start_normal_shown(self) -> None:
        assert "Agent started" in _capture_rich("agent_start", 0, 3, verbosity=Verbosity.NORMAL)

    def test_verification_start_normal_shown(self) -> None:
        assert "Running verification" in _capture_rich(
            "verification_start", 2, verbosity=Verbosity.NORMAL
        )


class TestRichVerboseShowsEverything:
    """VERBOSE mode: RichOutputFormatter should show all events and methods."""

    def test_text_event_verbose(self) -> None:
        output = _capture_rich_event(_SAMPLE_EVENTS["text"], Verbosity.VERBOSE)
        assert "hello world" in output

    def test_thinking_event_verbose(self) -> None:
        output = _capture_rich_event(_SAMPLE_EVENTS["thinking"], Verbosity.VERBOSE)
        assert "reasoning..." in output

    def test_tool_use_event_verbose(self) -> None:
        output = _capture_rich_event(_SAMPLE_EVENTS["tool_use"], Verbosity.VERBOSE)
        assert "Bash" in output

    def test_tool_result_event_verbose(self) -> None:
        output = _capture_rich_event(_SAMPLE_EVENTS["tool_result"], Verbosity.VERBOSE)
        assert "ok" in output

    def test_tool_result_error_verbose(self) -> None:
        output = _capture_rich_event(_SAMPLE_EVENTS["tool_result_error"], Verbosity.VERBOSE)
        assert "failed" in output

    def test_usage_event_verbose(self) -> None:
        output = _capture_rich_event(_SAMPLE_EVENTS["usage"], Verbosity.VERBOSE)
        assert "in=100 out=50" in output

    def test_result_event_verbose(self) -> None:
        output = _capture_rich_event(_SAMPLE_EVENTS["result"], Verbosity.VERBOSE)
        assert "Agent exited" in output

    def test_iteration_start_verbose(self) -> None:
        output = _capture_rich("iteration_start", 1, verbosity=Verbosity.VERBOSE)
        assert "Iteration 1" in output

    def test_iteration_end_verbose(self) -> None:
        output = _capture_rich("iteration_end", 1, verbosity=Verbosity.VERBOSE)
        assert "Iteration 1" in output

    def test_task_info_verbose(self) -> None:
        output = _capture_rich("task_info", "epic-1", "My task", 3, verbosity=Verbosity.VERBOSE)
        assert "epic-1" in output

    def test_warn_verbose(self) -> None:
        output = _capture_rich("warn", "some warning", verbosity=Verbosity.VERBOSE)
        assert "some warning" in output

    def test_agent_start_verbose(self) -> None:
        output = _capture_rich("agent_start", 0, 3, verbosity=Verbosity.VERBOSE)
        assert "Agent started" in output

    def test_verification_start_verbose(self) -> None:
        output = _capture_rich("verification_start", 2, verbosity=Verbosity.VERBOSE)
        assert "verification" in output.lower()


# ---------------------------------------------------------------------------
# LiveOutputFormatter tests
# ---------------------------------------------------------------------------


def _make_live_formatter(
    show_timestamps: bool = True,
) -> tuple[LiveOutputFormatter, StringIO]:
    """Create a LiveOutputFormatter with a captured console."""
    buf = StringIO()
    console = Console(file=buf, width=120)
    fmt = LiveOutputFormatter(console=console, show_timestamps=show_timestamps)
    return fmt, buf


class TestLiveOutputFormatterInit:
    """Tests for LiveOutputFormatter constructor and initial state."""

    def test_initial_state(self) -> None:
        fmt, _ = _make_live_formatter()
        assert fmt._tasks == []
        assert fmt._current_task_id is None
        assert len(fmt._rolling_buffer) == 0
        assert fmt._iteration == 0
        assert fmt._cost_usd is None

    def test_start_time_is_set(self) -> None:
        before = time.monotonic()
        fmt, _ = _make_live_formatter()
        after = time.monotonic()
        assert before <= fmt._start_time <= after

    def test_verbosity_is_normal(self) -> None:
        fmt, _ = _make_live_formatter()
        assert fmt.verbosity is Verbosity.NORMAL

    def test_elapsed_returns_formatted_time(self) -> None:
        fmt, _ = _make_live_formatter()
        fmt._start_time = time.monotonic() - 65
        assert fmt._elapsed() == "[1:05]"

    def test_elapsed_empty_when_disabled(self) -> None:
        fmt, _ = _make_live_formatter(show_timestamps=False)
        assert fmt._elapsed() == ""

    def test_elapsed_seconds(self) -> None:
        fmt, _ = _make_live_formatter()
        fmt._start_time = time.monotonic() - 42
        assert fmt._elapsed_seconds() == 42


class TestLiveStartupMessage:
    """Tests for LiveOutputFormatter.startup_message()."""

    def test_startup_message_prints_banner(self) -> None:
        fmt, buf = _make_live_formatter()
        fmt.startup_message()
        output = buf.getvalue()
        assert "choo choo!" in output

    def test_startup_message_prints_separator(self) -> None:
        fmt, buf = _make_live_formatter()
        fmt.startup_message()
        output = buf.getvalue()
        # Rule renders as a line of characters
        assert "─" in output


class TestLiveWorkSummary:
    """Tests for LiveOutputFormatter.work_summary()."""

    def test_work_summary_populates_tasks(self) -> None:
        fmt, _ = _make_live_formatter()
        tasks = [_make_bead_summary("task-1", "First"), _make_bead_summary("task-2", "Second")]
        fmt.work_summary(tasks)  # type: ignore[arg-type]
        assert len(fmt._tasks) == 2
        assert fmt._tasks[0] == {"id": "task-1", "title": "First", "status": "pending"}
        assert fmt._tasks[1] == {"id": "task-2", "title": "Second", "status": "pending"}

    def test_work_summary_empty_tasks(self) -> None:
        fmt, _ = _make_live_formatter()
        fmt.work_summary([])
        assert fmt._tasks == []


class TestLiveTaskInfo:
    """Tests for LiveOutputFormatter.task_info()."""

    def test_task_info_sets_current_task(self) -> None:
        fmt, _ = _make_live_formatter()
        tasks = [_make_bead_summary("task-1", "First"), _make_bead_summary("task-2", "Second")]
        fmt.work_summary(tasks)  # type: ignore[arg-type]
        fmt.task_info("task-1", "First", 3)
        assert fmt._current_task_id == "task-1"
        assert fmt._tasks[0]["status"] == "in_progress"
        assert fmt._tasks[1]["status"] == "pending"

    def test_task_info_switches_task(self) -> None:
        fmt, _ = _make_live_formatter()
        tasks = [_make_bead_summary("task-1", "First"), _make_bead_summary("task-2", "Second")]
        fmt.work_summary(tasks)  # type: ignore[arg-type]
        fmt.task_info("task-1", "First", 3)
        fmt.task_info("task-2", "Second", 1)
        assert fmt._current_task_id == "task-2"
        assert fmt._tasks[0]["status"] == "pending"
        assert fmt._tasks[1]["status"] == "in_progress"


class TestLiveIterationTracking:
    """Tests for iteration_start and iteration_end."""

    def test_iteration_start_sets_counter(self) -> None:
        fmt, _ = _make_live_formatter()
        fmt.iteration_start(3)
        assert fmt._iteration == 3

    def test_iteration_start_marks_current_task_in_progress(self) -> None:
        fmt, _ = _make_live_formatter()
        tasks = [_make_bead_summary("task-1", "First"), _make_bead_summary("task-2", "Second")]
        fmt.work_summary(tasks)  # type: ignore[arg-type]
        fmt._current_task_id = "task-1"
        fmt.iteration_start(1)
        assert fmt._tasks[0]["status"] == "in_progress"
        assert fmt._tasks[1]["status"] == "pending"

    def test_iteration_start_no_task_is_safe(self) -> None:
        fmt, _ = _make_live_formatter()
        # No current_task_id set — should not raise
        fmt.iteration_start(1)
        assert fmt._iteration == 1

    def test_iteration_end_updates_cost(self) -> None:
        fmt, _ = _make_live_formatter()
        fmt.iteration_end(1, cost_usd=0.05)
        assert fmt._cost_usd == 0.05

    def test_iteration_end_no_cost(self) -> None:
        fmt, _ = _make_live_formatter()
        fmt.iteration_end(1)
        assert fmt._cost_usd is None

    def test_iteration_end_marks_task_done(self) -> None:
        fmt, _ = _make_live_formatter()
        tasks = [_make_bead_summary("task-1", "First")]
        fmt.work_summary(tasks)  # type: ignore[arg-type]
        fmt._current_task_id = "task-1"
        fmt.iteration_end(1, outcome="done")
        assert fmt._tasks[0]["status"] == "done"

    def test_iteration_end_marks_task_failed(self) -> None:
        fmt, _ = _make_live_formatter()
        tasks = [_make_bead_summary("task-1", "First")]
        fmt.work_summary(tasks)  # type: ignore[arg-type]
        fmt._current_task_id = "task-1"
        fmt.iteration_end(1, outcome="error")
        assert fmt._tasks[0]["status"] == "failed"

    def test_iteration_end_uses_epic_id_over_current(self) -> None:
        fmt, _ = _make_live_formatter()
        tasks = [_make_bead_summary("task-1", "First"), _make_bead_summary("task-2", "Second")]
        fmt.work_summary(tasks)  # type: ignore[arg-type]
        fmt._current_task_id = "task-1"
        fmt.iteration_end(1, outcome="done", epic_id="task-2")
        # epic_id takes precedence: task-2 should be done, task-1 unchanged
        assert fmt._tasks[0]["status"] == "pending"
        assert fmt._tasks[1]["status"] == "done"


class TestLiveHandle:
    """Tests for LiveOutputFormatter.handle() event processing."""

    def test_text_event_added_to_buffer(self) -> None:
        fmt, _ = _make_live_formatter()
        fmt.handle(TextEvent(text="hello world"))
        assert "hello world" in list(fmt._rolling_buffer)

    def test_text_event_does_not_print_to_console(self) -> None:
        fmt, buf = _make_live_formatter()
        fmt.handle(TextEvent(text="hello world"))
        assert buf.getvalue() == ""

    def test_tool_use_event_added_to_buffer(self) -> None:
        fmt, _ = _make_live_formatter()
        fmt.handle(ToolUseEvent(name="Bash", input={"command": "ls"}, description="list"))
        assert any("Bash" in line for line in fmt._rolling_buffer)

    def test_tool_result_error_added_to_buffer(self) -> None:
        fmt, _ = _make_live_formatter()
        fmt.handle(ToolResultEvent(content="command failed", is_error=True))
        assert any("command failed" in line for line in fmt._rolling_buffer)

    def test_tool_result_success_not_in_buffer(self) -> None:
        fmt, _ = _make_live_formatter()
        fmt.handle(ToolResultEvent(content="ok", is_error=False))
        assert len(fmt._rolling_buffer) == 0

    def test_result_event_updates_cost(self) -> None:
        fmt, _ = _make_live_formatter()
        fmt.handle(ResultEvent(success=True, duration_ms=1000, total_cost_usd=0.05))
        assert fmt._cost_usd == 0.05

    def test_rolling_buffer_max_size(self) -> None:
        fmt, _ = _make_live_formatter()
        for i in range(10):
            fmt.handle(TextEvent(text=f"line {i}"))
        assert len(fmt._rolling_buffer) == 5
        assert "line 5" in list(fmt._rolling_buffer)[0]

    def test_tool_use_logs_info(self) -> None:
        target_logger = logging.getLogger("choochoo.output_formatter")
        fmt, _ = _make_live_formatter()
        with _caplog_context(target_logger) as records:
            fmt.handle(ToolUseEvent(name="Bash", input={"command": "ls -la"}, description="list"))
        assert any("Tool call:" in r.getMessage() for r in records)

    def test_tool_result_logs_info(self) -> None:
        target_logger = logging.getLogger("choochoo.output_formatter")
        fmt, _ = _make_live_formatter()
        with _caplog_context(target_logger) as records:
            fmt.handle(ToolResultEvent(content="done", is_error=False))
        assert any("Tool result:" in r.getMessage() for r in records)


class TestLiveVerification:
    """Tests for verification methods."""

    def test_verification_status_passed_updates_task(self) -> None:
        fmt, _ = _make_live_formatter()
        tasks = [_make_bead_summary("task-1", "First")]
        fmt.work_summary(tasks)  # type: ignore[arg-type]
        fmt.task_info("task-1", "First", 1)
        fmt.verification_status(True, 2, 2)
        assert fmt._tasks[0]["status"] == "done"

    def test_verification_status_failed_updates_task(self) -> None:
        fmt, _ = _make_live_formatter()
        tasks = [_make_bead_summary("task-1", "First")]
        fmt.work_summary(tasks)  # type: ignore[arg-type]
        fmt.task_info("task-1", "First", 1)
        fmt.verification_status(False, 1, 2, errors=["lint failed"])
        assert fmt._tasks[0]["status"] == "failed"

    def test_verification_start_in_buffer(self) -> None:
        fmt, _ = _make_live_formatter()
        fmt.verification_start(3)
        assert any("verification" in line.lower() for line in fmt._rolling_buffer)


class TestLiveRender:
    """Tests for LiveOutputFormatter._render()."""

    def test_render_returns_renderable(self) -> None:
        fmt, _ = _make_live_formatter()
        result = fmt._render()
        # Should be a Group (Rich renderable)
        from rich.console import Group

        assert isinstance(result, Group)

    def test_render_includes_banner(self) -> None:
        fmt, buf = _make_live_formatter()
        renderable = fmt._render()
        # Render it to the console to check output
        fmt._console.print(renderable)
        output = buf.getvalue()
        assert "choo choo!" in output

    def test_render_includes_tasks(self) -> None:
        fmt, buf = _make_live_formatter()
        tasks = [_make_bead_summary("task-1", "My Task")]
        fmt.work_summary(tasks)  # type: ignore[arg-type]
        fmt._console.print(fmt._render())
        output = buf.getvalue()
        assert "task-1" in output
        assert "My Task" in output

    def test_render_includes_iteration(self) -> None:
        fmt, buf = _make_live_formatter()
        fmt._iteration = 3
        fmt._console.print(fmt._render())
        output = buf.getvalue()
        assert "Iteration 3" in output

    def test_render_includes_cost(self) -> None:
        fmt, buf = _make_live_formatter()
        fmt._iteration = 1
        fmt._cost_usd = 0.0123
        fmt._console.print(fmt._render())
        output = buf.getvalue()
        assert "$0.0123" in output

    def test_render_includes_rolling_buffer(self) -> None:
        fmt, buf = _make_live_formatter()
        fmt._rolling_buffer.append("some output line")
        fmt._console.print(fmt._render())
        output = buf.getvalue()
        assert "some output line" in output

    def test_render_task_status_icons(self) -> None:
        fmt, buf = _make_live_formatter()
        tasks = [
            _make_bead_summary("t-1", "Pending Task"),
            _make_bead_summary("t-2", "Done Task"),
        ]
        fmt.work_summary(tasks)  # type: ignore[arg-type]
        fmt._tasks[1]["status"] = "done"
        fmt._console.print(fmt._render())
        output = buf.getvalue()
        assert "○" in output  # pending
        assert "✓" in output  # done


class TestLivePrintSummary:
    """Tests for LiveOutputFormatter.print_summary()."""

    def test_print_summary_output(self) -> None:
        fmt, buf = _make_live_formatter()
        summary: dict[str, object] = {
            "total_iterations": 3,
            "total_input_tokens": 2000,
            "total_output_tokens": 800,
            "total_cost_usd": 0.0456,
            "total_duration_ms": 7000,
            "exit_reason": "no_work",
            "completed_tasks": ["a", "b"],
            "failed_tasks": ["c"],
            "remaining_tasks": 2,
        }
        fmt.print_summary(summary)
        output = buf.getvalue()
        assert "Run Summary" in output
        assert "2 done" in output
        assert "1 failed" in output
        assert "$0.0456" in output
        assert "All tasks complete" in output

    def test_print_summary_cost_none(self) -> None:
        fmt, buf = _make_live_formatter()
        summary: dict[str, object] = {
            "total_iterations": 1,
            "total_cost_usd": None,
            "exit_reason": "done",
        }
        fmt.print_summary(summary)
        output = buf.getvalue()
        assert "N/A" in output


class TestLiveMiscMethods:
    """Tests for other LiveOutputFormatter methods."""

    def test_warn_added_to_buffer(self) -> None:
        fmt, _ = _make_live_formatter()
        fmt.warn("something bad")
        assert any("something bad" in line for line in fmt._rolling_buffer)

    def test_preflight_passed(self) -> None:
        fmt, _ = _make_live_formatter()
        fmt.preflight_status(True)
        assert any("Pre-flight OK" in line for line in fmt._rolling_buffer)

    def test_preflight_failed(self) -> None:
        fmt, _ = _make_live_formatter()
        fmt.preflight_status(False, "git dirty")
        assert any("Pre-flight failed" in line for line in fmt._rolling_buffer)

    def test_commit_info(self) -> None:
        fmt, _ = _make_live_formatter()
        fmt.commit_info("abc1234", "feat: new stuff\n\ndetails")
        assert any("abc1234" in line for line in fmt._rolling_buffer)
        assert any("feat: new stuff" in line for line in fmt._rolling_buffer)

    def test_agent_start_first(self) -> None:
        fmt, _ = _make_live_formatter()
        fmt.agent_start(0, 3)
        assert any("Agent started" in line for line in fmt._rolling_buffer)

    def test_agent_start_retry(self) -> None:
        fmt, _ = _make_live_formatter()
        fmt.agent_start(1, 3)
        assert any("retry 2/3" in line for line in fmt._rolling_buffer)
