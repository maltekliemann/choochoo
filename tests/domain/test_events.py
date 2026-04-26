"""Tests for domain event types."""

from __future__ import annotations

from choochoo.domain.events import (
    Event,
    ResultEvent,
    TextEvent,
    ThinkingEvent,
    ToolResultEvent,
    ToolUseEvent,
    UsageEvent,
)


class TestTextEvent:
    def test_frozen(self) -> None:
        event = TextEvent(text="hello")
        assert event.text == "hello"

    def test_equality(self) -> None:
        assert TextEvent(text="a") == TextEvent(text="a")
        assert TextEvent(text="a") != TextEvent(text="b")


class TestThinkingEvent:
    def test_frozen(self) -> None:
        event = ThinkingEvent(text="reasoning")
        assert event.text == "reasoning"

    def test_equality(self) -> None:
        assert ThinkingEvent(text="a") == ThinkingEvent(text="a")


class TestToolUseEvent:
    def test_fields(self) -> None:
        event = ToolUseEvent(tool_name="Read", tool_input="src/auth.py")
        assert event.tool_name == "Read"
        assert event.tool_input == "src/auth.py"

    def test_equality(self) -> None:
        a = ToolUseEvent(tool_name="Read", tool_input="src/auth.py")
        b = ToolUseEvent(tool_name="Read", tool_input="src/auth.py")
        assert a == b


class TestToolResultEvent:
    def test_fields(self) -> None:
        event = ToolResultEvent(output="contents", is_error=False)
        assert event.output == "contents"
        assert event.is_error is False

    def test_error_event(self) -> None:
        event = ToolResultEvent(output="command failed", is_error=True)
        assert event.is_error is True


class TestUsageEvent:
    def test_fields(self) -> None:
        event = UsageEvent(
            input_tokens=100,
            output_tokens=50,
            cache_read_tokens=80,
            cache_write_tokens=10,
        )
        assert event.input_tokens == 100
        assert event.output_tokens == 50
        assert event.cache_read_tokens == 80
        assert event.cache_write_tokens == 10


class TestResultEvent:
    def test_fields(self) -> None:
        event = ResultEvent(duration_seconds=7.04, cost_usd=0.42, is_success=True)
        assert event.duration_seconds == 7.04
        assert event.cost_usd == 0.42
        assert event.is_success is True

    def test_failure(self) -> None:
        event = ResultEvent(duration_seconds=1.0, cost_usd=0.01, is_success=False)
        assert event.is_success is False


class TestEventUnion:
    def test_text_event_is_event(self) -> None:
        event: Event = TextEvent(text="hello")
        assert isinstance(event, TextEvent)

    def test_thinking_event_is_event(self) -> None:
        event: Event = ThinkingEvent(text="thinking")
        assert isinstance(event, ThinkingEvent)

    def test_tool_use_event_is_event(self) -> None:
        event: Event = ToolUseEvent(tool_name="Bash", tool_input="ls")
        assert isinstance(event, ToolUseEvent)

    def test_tool_result_event_is_event(self) -> None:
        event: Event = ToolResultEvent(output="ok", is_error=False)
        assert isinstance(event, ToolResultEvent)

    def test_usage_event_is_event(self) -> None:
        event: Event = UsageEvent(
            input_tokens=1, output_tokens=2, cache_read_tokens=3, cache_write_tokens=4
        )
        assert isinstance(event, UsageEvent)

    def test_result_event_is_event(self) -> None:
        event: Event = ResultEvent(duration_seconds=1.0, cost_usd=0.1, is_success=True)
        assert isinstance(event, ResultEvent)
