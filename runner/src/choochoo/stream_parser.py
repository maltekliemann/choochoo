"""Shared NDJSON stream parser for Choo Choo Ralph runner.

Parses newline-delimited JSON output from agent CLI tools
(e.g. ``claude --output-format stream-json``) and yields typed
:class:`~choochoo.events.Event` objects.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from choochoo.events import (
    Event,
    ResultEvent,
    TextEvent,
    ThinkingEvent,
    ToolResultEvent,
    ToolUseEvent,
    UsageEvent,
)

logger = logging.getLogger(__name__)


async def parse_stream(lines: AsyncIterator[bytes]) -> AsyncIterator[Event]:
    """Parse an NDJSON byte stream into typed events.

    Each line is expected to be a JSON object with a ``type`` field.
    Malformed lines and unknown event types are logged and skipped.

    Args:
        lines: An async iterator of raw bytes (e.g. ``process.stdout``),
            where each item is a single line including its trailing newline.

    Yields:
        :class:`Event` instances parsed from the stream.
    """
    async for raw in lines:
        line = raw.decode("utf-8", errors="replace").strip()
        if not line:
            continue

        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            logger.warning("Skipping malformed JSON line: %s", _truncate(line))
            continue

        if not isinstance(data, dict):
            logger.warning("Skipping non-object JSON line: %s", _truncate(line))
            continue

        msg_type = data.get("type")
        if msg_type is None:
            logger.warning("Skipping JSON line with no type field: %s", _truncate(line))
            continue

        for event in _parse_message(msg_type, data):
            yield event


def _parse_message(msg_type: str, data: dict[str, Any]) -> list[Event]:
    """Dispatch a parsed JSON message to the appropriate event builder."""
    if msg_type == "assistant":
        events = _parse_assistant(data)
        logger.debug("Parsed %s message (%d events)", msg_type, len(events))
        return events
    if msg_type == "user":
        events = _parse_user(data)
        logger.debug("Parsed %s message (%d events)", msg_type, len(events))
        return events
    if msg_type == "result":
        events = _parse_result(data)
        logger.debug("Parsed %s message (%d events)", msg_type, len(events))
        return events

    logger.debug("Skipping unknown message type: %s", msg_type)
    return []


def _parse_assistant(data: dict[str, Any]) -> list[Event]:
    """Parse an assistant message into content events and a usage event."""
    events: list[Event] = []
    message = data.get("message", {})

    # Parse content items
    for item in message.get("content", []):
        item_type = item.get("type")
        if item_type == "text":
            events.append(TextEvent(text=item.get("text", "")))
        elif item_type == "thinking":
            events.append(ThinkingEvent(text=item.get("thinking", "")))
        elif item_type == "tool_use":
            events.append(
                ToolUseEvent(
                    name=item.get("name", ""),
                    input=item.get("input", {}),
                    description=item.get("input", {}).get("description"),
                )
            )
        else:
            logger.debug("Skipping unknown content type: %s", item_type)

    # Parse usage
    usage = message.get("usage")
    if usage:
        events.append(
            UsageEvent(
                input_tokens=usage.get("input_tokens", 0),
                output_tokens=usage.get("output_tokens", 0),
                cache_read_tokens=usage.get("cache_read_input_tokens", 0),
                cache_creation_tokens=usage.get("cache_creation_input_tokens", 0),
            )
        )

    return events


def _parse_user(data: dict[str, Any]) -> list[Event]:
    """Parse a user message for tool result events."""
    events: list[Event] = []
    message = data.get("message", {})

    for item in message.get("content", []):
        if item.get("type") == "tool_result":
            raw_content = item.get("content", "")
            # Claude API may return content as a list of content blocks.
            if isinstance(raw_content, list):
                raw_content = "\n".join(
                    block.get("text", "") for block in raw_content if isinstance(block, dict)
                )
            events.append(
                ToolResultEvent(
                    content=raw_content if isinstance(raw_content, str) else str(raw_content),
                    is_error=item.get("is_error", False),
                )
            )

    return events


def _parse_result(data: dict[str, Any]) -> list[Event]:
    """Parse a result message into a ResultEvent.

    Handles both Claude (``"success": true``) and Cursor
    (``"subtype": "success"``, ``"is_error": false``) result formats.
    """
    # Claude uses "success": bool; Cursor uses "subtype"/"is_error".
    if "success" in data:
        success = bool(data["success"])
    else:
        subtype = data.get("subtype", "")
        is_error = data.get("is_error", True)
        success = subtype == "success" or (not is_error)

    return [
        ResultEvent(
            success=success,
            duration_ms=data.get("duration_ms", 0),
            total_cost_usd=data.get("total_cost_usd"),
        )
    ]


def _truncate(text: str, max_len: int = 100) -> str:
    """Truncate a string for log messages."""
    if len(text) <= max_len:
        return text
    return text[: max_len - 3] + "..."
