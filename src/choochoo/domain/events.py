"""Domain event types — unified events from agent backend streams.

Each backend parses its raw output (NDJSON, JSONL) into these typed
events, which are yielded to the runner via an async iterator.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Union


@dataclass(frozen=True)
class TextEvent:
    """Agent's conversational output."""

    text: str


@dataclass(frozen=True)
class ThinkingEvent:
    """Agent's reasoning (extended thinking)."""

    text: str


@dataclass(frozen=True)
class ToolUseEvent:
    """Tool invocation by the agent."""

    tool_name: str
    tool_input: str


@dataclass(frozen=True)
class ToolResultEvent:
    """Tool output, including errors."""

    output: str
    is_error: bool


@dataclass(frozen=True)
class UsageEvent:
    """Token usage counters for a message or turn."""

    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int


@dataclass(frozen=True)
class ResultEvent:
    """Final result of an agent session."""

    duration_seconds: float
    cost_usd: float
    is_success: bool


Event = Union[
    TextEvent,
    ThinkingEvent,
    ToolUseEvent,
    ToolResultEvent,
    UsageEvent,
    ResultEvent,
]
