"""Tests for event type dataclasses."""

from __future__ import annotations

import pytest

from choochoo.events import (
    Event,
    ResultEvent,
    TextEvent,
    ThinkingEvent,
    ToolResultEvent,
    ToolUseEvent,
    UsageEvent,
)


class TestTextEvent:
    """Tests for TextEvent construction and properties."""

    def test_construction(self) -> None:
        """TextEvent stores its text field."""
        event = TextEvent(text="hello world")
        assert event.text == "hello world"

    def test_empty_text(self) -> None:
        """TextEvent accepts empty string."""
        event = TextEvent(text="")
        assert event.text == ""

    def test_is_event_subclass(self) -> None:
        """TextEvent is an Event."""
        assert isinstance(TextEvent(text="x"), Event)

    def test_frozen(self) -> None:
        """TextEvent is immutable."""
        event = TextEvent(text="original")
        with pytest.raises(AttributeError):
            event.text = "modified"  # type: ignore[misc]


class TestThinkingEvent:
    """Tests for ThinkingEvent construction and properties."""

    def test_construction(self) -> None:
        """ThinkingEvent stores its text field."""
        event = ThinkingEvent(text="reasoning here")
        assert event.text == "reasoning here"

    def test_is_event_subclass(self) -> None:
        """ThinkingEvent is an Event."""
        assert isinstance(ThinkingEvent(text="x"), Event)

    def test_frozen(self) -> None:
        """ThinkingEvent is immutable."""
        event = ThinkingEvent(text="original")
        with pytest.raises(AttributeError):
            event.text = "modified"  # type: ignore[misc]


class TestToolUseEvent:
    """Tests for ToolUseEvent construction and properties."""

    def test_construction(self) -> None:
        """ToolUseEvent stores name, input, and description."""
        event = ToolUseEvent(name="Read", input={"path": "/foo"}, description="Read a file")
        assert event.name == "Read"
        assert event.input == {"path": "/foo"}
        assert event.description == "Read a file"

    def test_description_defaults_to_none(self) -> None:
        """ToolUseEvent description defaults to None."""
        event = ToolUseEvent(name="Bash", input={"cmd": "ls"})
        assert event.description is None

    def test_empty_input(self) -> None:
        """ToolUseEvent accepts empty dict as input."""
        event = ToolUseEvent(name="tool", input={})
        assert event.input == {}

    def test_is_event_subclass(self) -> None:
        """ToolUseEvent is an Event."""
        assert isinstance(ToolUseEvent(name="x", input={}), Event)

    def test_frozen(self) -> None:
        """ToolUseEvent is immutable."""
        event = ToolUseEvent(name="x", input={})
        with pytest.raises(AttributeError):
            event.name = "y"  # type: ignore[misc]


class TestToolResultEvent:
    """Tests for ToolResultEvent construction and properties."""

    def test_construction_success(self) -> None:
        """ToolResultEvent stores content and is_error."""
        event = ToolResultEvent(content="output", is_error=False)
        assert event.content == "output"
        assert event.is_error is False

    def test_construction_error(self) -> None:
        """ToolResultEvent stores error results."""
        event = ToolResultEvent(content="failed", is_error=True)
        assert event.content == "failed"
        assert event.is_error is True

    def test_is_event_subclass(self) -> None:
        """ToolResultEvent is an Event."""
        assert isinstance(ToolResultEvent(content="x", is_error=False), Event)

    def test_frozen(self) -> None:
        """ToolResultEvent is immutable."""
        event = ToolResultEvent(content="x", is_error=False)
        with pytest.raises(AttributeError):
            event.is_error = True  # type: ignore[misc]


class TestUsageEvent:
    """Tests for UsageEvent construction and properties."""

    def test_construction(self) -> None:
        """UsageEvent stores all token counts."""
        event = UsageEvent(
            input_tokens=100,
            output_tokens=200,
            cache_read_tokens=50,
            cache_creation_tokens=25,
        )
        assert event.input_tokens == 100
        assert event.output_tokens == 200
        assert event.cache_read_tokens == 50
        assert event.cache_creation_tokens == 25

    def test_zero_values(self) -> None:
        """UsageEvent accepts zero token counts."""
        event = UsageEvent(
            input_tokens=0,
            output_tokens=0,
            cache_read_tokens=0,
            cache_creation_tokens=0,
        )
        assert event.input_tokens == 0

    def test_is_event_subclass(self) -> None:
        """UsageEvent is an Event."""
        event = UsageEvent(
            input_tokens=0,
            output_tokens=0,
            cache_read_tokens=0,
            cache_creation_tokens=0,
        )
        assert isinstance(event, Event)

    def test_frozen(self) -> None:
        """UsageEvent is immutable."""
        event = UsageEvent(
            input_tokens=0,
            output_tokens=0,
            cache_read_tokens=0,
            cache_creation_tokens=0,
        )
        with pytest.raises(AttributeError):
            event.input_tokens = 999  # type: ignore[misc]


class TestResultEvent:
    """Tests for ResultEvent construction and properties."""

    def test_construction_success(self) -> None:
        """ResultEvent stores success, duration, and cost."""
        event = ResultEvent(success=True, duration_ms=5000, total_cost_usd=0.12)
        assert event.success is True
        assert event.duration_ms == 5000
        assert event.total_cost_usd == 0.12

    def test_cost_defaults_to_none(self) -> None:
        """ResultEvent total_cost_usd defaults to None."""
        event = ResultEvent(success=False, duration_ms=100)
        assert event.total_cost_usd is None

    def test_is_event_subclass(self) -> None:
        """ResultEvent is an Event."""
        assert isinstance(ResultEvent(success=True, duration_ms=0), Event)

    def test_frozen(self) -> None:
        """ResultEvent is immutable."""
        event = ResultEvent(success=True, duration_ms=0)
        with pytest.raises(AttributeError):
            event.success = False  # type: ignore[misc]


class TestEventEquality:
    """Tests for dataclass equality comparisons."""

    def test_same_values_are_equal(self) -> None:
        """Events with the same fields are equal."""
        a = TextEvent(text="hello")
        b = TextEvent(text="hello")
        assert a == b

    def test_different_values_are_not_equal(self) -> None:
        """Events with different fields are not equal."""
        a = TextEvent(text="hello")
        b = TextEvent(text="world")
        assert a != b

    def test_different_types_are_not_equal(self) -> None:
        """TextEvent and ThinkingEvent with same text are not equal."""
        a = TextEvent(text="hello")
        b = ThinkingEvent(text="hello")
        assert a != b
