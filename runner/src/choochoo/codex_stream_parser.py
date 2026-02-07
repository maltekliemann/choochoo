"""Parser for Codex CLI JSONL stream output.

Codex's ``exec --json`` output is a JSONL event stream with event types
that differ from Claude/Cursor ``stream-json`` messages. This parser
translates Codex events into the runner's unified ``Event`` dataclasses.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from choochoo.events import Event, ResultEvent, TextEvent, ToolResultEvent, ToolUseEvent, UsageEvent

logger = logging.getLogger(__name__)

_SUCCESS_TYPES = {"turn.completed", "thread.completed", "session.completed", "result"}
_FAILURE_TYPES = {"turn.failed", "thread.failed", "session.failed", "error"}
_TOOL_USE_TYPES = {"tool.started", "tool_use", "tool.call", "tool_call"}
_TOOL_RESULT_TYPES = {"tool.result", "tool.finished", "tool_call_output", "tool_result"}
_ITEM_TOOL_TYPES = {"item.started", "item.created", "item.completed"}
_TOOL_NAME_ALIASES = {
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


async def parse_codex_stream(lines: AsyncIterator[bytes]) -> AsyncIterator[Event]:
    """Parse Codex JSONL byte stream into typed events."""
    seen_tool_use_ids: set[str] = set()
    async for raw in lines:
        line = raw.decode("utf-8", errors="replace").strip()
        if not line:
            continue

        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            logger.warning("Skipping malformed Codex JSON line: %s", _truncate(line))
            continue

        if not isinstance(data, dict):
            logger.warning("Skipping non-object Codex JSON line: %s", _truncate(line))
            continue

        for event in _parse_codex_message(data, seen_tool_use_ids=seen_tool_use_ids):
            yield event


def _parse_codex_message(data: dict[str, Any], *, seen_tool_use_ids: set[str]) -> list[Event]:
    """Translate one Codex event object into 0..N runner events."""
    events: list[Event] = []
    msg_type = str(data.get("type", ""))

    if usage_event := _extract_usage_event(data):
        events.append(usage_event)

    if result_event := _extract_result_event(msg_type, data):
        events.append(result_event)

    if tool_use_event := _extract_tool_use_event(msg_type, data):
        tool_use_id = _extract_tool_use_id(msg_type, data)
        if tool_use_id is None or tool_use_id not in seen_tool_use_ids:
            events.append(tool_use_event)
            if tool_use_id is not None:
                seen_tool_use_ids.add(tool_use_id)

    if tool_result_event := _extract_tool_result_event(msg_type, data):
        events.append(tool_result_event)

    if text_event := _extract_text_event(msg_type, data):
        events.append(text_event)

    return events


def _extract_result_event(msg_type: str, data: dict[str, Any]) -> ResultEvent | None:
    """Build a ResultEvent for completion/failure events."""
    success: bool | None = None
    if msg_type in _SUCCESS_TYPES:
        success = True
    elif msg_type in _FAILURE_TYPES:
        success = False
    elif msg_type == "result":
        success_raw = data.get("success")
        if isinstance(success_raw, bool):
            success = success_raw

    if success is None:
        return None

    return ResultEvent(
        success=success,
        duration_ms=_extract_int(data, "duration_ms", default=0),
        total_cost_usd=_extract_cost_usd(data),
    )


def _extract_usage_event(data: dict[str, Any]) -> UsageEvent | None:
    """Build a UsageEvent when token metrics are present."""
    usage_dict = _find_usage_dict(data)
    if usage_dict is None:
        return None

    input_tokens = _extract_int(usage_dict, "input_tokens", "prompt_tokens", default=0)
    output_tokens = _extract_int(usage_dict, "output_tokens", "completion_tokens", default=0)
    cache_read_tokens = _extract_int(
        usage_dict,
        "cache_read_input_tokens",
        "cached_input_tokens",
        "input_cached_tokens",
        default=0,
    )
    cache_creation_tokens = _extract_int(
        usage_dict, "cache_creation_input_tokens", "cache_write_input_tokens", default=0
    )

    if input_tokens == output_tokens == cache_read_tokens == cache_creation_tokens == 0:
        return None

    return UsageEvent(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_creation_tokens=cache_creation_tokens,
    )


def _extract_tool_use_event(msg_type: str, data: dict[str, Any]) -> ToolUseEvent | None:
    """Build ToolUseEvent for codex tool invocation events."""
    item = _extract_item_dict(data)
    item_type = str(item.get("type", "")) if item is not None else ""
    is_tool_like_item = bool(item_type) and ("tool" in item_type or "command" in item_type)
    is_explicit_tool_use = msg_type in _TOOL_USE_TYPES
    is_item_tool_lifecycle = msg_type in _ITEM_TOOL_TYPES and is_tool_like_item
    if not is_explicit_tool_use and not is_item_tool_lifecycle:
        return None

    source: dict[str, Any] = item if (is_item_tool_lifecycle and item is not None) else data
    raw_name = _extract_str(source, "tool_name", "name", "type", default="tool") or "tool"
    name = _normalize_tool_name(raw_name)
    inp = _normalize_tool_input(name, _extract_tool_input(data, source))
    description = _extract_str(source, "description", default=None)
    if description is None and source is not data:
        description = _extract_str(data, "description", default=None)
    return ToolUseEvent(name=name, input=inp, description=description)


def _extract_tool_use_id(msg_type: str, data: dict[str, Any]) -> str | None:
    """Extract a stable tool-call identifier for de-duplicating tool use events."""
    item = _extract_item_dict(data)

    if msg_type in _ITEM_TOOL_TYPES and item is not None:
        item_id = item.get("id")
        if isinstance(item_id, str) and item_id.strip():
            return item_id.strip()

    for container in (data, item):
        if not isinstance(container, dict):
            continue
        for key in ("tool_call_id", "call_id", "id"):
            raw = container.get(key)
            if isinstance(raw, str) and raw.strip():
                return raw.strip()

    return None


def _extract_tool_input(data: dict[str, Any], source: dict[str, Any]) -> dict[str, Any]:
    """Extract tool input payload from common codex fields."""
    for container in (data, source):
        for key in ("input", "arguments", "args", "parameters"):
            parsed = _coerce_input_dict(container.get(key))
            if parsed is not None:
                return parsed

    fallback: dict[str, Any] = {}
    for key in ("command", "cmd", "path", "file_path", "pattern", "query", "description", "todos"):
        if key in source:
            fallback[key] = source[key]
    return fallback


def _coerce_input_dict(raw: Any) -> dict[str, Any] | None:
    """Coerce raw tool args into a dict (including JSON-encoded strings)."""
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        return None

    stripped = raw.strip()
    if not stripped:
        return {}

    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        return {"value": stripped}

    if isinstance(parsed, dict):
        return parsed
    return {"value": parsed}


def _normalize_tool_name(name: str) -> str:
    """Map codex-specific tool names to formatter-friendly names."""
    return _TOOL_NAME_ALIASES.get(name.strip().lower(), name)


def _normalize_tool_input(name: str, inp: dict[str, Any]) -> dict[str, Any]:
    """Normalize tool args so output formatting matches Claude-style events."""
    normalized = dict(inp)

    if name == "Bash":
        command = _first_present(
            normalized,
            ("command", "cmd", "script", "command_line", "value"),
        )
        if isinstance(command, list):
            command = " ".join(str(part) for part in command)
        if command is not None:
            normalized["command"] = str(command)
    elif name in {"Read", "Edit", "Write"}:
        path = _first_present(normalized, ("file_path", "path", "filepath", "file"))
        if path is not None:
            normalized["file_path"] = str(path)
    elif name == "Grep":
        pattern = _first_present(normalized, ("pattern", "query", "regex", "search"))
        if pattern is not None:
            normalized["pattern"] = str(pattern)
    elif name == "Glob":
        pattern = _first_present(normalized, ("pattern", "glob", "path", "query"))
        if pattern is not None:
            normalized["pattern"] = str(pattern)
    elif name == "Task":
        subagent = _first_present(normalized, ("subagent_type", "agent", "subagent"))
        if subagent is not None:
            normalized["subagent_type"] = str(subagent)
        description = _first_present(
            normalized,
            ("description", "task", "instruction", "instructions", "prompt"),
        )
        if description is not None:
            normalized["description"] = str(description)

    return normalized


def _first_present(source: dict[str, Any], keys: tuple[str, ...]) -> Any | None:
    """Return the first present, non-empty value among *keys*."""
    for key in keys:
        if key not in source:
            continue
        value = source[key]
        if value in ("", None):
            continue
        return value
    return None


def _extract_tool_result_event(msg_type: str, data: dict[str, Any]) -> ToolResultEvent | None:
    """Build ToolResultEvent for codex tool result/failure events."""
    item = _extract_item_dict(data)
    item_type = str(item.get("type", "")) if item is not None else ""
    is_tool_like_item = bool(item_type) and ("tool" in item_type or "command" in item_type)

    is_error = msg_type in _FAILURE_TYPES
    is_explicit_tool_result = msg_type in _TOOL_RESULT_TYPES
    is_item_tool_completion = msg_type == "item.completed" and is_tool_like_item
    if not is_explicit_tool_result and not is_error and not is_item_tool_completion:
        return None

    source: dict[str, Any] = item if (is_item_tool_completion and item is not None) else data
    content = _extract_str(
        source,
        "content",
        "output",
        "message",
        "error",
        default="",
    )
    if not content:
        return None
    return ToolResultEvent(content=content, is_error=is_error)


def _extract_text_event(msg_type: str, data: dict[str, Any]) -> TextEvent | None:
    """Build TextEvent for agent message/output events."""
    if msg_type in _FAILURE_TYPES:
        # Failures are already represented via ResultEvent/ToolResultEvent.
        return None

    if msg_type in {"thread.started", "turn.started", "session.started"}:
        return None

    text = _extract_str(
        data,
        "text",
        "delta",
        "message",
        default="",
    )
    if not text:
        # Codex often emits user-visible text as nested `item.text`
        # inside `item.completed` and related item events.
        item = _extract_item_dict(data)
        if item is not None:
            text = _extract_str(
                item,
                "text",
                "delta",
                "message",
                default="",
            )
    if not text:
        return None
    return TextEvent(text=text)


def _extract_cost_usd(data: dict[str, Any]) -> float | None:
    """Extract cost from common top-level and usage keys."""
    for key in ("total_cost_usd", "cost_usd", "cost"):
        raw = data.get(key)
        if isinstance(raw, (int, float)):
            return float(raw)

    usage_dict = _find_usage_dict(data)
    if usage_dict is None:
        return None
    for key in ("total_cost_usd", "cost_usd", "cost"):
        raw = usage_dict.get(key)
        if isinstance(raw, (int, float)):
            return float(raw)
    return None


def _find_usage_dict(data: dict[str, Any]) -> dict[str, Any] | None:
    """Find the most likely usage dict in the event payload."""
    usage = data.get("usage")
    if isinstance(usage, dict):
        return usage
    if isinstance(data.get("result"), dict) and isinstance(data["result"].get("usage"), dict):
        result_usage = data["result"]["usage"]
        if isinstance(result_usage, dict):
            return result_usage
    item = _extract_item_dict(data)
    if item is not None and isinstance(item.get("usage"), dict):
        item_usage = item["usage"]
        if isinstance(item_usage, dict):
            return item_usage
    return None


def _extract_item_dict(data: dict[str, Any]) -> dict[str, Any] | None:
    """Return the nested `item` payload when present."""
    item = data.get("item")
    if isinstance(item, dict):
        return item
    return None


def _extract_int(source: dict[str, Any], *keys: str, default: int) -> int:
    """Extract first int-like value for one of *keys* from *source*."""
    for key in keys:
        raw = source.get(key)
        if isinstance(raw, bool):
            continue
        if isinstance(raw, (int, float)):
            return int(raw)
    return default


def _extract_str(source: dict[str, Any], *keys: str, default: str | None = "") -> str | None:
    """Extract first non-empty string value for one of *keys*."""
    for key in keys:
        raw = source.get(key)
        if isinstance(raw, str) and raw.strip():
            return raw
        if isinstance(raw, dict):
            nested = raw.get("message")
            if isinstance(nested, str) and nested.strip():
                return nested
    return default


def _truncate(text: str, max_len: int = 100) -> str:
    """Truncate text for logging."""
    if len(text) <= max_len:
        return text
    return text[: max_len - 3] + "..."
