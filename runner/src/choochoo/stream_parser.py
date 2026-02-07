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
    if msg_type == "tool_call":
        events = _parse_tool_call(data)
        logger.debug("Parsed %s message (%d events)", msg_type, len(events))
        return events
    if msg_type == "tool_result":
        events = _parse_tool_result_msg(data)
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


def _parse_tool_call(data: dict[str, Any]) -> list[Event]:
    """Parse a top-level ``tool_call`` message into events.

    Cursor emits tool calls as standalone NDJSON messages with
    ``"type": "tool_call"``.  The tool identity and arguments live
    inside a nested ``tool_call`` dict whose single key encodes the
    tool type (e.g. ``readToolCall``, ``grepToolCall``,
    ``shellToolCall``).

    ``subtype`` distinguishes lifecycle stages:

    * ``"started"`` — the tool was invoked → :class:`ToolUseEvent`
    * ``"completed"`` — the tool returned a result → :class:`ToolResultEvent`
    """
    subtype = data.get("subtype", "")
    name, payload = _cursor_tool_identity(data)

    if subtype == "completed":
        return _cursor_tool_result(payload)

    # "started" or anything else → ToolUseEvent
    args = payload.get("args", {}) if isinstance(payload, dict) else {}
    if not isinstance(args, dict):
        args = {}
    inp = _normalize_cursor_args(name, args)
    description = _str_field(args, "description")
    return [ToolUseEvent(name=name, input=inp, description=description)]


def _parse_tool_result_msg(data: dict[str, Any]) -> list[Event]:
    """Parse a top-level ``tool_result`` message into a :class:`ToolResultEvent`.

    Cursor may emit tool results as standalone NDJSON messages with
    ``"type": "tool_result"`` in addition to (or instead of) nesting
    them inside a ``user`` message.
    """
    raw_content = data.get("content") or data.get("output") or data.get("message") or ""
    if isinstance(raw_content, list):
        raw_content = "\n".join(
            block.get("text", "") for block in raw_content if isinstance(block, dict)
        )
    content = raw_content if isinstance(raw_content, str) else str(raw_content)
    is_error = data.get("is_error", False)
    if not content:
        return []
    return [ToolResultEvent(content=content, is_error=bool(is_error))]


# -- Cursor tool_call helpers ------------------------------------------------

# Map the lowercase stem (``readToolCall`` → ``read``) to the
# formatter-friendly display name used by the output formatters.
_CURSOR_TOOL_NAMES: dict[str, str] = {
    "read": "Read",
    "grep": "Grep",
    "glob": "Glob",
    "edit": "Edit",
    "strreplace": "Edit",
    "write": "Write",
    "bash": "Bash",
    "shell": "Bash",
    "list": "LS",
    "ls": "LS",
    "search": "Grep",
    "semanticsearch": "SemanticSearch",
    "task": "Task",
    "webfetch": "WebFetch",
    "websearch": "WebSearch",
    "delete": "Delete",
    "todowrite": "TodoWrite",
    "editnotebook": "EditNotebook",
    "readlints": "ReadLints",
    "switchmode": "SwitchMode",
    "askquestion": "AskQuestion",
    "generateimage": "GenerateImage",
}


def _cursor_tool_identity(data: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Extract the tool name and inner payload from a Cursor ``tool_call``.

    The ``tool_call`` value is a dict with a single key like
    ``readToolCall`` whose value carries ``args`` and (on completion)
    ``result``.

    Returns ``(display_name, inner_payload)``.
    """
    tc = data.get("tool_call")
    if isinstance(tc, dict):
        for key, value in tc.items():
            if isinstance(value, dict):
                stem = _strip_tool_call_suffix(key)
                name = _CURSOR_TOOL_NAMES.get(stem.lower(), stem.capitalize() or "tool")
                return name, value
    # Fallback: try top-level name / tool_name fields.
    name = _str_field(data, "name", "tool_name") or "tool"
    return name, {}


def _strip_tool_call_suffix(key: str) -> str:
    """``readToolCall`` → ``read``, ``grepToolCall`` → ``grep``."""
    for suffix in ("ToolCall", "Toolcall", "toolCall", "toolcall", "_tool_call"):
        if key.endswith(suffix):
            return key[: -len(suffix)]
    return key


def _normalize_cursor_args(name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Normalise Cursor tool args so the output formatter picks up details.

    The formatter inspects well-known keys (``command``, ``file_path``,
    ``pattern``, …) to build a one-line summary.  Cursor uses slightly
    different field names, so we map them here.
    """
    out = dict(args)

    if name in {"Read", "Edit", "Write", "Delete"}:
        path = out.pop("path", None) or out.pop("filePath", None)
        if path and "file_path" not in out:
            out["file_path"] = path

    elif name == "Glob":
        gp = out.pop("globPattern", None) or out.pop("glob_pattern", None)
        if gp and "pattern" not in out:
            out["pattern"] = gp

    elif name == "Bash":
        cmd = out.pop("cmd", None) or out.pop("script", None)
        if cmd and "command" not in out:
            out["command"] = cmd

    elif name == "Task":
        st = out.pop("subagentType", None) or out.pop("subagent_type", None)
        if st:
            out["subagent_type"] = st

    return out


def _cursor_tool_result(payload: dict[str, Any]) -> list[Event]:
    """Build a :class:`ToolResultEvent` from a completed Cursor tool payload."""
    result = payload.get("result", {}) if isinstance(payload, dict) else {}
    if not isinstance(result, dict):
        return []

    error = result.get("error")
    if isinstance(error, dict):
        msg = error.get("errorMessage") or error.get("message") or json.dumps(error, default=str)
        return [ToolResultEvent(content=msg, is_error=True)]

    success = result.get("success")
    if isinstance(success, dict):
        content = success.get("content", "")
        if isinstance(content, str) and content:
            return [ToolResultEvent(content=content, is_error=False)]
        # Non-empty success dict without text content — skip silently.
        return []

    return []


def _str_field(data: dict[str, Any], *keys: str) -> str | None:
    """Return the first non-empty string value for one of *keys*."""
    for key in keys:
        raw = data.get(key)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return None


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
