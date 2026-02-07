"""Event type dataclasses for Choo Choo Ralph runner."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Event:
    """Base event type for all runner events."""


@dataclass(frozen=True)
class TextEvent(Event):
    """A text output event from the agent."""

    text: str


@dataclass(frozen=True)
class ThinkingEvent(Event):
    """A thinking/reasoning event from the agent."""

    text: str


@dataclass(frozen=True)
class ToolUseEvent(Event):
    """An event indicating the agent is using a tool."""

    name: str
    input: dict[str, Any]
    description: str | None = None


@dataclass(frozen=True)
class ToolResultEvent(Event):
    """The result of a tool invocation."""

    content: str
    is_error: bool


@dataclass(frozen=True)
class UsageEvent(Event):
    """Token usage statistics for an API call."""

    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_creation_tokens: int


@dataclass(frozen=True)
class ResultEvent(Event):
    """Final result of an agent run."""

    success: bool
    duration_ms: int
    total_cost_usd: float | None = None
