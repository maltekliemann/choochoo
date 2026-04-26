"""Codex JSONL stream parser with event deduplication.

Parses line-by-line JSONL output from ``codex exec --json`` into the
unified :data:`Event` stream.

**Codex** uses a completely different event schema from Claude/Cursor:
explicit turn/item lifecycle events instead of message content blocks.

Eight item types: ``agent_message``, ``reasoning``, ``command_execution``,
``file_change``, ``mcp_tool_call``, ``web_search``, ``todo_list``, ``error``.

Tool aliasing maps Codex tool names to canonical names::

    ``command_execution`` → ``Bash``
    ``file_edit``         → ``Edit``
    ``file_read``         → ``Read``
    ``file_write``        → ``Write``
    ``read_file``         → ``Read``
    ``write_file``        → ``Write``
    ``glob_search``       → ``Glob``
    ``grep_search``       → ``Grep``
    ``todo_write``        → ``TodoWrite``

Event deduplication: tracks ``seen_tool_use_ids`` across the session.
Prefers emitting on ``item.completed`` (which carries final status,
exit_code, aggregated_output) and skips ``item.started`` for the same ID.

Token field mapping: Codex ``turn.completed`` uses ``cached_input_tokens``
(not ``cache_read_input_tokens``) — mapped to ``cache_read_tokens``.
"""

from __future__ import annotations

import json
import logging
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

# -- Codex tool-name mapping --------------------------------------------------

logger = logging.getLogger(__name__)

_CODEX_TOOL_MAP: dict[str, str] = {
    "bash": "Bash",
    "command_execution": "Bash",
    "file_edit": "Edit",
    "file_read": "Read",
    "file_write": "Write",
    "glob": "Glob",
    "glob_search": "Glob",
    "grep": "Grep",
    "grep_search": "Grep",
    "read": "Read",
    "read_file": "Read",
    "task": "Task",
    "todo_write": "TodoWrite",
    "todowrite": "TodoWrite",
    "write": "Write",
    "write_file": "Write",
}

# -- Event type sets ----------------------------------------------------------

_SUCCESS_TYPES: frozenset[str] = frozenset(
    {"turn.completed", "thread.completed", "session.completed"}
)
_FAILURE_TYPES: frozenset[str] = frozenset(
    {"turn.failed", "thread.failed", "session.failed", "error"}
)
_IGNORED_TYPES: frozenset[str] = frozenset(
    {"thread.started", "turn.started", "session.started"}
)

# Item types that represent tool-like operations (emit ToolUseEvent).
_TOOL_ITEM_TYPES: frozenset[str] = frozenset(
    {"command_execution", "file_change", "mcp_tool_call"}
)


def _map_codex_tool_name(name: str) -> str:
    """Return the canonical tool name for a Codex tool name.

    Unknown names are returned unchanged.
    """
    return _CODEX_TOOL_MAP.get(name.strip().lower(), name)


# -- Usage parsing -----------------------------------------------------------


def _parse_codex_usage(usage: dict[str, Any]) -> UsageEvent | None:
    """Build a :class:`UsageEvent` from a Codex usage dict.

    Codex uses ``cached_input_tokens`` (not ``cache_read_input_tokens``).
    """
    input_tokens = int(usage.get("input_tokens", 0))
    output_tokens = int(usage.get("output_tokens", 0))
    cache_read_tokens = int(
        usage.get("cached_input_tokens", 0)
        or usage.get("cache_read_input_tokens", 0)
        or usage.get("cache_read_tokens", 0)
    )
    cache_write_tokens = int(
        usage.get("cache_creation_input_tokens", 0)
        or usage.get("cache_write_tokens", 0)
    )
    if input_tokens == output_tokens == cache_read_tokens == cache_write_tokens == 0:
        return None
    return UsageEvent(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_write_tokens=cache_write_tokens,
    )


# -- Item handlers -----------------------------------------------------------


def _handle_item_completed(item: dict[str, Any], seen_ids: set[str]) -> list[Event]:
    """Handle an ``item.completed`` event.

    This is the preferred emission point — ``item.completed`` carries
    final status, exit_code, and aggregated_output.
    """
    events: list[Event] = []
    item_id = str(item.get("id", ""))
    item_type = str(item.get("type", ""))

    # Mark this ID as seen (for dedup against item.started).
    if item_id:
        seen_ids.add(item_id)

    if item_type == "agent_message":
        text = str(item.get("text", ""))
        if text:
            events.append(TextEvent(text=text))

    elif item_type == "reasoning":
        text = str(item.get("text", ""))
        if text:
            events.append(ThinkingEvent(text=text))

    elif item_type in _TOOL_ITEM_TYPES:
        events.extend(_extract_tool_events_from_item(item))

    elif item_type == "web_search":
        query = str(item.get("query", "") or item.get("text", ""))
        tool_input = json.dumps({"query": query}) if query else "{}"
        events.append(ToolUseEvent(tool_name="WebSearch", tool_input=tool_input))
        output = str(item.get("output", "") or item.get("aggregated_output", ""))
        if output:
            events.append(ToolResultEvent(output=output, is_error=False))

    elif item_type == "todo_list":
        raw_input = item.get("todos", item.get("text", ""))
        tool_input = (
            json.dumps(raw_input)
            if isinstance(raw_input, (dict, list))
            else str(raw_input)
        )
        events.append(ToolUseEvent(tool_name="TodoWrite", tool_input=tool_input))

    elif item_type == "error":
        message = str(
            item.get("message", "") or item.get("text", "") or item.get("error", "")
        )
        if message:
            events.append(ToolResultEvent(output=message, is_error=True))

    return events


def _handle_item_started(item: dict[str, Any], seen_ids: set[str]) -> list[Event]:
    """Handle an ``item.started`` event.

    Skips emission if the item ID was already seen (i.e., if we already
    emitted from ``item.completed`` for the same ID — though in practice
    ``item.started`` comes first, ``item.completed`` comes second, so
    we still emit from ``item.started`` when the ID hasn't been seen).

    However, per the task spec, we *prefer* ``item.completed``. In a
    real stream, ``item.started`` comes before ``item.completed``, so
    we emit from ``item.started`` only for item types where
    ``item.completed`` won't carry richer data — but we still track the
    ID so if both arrive, we don't double-emit.

    For simplicity: skip ``item.started`` entirely. The ``item.completed``
    event always follows and has richer data (exit_code, aggregated_output).
    """
    item_id = str(item.get("id", ""))
    if item_id:
        seen_ids.add(item_id)
    return []


def _extract_tool_events_from_item(item: dict[str, Any]) -> list[Event]:
    """Extract ToolUseEvent and optional ToolResultEvent from a tool-like item."""
    events: list[Event] = []
    item_type = str(item.get("type", ""))
    raw_name = str(item.get("name", "") or item_type)
    tool_name = _map_codex_tool_name(raw_name)

    # Build tool input.
    raw_args = item.get("arguments", item.get("input", {}))
    if isinstance(raw_args, str):
        raw_args = raw_args.strip()
        if raw_args:
            try:
                parsed = json.loads(raw_args)
                if isinstance(parsed, dict):
                    raw_args = parsed
                else:
                    raw_args = {"value": raw_args}
            except json.JSONDecodeError:
                raw_args = {"value": raw_args}
        else:
            raw_args = {}

    # For command_execution, ensure the "command" field is present.
    if tool_name == "Bash" and isinstance(raw_args, dict):
        if "command" not in raw_args:
            cmd = item.get("command", "")
            if cmd:
                raw_args["command"] = cmd

    tool_input = json.dumps(raw_args) if isinstance(raw_args, dict) else str(raw_args)
    events.append(ToolUseEvent(tool_name=tool_name, tool_input=tool_input))

    # Emit ToolResultEvent for completed items with output.
    output = str(item.get("aggregated_output", "") or item.get("output", ""))
    status = str(item.get("status", ""))
    exit_code = item.get("exit_code")
    is_error = status == "failed" or (isinstance(exit_code, int) and exit_code != 0)
    if output:
        events.append(ToolResultEvent(output=output, is_error=is_error))

    return events


# -- Turn/thread handlers ----------------------------------------------------


def _handle_turn_completed(data: dict[str, Any]) -> list[Event]:
    """Handle ``turn.completed`` — emit UsageEvent + ResultEvent."""
    events: list[Event] = []
    usage = data.get("usage")
    if isinstance(usage, dict):
        usage_event = _parse_codex_usage(usage)
        if usage_event is not None:
            events.append(usage_event)
    events.append(
        ResultEvent(
            duration_seconds=float(data.get("duration_ms", 0)) / 1000.0,
            cost_usd=float(
                data.get("total_cost_usd", 0.0)
                or data.get("cost_usd", 0.0)
                or (
                    usage.get("total_cost_usd", 0.0) if isinstance(usage, dict) else 0.0
                )
            ),
            is_success=True,
        )
    )
    return events


def _handle_failure(data: dict[str, Any]) -> list[Event]:
    """Handle failure events (``turn.failed``, etc.)."""
    events: list[Event] = []
    # Extract error message.
    error = data.get("error", {})
    message = ""
    if isinstance(error, dict):
        message = str(error.get("message", ""))
    elif isinstance(error, str):
        message = error
    if not message:
        message = str(data.get("message", ""))
    if message:
        events.append(ToolResultEvent(output=message, is_error=True))

    events.append(
        ResultEvent(
            duration_seconds=float(data.get("duration_ms", 0)) / 1000.0,
            cost_usd=float(
                data.get("total_cost_usd", 0.0) or data.get("cost_usd", 0.0)
            ),
            is_success=False,
        )
    )
    return events


# -- Public API ---------------------------------------------------------------


class CodexStreamParser:
    """Stateful Codex JSONL stream parser with event deduplication.

    Maintains a ``seen_tool_use_ids`` set across the session to avoid
    emitting duplicate events for the same tool invocation.

    Usage::

        parser = CodexStreamParser()
        for line in ndjson_lines:
            for event in parser.parse_line(line):
                yield event
    """

    def __init__(self) -> None:
        self._seen_ids: set[str] = set()

    @property
    def seen_ids(self) -> set[str]:
        """Return the set of item IDs seen so far (read-only copy)."""
        return set(self._seen_ids)

    def parse_line(self, line: str) -> list[Event]:
        """Parse a single JSONL line into zero or more :class:`Event` objects.

        Parameters
        ----------
        line:
            A single line of JSONL text (no trailing newline).

        Returns
        -------
        list[Event]
            Zero or more events extracted from the line.
        """
        if not line.strip():
            return []

        try:
            data: dict[str, Any] = json.loads(line)
        except json.JSONDecodeError:
            logger.debug("Ignoring non-JSON line: %s", line[:100])
            return []

        if not isinstance(data, dict):
            return []

        return self._dispatch(data)

    def _dispatch(self, data: dict[str, Any]) -> list[Event]:
        """Route a parsed JSON object to the appropriate handler."""
        msg_type = str(data.get("type", ""))

        # Ignored lifecycle events.
        if msg_type in _IGNORED_TYPES:
            return []

        # Success completions.
        if msg_type in _SUCCESS_TYPES:
            return _handle_turn_completed(data)

        # Failure events.
        if msg_type in _FAILURE_TYPES:
            return _handle_failure(data)

        # Item lifecycle events.
        item = data.get("item")
        if not isinstance(item, dict):
            return []

        if msg_type == "item.completed":
            return _handle_item_completed(item, self._seen_ids)

        if msg_type in {"item.started", "item.created"}:
            return _handle_item_started(item, self._seen_ids)

        return []


def parse_codex_line(line: str, *, seen_ids: set[str] | None = None) -> list[Event]:
    """Parse a single Codex JSONL line into zero or more :class:`Event` objects.

    This is a convenience function for one-shot parsing. For session-level
    deduplication, use :class:`CodexStreamParser` instead.

    Parameters
    ----------
    line:
        A single line of JSONL text (no trailing newline).
    seen_ids:
        Optional mutable set of seen item IDs for deduplication.
        If not provided, no deduplication is performed.

    Returns
    -------
    list[Event]
        Zero or more events extracted from the line.
    """
    if not line.strip():
        return []

    try:
        data: dict[str, Any] = json.loads(line)
    except json.JSONDecodeError:
        return []

    if not isinstance(data, dict):
        return []

    msg_type = str(data.get("type", ""))

    if msg_type in _IGNORED_TYPES:
        return []

    if msg_type in _SUCCESS_TYPES:
        return _handle_turn_completed(data)

    if msg_type in _FAILURE_TYPES:
        return _handle_failure(data)

    item = data.get("item")
    if not isinstance(item, dict):
        return []

    ids = seen_ids if seen_ids is not None else set()

    if msg_type == "item.completed":
        return _handle_item_completed(item, ids)

    if msg_type in {"item.started", "item.created"}:
        return _handle_item_started(item, ids)

    return []
