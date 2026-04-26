"""Claude / Cursor NDJSON stream parser.

Parses line-by-line NDJSON output from Claude Code and Cursor agent
subprocesses into a unified :data:`Event` stream.

**Claude Code** — four top-level message types (``system``, ``assistant``,
``user``, ``result``).  Tool names are already canonical (``Read``, ``Edit``,
``Bash``, etc.).  Usage on every assistant message.  Content blocks can mix
text and ``tool_use`` in a single message.

**Cursor** — same structure as Claude, plus additional ``tool_call`` and
``tool_result`` top-level message types.  Tool names use Cursor's own
format and are mapped to canonical names:

    ``read`` / ``readToolCall`` → ``Read``
    ``grep`` / ``grepToolCall`` → ``Grep``
    ``strreplace``              → ``Edit``
    ``shell``                   → ``Bash``
    ``list``                    → ``LS``

The parser is shared; Cursor-specific branches are activated by the
*cursor* flag.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from typing import Any

from choochoo.domain.events import (
    Event,
    ResultEvent,
    TextEvent,
    ThinkingEvent,
    ToolResultEvent,
    ToolUseEvent,
    UsageEvent,
)

# -- Cursor tool-name mapping ------------------------------------------------

logger = logging.getLogger(__name__)

_CURSOR_TOOL_MAP: dict[str, str] = {
    "read": "Read",
    "readToolCall": "Read",
    "grep": "Grep",
    "grepToolCall": "Grep",
    "strreplace": "Edit",
    "shell": "Bash",
    "list": "LS",
}


def _map_tool_name(name: str, *, cursor: bool) -> str:
    """Return the canonical tool name.

    For Claude the name is already canonical (returned as-is).
    For Cursor the name is looked up in :data:`_CURSOR_TOOL_MAP`;
    unknown names are returned unchanged.
    """
    if cursor:
        return _CURSOR_TOOL_MAP.get(name, name)
    return name


# -- Content-block helpers ---------------------------------------------------


def _parse_content_blocks(
    blocks: list[dict[str, Any]], *, cursor: bool
) -> Iterator[Event]:
    """Yield events from an array of content blocks.

    A single assistant message may contain a mix of ``text``, ``thinking``,
    and ``tool_use`` blocks.
    """
    for block in blocks:
        block_type = block.get("type", "")
        if block_type == "text":
            text = block.get("text", "")
            if text:
                yield TextEvent(text=text)
        elif block_type == "thinking":
            text = block.get("thinking", "") or block.get("text", "")
            if text:
                yield ThinkingEvent(text=text)
        elif block_type == "tool_use":
            name = _map_tool_name(block.get("name", ""), cursor=cursor)
            raw_input = block.get("input", {})
            yield ToolUseEvent(
                tool_name=name,
                tool_input=(
                    json.dumps(raw_input)
                    if isinstance(raw_input, dict)
                    else str(raw_input)
                ),
            )
        elif block_type == "tool_result":
            content = block.get("content", "")
            is_error = block.get("is_error", False)
            yield ToolResultEvent(
                output=str(content),
                is_error=bool(is_error),
            )


def _parse_usage(usage: dict[str, Any]) -> UsageEvent:
    """Build a :class:`UsageEvent` from a usage dict.

    Handles both Claude (``cache_read_input_tokens``) and common
    (``cache_read_tokens``) key names.
    """
    return UsageEvent(
        input_tokens=int(usage.get("input_tokens", 0)),
        output_tokens=int(usage.get("output_tokens", 0)),
        cache_read_tokens=int(
            usage.get("cache_read_input_tokens", 0) or usage.get("cache_read_tokens", 0)
        ),
        cache_write_tokens=int(
            usage.get("cache_creation_input_tokens", 0)
            or usage.get("cache_write_tokens", 0)
        ),
    )


# -- Top-level message handlers ----------------------------------------------


def _handle_assistant(
    data: dict[str, Any], *, cursor: bool, seen_msg_ids: set[str]
) -> Iterator[Event]:
    """Handle a ``type: assistant`` NDJSON line."""
    message = data.get("message", {})
    content = message.get("content", [])
    yield from _parse_content_blocks(content, cursor=cursor)

    # Claude CLI emits multiple NDJSON lines per API response (one per
    # content block), each carrying the *same* usage object.  Only emit
    # a UsageEvent for the first line we see for a given message id.
    msg_id = message.get("id", "")
    if msg_id and msg_id in seen_msg_ids:
        return
    if msg_id:
        seen_msg_ids.add(msg_id)
    usage = message.get("usage")
    if usage:
        yield _parse_usage(usage)


def _handle_user(data: dict[str, Any], *, cursor: bool) -> Iterator[Event]:
    """Handle a ``type: user`` NDJSON line.

    User messages contain tool results.
    """
    message = data.get("message", {})
    content = message.get("content", [])
    yield from _parse_content_blocks(content, cursor=cursor)


def _handle_result(data: dict[str, Any]) -> Iterator[Event]:
    """Handle a ``type: result`` NDJSON line."""
    duration_ms = data.get("duration_ms", 0)
    cost = data.get("total_cost_usd", 0.0) or data.get("cost_usd", 0.0)
    is_success = data.get("subtype") == "success"
    yield ResultEvent(
        duration_seconds=float(duration_ms) / 1000.0,
        cost_usd=float(cost),
        is_success=is_success,
    )
    # The result line may also carry final usage.
    usage = data.get("usage")
    if usage:
        yield _parse_usage(usage)


def _handle_tool_call(data: dict[str, Any], *, cursor: bool) -> Iterator[Event]:
    """Handle a Cursor-specific ``type: tool_call`` top-level message."""
    name = _map_tool_name(data.get("name", ""), cursor=cursor)
    raw_input = data.get("input", {})
    yield ToolUseEvent(
        tool_name=name,
        tool_input=(
            json.dumps(raw_input) if isinstance(raw_input, dict) else str(raw_input)
        ),
    )


def _handle_tool_result(data: dict[str, Any]) -> Iterator[Event]:
    """Handle a Cursor-specific ``type: tool_result`` top-level message."""
    content = data.get("content", "") or data.get("output", "")
    is_error = data.get("is_error", False)
    yield ToolResultEvent(
        output=str(content),
        is_error=bool(is_error),
    )


# -- Public API --------------------------------------------------------------


def parse_ndjson_line(
    line: str,
    *,
    cursor: bool = False,
    seen_msg_ids: set[str] | None = None,
) -> list[Event]:
    """Parse a single NDJSON line into zero or more :class:`Event` objects.

    Parameters
    ----------
    line:
        A single line of NDJSON text (no trailing newline).
    cursor:
        If ``True``, apply Cursor-specific tool-name mapping and handle
        Cursor-only top-level message types (``tool_call``, ``tool_result``).
    seen_msg_ids:
        Mutable set tracking assistant message IDs already processed.
        Claude CLI emits multiple NDJSON lines per API response (one per
        content block), each carrying the same usage dict.  Passing a
        persistent set across calls deduplicates ``UsageEvent`` emission.

    Returns
    -------
    list[Event]
        Zero or more events extracted from the line.  ``system`` and
        unrecognised message types yield an empty list.
    """
    if not line.strip():
        return []

    try:
        data: dict[str, Any] = json.loads(line)
    except json.JSONDecodeError:
        logger.debug("Ignoring non-JSON line: %s", line[:100])
        return []

    if seen_msg_ids is None:
        seen_msg_ids = set()

    msg_type = data.get("type", "")

    if msg_type == "assistant":
        return list(_handle_assistant(data, cursor=cursor, seen_msg_ids=seen_msg_ids))
    if msg_type == "user":
        return list(_handle_user(data, cursor=cursor))
    if msg_type == "result":
        return list(_handle_result(data))
    # Cursor-specific top-level types
    if msg_type == "tool_call":
        return list(_handle_tool_call(data, cursor=cursor))
    if msg_type == "tool_result":
        return list(_handle_tool_result(data))
    # system, init, etc. — no events
    if msg_type not in ("system", "init", ""):
        logger.debug("Unhandled NDJSON message type: %s", msg_type)
    return []
