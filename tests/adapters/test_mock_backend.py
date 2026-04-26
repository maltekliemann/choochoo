"""Tests for MockBackend — scenario sequencing, config API, step scripting."""

from __future__ import annotations

import asyncio
import json
import signal
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from choochoo.adapters.mock_backend import (
    MockBackend,
    MockConfig,
    MockScenario,
    _build_event,
    _parse_scenario,
    load_mock_config,
)
from choochoo.application.contracts.backend import BackendProtocol
from choochoo.domain.events import (
    Event,
    ResultEvent,
    TextEvent,
    ThinkingEvent,
    ToolResultEvent,
    ToolUseEvent,
    UsageEvent,
)

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


async def _collect_events(
    backend: MockBackend,
    prompt: str = json.dumps({"mol_id": "do-task", "instruction": "do task"}),
    worktree_path: Path | None = None,
) -> list[Event]:
    """Collect all events from a single launch() invocation."""
    wp = worktree_path or Path("/tmp/mock")
    events: list[Event] = []
    async for event in backend.launch(prompt=prompt, worktree_path=wp):
        events.append(event)
    return events


# ------------------------------------------------------------------
# Protocol conformance
# ------------------------------------------------------------------


class TestProtocolConformance:
    def test_satisfies_backend_protocol(self) -> None:
        backend = MockBackend()
        assert isinstance(backend, BackendProtocol)


# ------------------------------------------------------------------
# MockScenario defaults
# ------------------------------------------------------------------


class TestMockScenarioDefaults:
    def test_default_auto_close_steps(self) -> None:
        s = MockScenario()
        assert s.auto_close_steps is False

    def test_default_steps_to_close(self) -> None:
        s = MockScenario()
        assert s.steps_to_close == []

    def test_default_steps_to_leave_open(self) -> None:
        s = MockScenario()
        assert s.steps_to_leave_open == []

    def test_default_steps_to_block(self) -> None:
        s = MockScenario()
        assert s.steps_to_block == []

    def test_default_steps_to_defer(self) -> None:
        s = MockScenario()
        assert s.steps_to_defer == []

    def test_default_close_reasons(self) -> None:
        s = MockScenario()
        assert s.close_reasons == {}

    def test_default_exit_code(self) -> None:
        s = MockScenario()
        assert s.exit_code == 0

    def test_default_handoff_after_step(self) -> None:
        s = MockScenario()
        assert s.handoff_after_step is None

    def test_default_timeout_behavior(self) -> None:
        s = MockScenario()
        assert s.timeout_behavior is False

    def test_default_emit_events(self) -> None:
        s = MockScenario()
        assert s.emit_events == []

    def test_default_post_complete_script(self) -> None:
        s = MockScenario()
        assert s.post_complete_script is None

    def test_frozen(self) -> None:
        s = MockScenario()
        with pytest.raises(AttributeError):
            s.exit_code = 1  # type: ignore[misc]


# ------------------------------------------------------------------
# _parse_scenario
# ------------------------------------------------------------------


class TestParseScenario:
    def test_empty_dict_gives_defaults(self) -> None:
        s = _parse_scenario({})
        assert s == MockScenario()

    def test_all_fields_parsed(self) -> None:
        raw: dict[str, Any] = {
            "auto_close_steps": True,
            "steps_to_close": ["step-1"],
            "steps_to_leave_open": ["step-2"],
            "steps_to_block": ["step-3"],
            "steps_to_defer": ["step-4"],
            "close_reasons": {"step-1": "completed successfully"},
            "exit_code": 1,
            "handoff_after_step": "step-1",
            "timeout_behavior": True,
            "emit_events": [{"type": "text", "text": "hi"}],
            "post_complete_script": "echo done",
        }
        s = _parse_scenario(raw)
        assert s.auto_close_steps is True
        assert s.steps_to_close == ["step-1"]
        assert s.steps_to_leave_open == ["step-2"]
        assert s.steps_to_block == ["step-3"]
        assert s.steps_to_defer == ["step-4"]
        assert s.close_reasons == {"step-1": "completed successfully"}
        assert s.exit_code == 1
        assert s.handoff_after_step == "step-1"
        assert s.timeout_behavior is True
        assert s.emit_events == [{"type": "text", "text": "hi"}]
        assert s.post_complete_script == "echo done"

    def test_unknown_fields_ignored(self) -> None:
        raw: dict[str, Any] = {"unknown_field": "value", "exit_code": 42}
        s = _parse_scenario(raw)
        assert s.exit_code == 42


# ------------------------------------------------------------------
# MockConfig.next_scenario
# ------------------------------------------------------------------


class TestMockConfigNextScenario:
    def test_empty_config_returns_default_scenario(self) -> None:
        config = MockConfig(scenarios=[])
        s = config.next_scenario()
        assert s == MockScenario()

    def test_single_scenario_reused(self) -> None:
        scenario = MockScenario(exit_code=42)
        config = MockConfig(scenarios=[scenario])
        # Call multiple times
        s1 = config.next_scenario()
        s2 = config.next_scenario()
        s3 = config.next_scenario()
        assert s1.exit_code == 42
        assert s2.exit_code == 42
        assert s3.exit_code == 42
        # Original list should still have one entry
        assert len(config.scenarios) == 1

    def test_multiple_scenarios_consumed_in_order(self) -> None:
        s1 = MockScenario(exit_code=1)
        s2 = MockScenario(exit_code=2)
        s3 = MockScenario(exit_code=3)
        config = MockConfig(scenarios=[s1, s2, s3])

        assert config.next_scenario().exit_code == 1
        assert config.next_scenario().exit_code == 2
        # Last one sticks
        assert config.next_scenario().exit_code == 3
        assert config.next_scenario().exit_code == 3
        assert len(config.scenarios) == 1

    def test_two_scenarios_first_consumed(self) -> None:
        s1 = MockScenario(exit_code=10)
        s2 = MockScenario(exit_code=20)
        config = MockConfig(scenarios=[s1, s2])

        assert config.next_scenario().exit_code == 10
        # Now only one remains — it sticks
        assert config.next_scenario().exit_code == 20
        assert config.next_scenario().exit_code == 20


# ------------------------------------------------------------------
# load_mock_config
# ------------------------------------------------------------------


class TestLoadMockConfig:
    def test_load_scenarios_from_file(self, tmp_path: Path) -> None:
        config_data = {
            "scenarios": [
                {"exit_code": 0, "steps_to_close": ["s1"]},
                {"exit_code": 1, "steps_to_block": ["s2"]},
            ]
        }
        config_file = tmp_path / "mock.json"
        config_file.write_text(json.dumps(config_data))

        config = load_mock_config(config_file)
        assert len(config.scenarios) == 2
        assert config.scenarios[0].steps_to_close == ["s1"]
        assert config.scenarios[1].steps_to_block == ["s2"]

    def test_load_single_scenario_as_root(self, tmp_path: Path) -> None:
        """When no 'scenarios' key, the whole file is treated as one scenario."""
        config_data = {"exit_code": 42, "steps_to_close": ["step-a"]}
        config_file = tmp_path / "mock.json"
        config_file.write_text(json.dumps(config_data))

        config = load_mock_config(config_file)
        assert len(config.scenarios) == 1
        assert config.scenarios[0].exit_code == 42
        assert config.scenarios[0].steps_to_close == ["step-a"]

    def test_load_empty_object(self, tmp_path: Path) -> None:
        """An empty JSON object produces an empty scenario list."""
        config_file = tmp_path / "mock.json"
        config_file.write_text("{}")

        config = load_mock_config(config_file)
        assert len(config.scenarios) == 0

    def test_load_empty_scenarios_list(self, tmp_path: Path) -> None:
        config_file = tmp_path / "mock.json"
        config_file.write_text(json.dumps({"scenarios": []}))

        config = load_mock_config(config_file)
        assert len(config.scenarios) == 0

    def test_load_with_path_object(self, tmp_path: Path) -> None:
        config_file = tmp_path / "mock.json"
        config_file.write_text(json.dumps({"scenarios": [{"exit_code": 7}]}))

        config = load_mock_config(config_file)
        assert config.scenarios[0].exit_code == 7

    def test_load_with_string_path(self, tmp_path: Path) -> None:
        config_file = tmp_path / "mock.json"
        config_file.write_text(json.dumps({"scenarios": [{"exit_code": 8}]}))

        config = load_mock_config(str(config_file))
        assert config.scenarios[0].exit_code == 8


# ------------------------------------------------------------------
# _build_event
# ------------------------------------------------------------------


class TestBuildEvent:
    def test_text_event(self) -> None:
        e = _build_event({"type": "text", "text": "hello"})
        assert e == TextEvent(text="hello")

    def test_thinking_event(self) -> None:
        e = _build_event({"type": "thinking", "text": "reasoning"})
        assert e == ThinkingEvent(text="reasoning")

    def test_tool_use_event(self) -> None:
        e = _build_event({"type": "tool_use", "tool_name": "Read", "tool_input": "{}"})
        assert e == ToolUseEvent(tool_name="Read", tool_input="{}")

    def test_tool_result_event(self) -> None:
        e = _build_event({"type": "tool_result", "output": "data", "is_error": True})
        assert e == ToolResultEvent(output="data", is_error=True)

    def test_usage_event(self) -> None:
        e = _build_event(
            {
                "type": "usage",
                "input_tokens": 100,
                "output_tokens": 50,
                "cache_read_tokens": 10,
                "cache_write_tokens": 5,
            }
        )
        assert e == UsageEvent(
            input_tokens=100,
            output_tokens=50,
            cache_read_tokens=10,
            cache_write_tokens=5,
        )

    def test_result_event(self) -> None:
        e = _build_event(
            {
                "type": "result",
                "duration_seconds": 5.0,
                "cost_usd": 0.1,
                "is_success": False,
            }
        )
        assert e == ResultEvent(duration_seconds=5.0, cost_usd=0.1, is_success=False)

    def test_unknown_type_returns_none(self) -> None:
        e = _build_event({"type": "unknown"})
        assert e is None

    def test_missing_type_returns_none(self) -> None:
        e = _build_event({})
        assert e is None

    def test_text_event_defaults(self) -> None:
        e = _build_event({"type": "text"})
        assert e == TextEvent(text="")

    def test_tool_result_defaults(self) -> None:
        e = _build_event({"type": "tool_result"})
        assert e == ToolResultEvent(output="", is_error=False)

    def test_usage_event_defaults(self) -> None:
        e = _build_event({"type": "usage"})
        assert e == UsageEvent(
            input_tokens=0,
            output_tokens=0,
            cache_read_tokens=0,
            cache_write_tokens=0,
        )

    def test_result_event_defaults(self) -> None:
        e = _build_event({"type": "result"})
        assert e == ResultEvent(duration_seconds=0.0, cost_usd=0.0, is_success=True)


# ------------------------------------------------------------------
# MockBackend constructor
# ------------------------------------------------------------------


class TestMockBackendConstructor:
    def test_default_config_none(self) -> None:
        backend = MockBackend()
        assert backend.config is None

    def test_custom_config(self) -> None:
        config = MockConfig(scenarios=[MockScenario(exit_code=5)])
        backend = MockBackend(config=config)
        assert backend.config is config

    def test_initial_invocation_count(self) -> None:
        backend = MockBackend()
        assert backend.invocation_count == 0


# ------------------------------------------------------------------
# Config loading from env var
# ------------------------------------------------------------------


class TestConfigFromEnvVar:
    @pytest.mark.asyncio
    async def test_loads_config_from_env_var(self, tmp_path: Path) -> None:
        config_file = tmp_path / "mock.json"
        config_file.write_text(json.dumps({"scenarios": [{"exit_code": 99}]}))

        backend = MockBackend()
        with patch.dict("os.environ", {"CHOOCHOO_MOCK_CONFIG": str(config_file)}):
            events = await _collect_events(backend, worktree_path=tmp_path)

        assert backend.config is not None
        result_events = [e for e in events if isinstance(e, ResultEvent)]
        assert len(result_events) == 1
        # exit_code 99 → is_success=False
        assert result_events[0].is_success is False

    @pytest.mark.asyncio
    async def test_no_env_var_uses_empty_config(self, tmp_path: Path) -> None:
        backend = MockBackend()
        with patch.dict("os.environ", {}, clear=False):
            # Remove CHOOCHOO_MOCK_CONFIG if it exists
            import os

            os.environ.pop("CHOOCHOO_MOCK_CONFIG", None)
            events = await _collect_events(backend, worktree_path=tmp_path)

        # Default scenario: exit_code=0, is_success=True
        result_events = [e for e in events if isinstance(e, ResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].is_success is True


# ------------------------------------------------------------------
# Scenario sequencing via launch()
# ------------------------------------------------------------------


class TestScenarioSequencing:
    @pytest.mark.asyncio
    async def test_scenarios_consumed_in_order(self, tmp_path: Path) -> None:
        config = MockConfig(
            scenarios=[
                MockScenario(exit_code=1),
                MockScenario(exit_code=2),
                MockScenario(exit_code=0),
            ]
        )
        backend = MockBackend(config=config)

        events1 = await _collect_events(backend, worktree_path=tmp_path)
        events2 = await _collect_events(backend, worktree_path=tmp_path)
        events3 = await _collect_events(backend, worktree_path=tmp_path)

        result1 = [e for e in events1 if isinstance(e, ResultEvent)][0]
        result2 = [e for e in events2 if isinstance(e, ResultEvent)][0]
        result3 = [e for e in events3 if isinstance(e, ResultEvent)][0]

        assert result1.is_success is False  # exit_code=1
        assert result2.is_success is False  # exit_code=2
        assert result3.is_success is True  # exit_code=0

    @pytest.mark.asyncio
    async def test_last_scenario_reused(self, tmp_path: Path) -> None:
        config = MockConfig(
            scenarios=[
                MockScenario(exit_code=1),
                MockScenario(exit_code=0),
            ]
        )
        backend = MockBackend(config=config)

        await _collect_events(backend, worktree_path=tmp_path)  # consumes first
        events2 = await _collect_events(backend, worktree_path=tmp_path)  # uses second
        events3 = await _collect_events(
            backend, worktree_path=tmp_path
        )  # reuses second

        result2 = [e for e in events2 if isinstance(e, ResultEvent)][0]
        result3 = [e for e in events3 if isinstance(e, ResultEvent)][0]

        assert result2.is_success is True
        assert result3.is_success is True

    @pytest.mark.asyncio
    async def test_invocation_count_increments(self, tmp_path: Path) -> None:
        config = MockConfig(scenarios=[MockScenario()])
        backend = MockBackend(config=config)

        assert backend.invocation_count == 0
        await _collect_events(backend, worktree_path=tmp_path)
        assert backend.invocation_count == 1
        await _collect_events(backend, worktree_path=tmp_path)
        assert backend.invocation_count == 2


# ------------------------------------------------------------------
# emit_events
# ------------------------------------------------------------------


class TestEmitEvents:
    @pytest.mark.asyncio
    async def test_emits_scripted_text_events(self, tmp_path: Path) -> None:
        config = MockConfig(
            scenarios=[
                MockScenario(
                    emit_events=[
                        {"type": "text", "text": "hello"},
                        {"type": "text", "text": "world"},
                    ]
                )
            ]
        )
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 2
        assert text_events[0].text == "hello"
        assert text_events[1].text == "world"

    @pytest.mark.asyncio
    async def test_emits_mixed_event_types(self, tmp_path: Path) -> None:
        config = MockConfig(
            scenarios=[
                MockScenario(
                    emit_events=[
                        {"type": "text", "text": "hi"},
                        {"type": "thinking", "text": "reasoning"},
                        {
                            "type": "tool_use",
                            "tool_name": "Read",
                            "tool_input": "/file",
                        },
                        {
                            "type": "tool_result",
                            "output": "contents",
                            "is_error": False,
                        },
                    ]
                )
            ]
        )
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        # 4 scripted + 1 final ResultEvent
        assert len(events) == 5
        assert isinstance(events[0], TextEvent)
        assert isinstance(events[1], ThinkingEvent)
        assert isinstance(events[2], ToolUseEvent)
        assert isinstance(events[3], ToolResultEvent)
        assert isinstance(events[4], ResultEvent)

    @pytest.mark.asyncio
    async def test_invalid_events_skipped(self, tmp_path: Path) -> None:
        config = MockConfig(
            scenarios=[
                MockScenario(
                    emit_events=[
                        {"type": "unknown"},
                        {"type": "text", "text": "valid"},
                    ]
                )
            ]
        )
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 1
        assert text_events[0].text == "valid"


# ------------------------------------------------------------------
# steps_to_close
# ------------------------------------------------------------------


class TestStepsToClose:
    @pytest.mark.asyncio
    async def test_emits_close_tool_events(self, tmp_path: Path) -> None:
        config = MockConfig(
            scenarios=[
                MockScenario(
                    steps_to_close=["step-1", "step-2"],
                )
            ]
        )
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        tool_use_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_use_events) == 2
        assert tool_use_events[0].tool_name == "close_step"
        parsed_input = json.loads(tool_use_events[0].tool_input)
        assert parsed_input["step_id"] == "step-1"
        assert parsed_input["reason"] == "done"

    @pytest.mark.asyncio
    async def test_close_with_custom_reasons(self, tmp_path: Path) -> None:
        config = MockConfig(
            scenarios=[
                MockScenario(
                    steps_to_close=["step-1"],
                    close_reasons={"step-1": "completed perfectly"},
                )
            ]
        )
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        tool_use_events = [e for e in events if isinstance(e, ToolUseEvent)]
        parsed_input = json.loads(tool_use_events[0].tool_input)
        assert parsed_input["reason"] == "completed perfectly"

    @pytest.mark.asyncio
    async def test_close_emits_tool_result(self, tmp_path: Path) -> None:
        config = MockConfig(scenarios=[MockScenario(steps_to_close=["step-1"])])
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        tool_results = [e for e in events if isinstance(e, ToolResultEvent)]
        assert len(tool_results) == 1
        assert "step-1" in tool_results[0].output
        assert tool_results[0].is_error is False


# ------------------------------------------------------------------
# steps_to_block
# ------------------------------------------------------------------


class TestStepsToBlock:
    @pytest.mark.asyncio
    async def test_emits_block_tool_events(self, tmp_path: Path) -> None:
        config = MockConfig(scenarios=[MockScenario(steps_to_block=["step-3"])])
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        tool_use_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_use_events) == 1
        assert tool_use_events[0].tool_name == "block_step"
        parsed_input = json.loads(tool_use_events[0].tool_input)
        assert parsed_input["step_id"] == "step-3"
        assert parsed_input["reason"] == "blocked"

    @pytest.mark.asyncio
    async def test_block_with_custom_reason(self, tmp_path: Path) -> None:
        config = MockConfig(
            scenarios=[
                MockScenario(
                    steps_to_block=["step-3"],
                    close_reasons={"step-3": "needs human review"},
                )
            ]
        )
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        tool_use_events = [e for e in events if isinstance(e, ToolUseEvent)]
        parsed_input = json.loads(tool_use_events[0].tool_input)
        assert parsed_input["reason"] == "needs human review"


# ------------------------------------------------------------------
# steps_to_defer
# ------------------------------------------------------------------


class TestStepsToDefer:
    @pytest.mark.asyncio
    async def test_emits_defer_tool_events(self, tmp_path: Path) -> None:
        config = MockConfig(scenarios=[MockScenario(steps_to_defer=["step-4"])])
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        tool_use_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_use_events) == 1
        assert tool_use_events[0].tool_name == "defer_step"
        parsed_input = json.loads(tool_use_events[0].tool_input)
        assert parsed_input["step_id"] == "step-4"
        assert parsed_input["reason"] == "deferred"

    @pytest.mark.asyncio
    async def test_defer_with_custom_reason(self, tmp_path: Path) -> None:
        config = MockConfig(
            scenarios=[
                MockScenario(
                    steps_to_defer=["step-4"],
                    close_reasons={"step-4": "waiting for upstream"},
                )
            ]
        )
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        tool_use_events = [e for e in events if isinstance(e, ToolUseEvent)]
        parsed_input = json.loads(tool_use_events[0].tool_input)
        assert parsed_input["reason"] == "waiting for upstream"


# ------------------------------------------------------------------
# auto_close_steps
# ------------------------------------------------------------------


class TestAutoCloseSteps:
    @pytest.mark.asyncio
    async def test_auto_close_emits_marker(self, tmp_path: Path) -> None:
        config = MockConfig(scenarios=[MockScenario(auto_close_steps=True)])
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 1
        marker = json.loads(text_events[0].text)
        assert marker["action"] == "auto_close"

    @pytest.mark.asyncio
    async def test_auto_close_excludes_handled_steps(self, tmp_path: Path) -> None:
        config = MockConfig(
            scenarios=[
                MockScenario(
                    auto_close_steps=True,
                    steps_to_close=["step-1"],
                    steps_to_block=["step-2"],
                    steps_to_defer=["step-3"],
                    steps_to_leave_open=["step-4"],
                )
            ]
        )
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        text_events = [e for e in events if isinstance(e, TextEvent)]
        marker = json.loads(text_events[0].text)
        excluded = set(marker["excluded"])
        assert "step-1" in excluded
        assert "step-2" in excluded
        assert "step-3" in excluded
        assert "step-4" in excluded

    @pytest.mark.asyncio
    async def test_no_auto_close_no_marker(self, tmp_path: Path) -> None:
        config = MockConfig(scenarios=[MockScenario(auto_close_steps=False)])
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 0


# ------------------------------------------------------------------
# exit_code
# ------------------------------------------------------------------


class TestExitCode:
    @pytest.mark.asyncio
    async def test_zero_exit_code_success(self, tmp_path: Path) -> None:
        config = MockConfig(scenarios=[MockScenario(exit_code=0)])
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        result_events = [e for e in events if isinstance(e, ResultEvent)]
        assert result_events[0].is_success is True

    @pytest.mark.asyncio
    async def test_nonzero_exit_code_failure(self, tmp_path: Path) -> None:
        config = MockConfig(scenarios=[MockScenario(exit_code=1)])
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        result_events = [e for e in events if isinstance(e, ResultEvent)]
        assert result_events[0].is_success is False

    @pytest.mark.asyncio
    async def test_exit_code_137(self, tmp_path: Path) -> None:
        config = MockConfig(scenarios=[MockScenario(exit_code=137)])
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        result_events = [e for e in events if isinstance(e, ResultEvent)]
        assert result_events[0].is_success is False


# ------------------------------------------------------------------
# handoff_after_step (SIGUSR1)
# ------------------------------------------------------------------


class TestHandoffAfterStep:
    @pytest.mark.asyncio
    async def test_sigusr1_sent_after_close_step(self, tmp_path: Path) -> None:
        config = MockConfig(
            scenarios=[
                MockScenario(
                    steps_to_close=["step-1", "step-2"],
                    handoff_after_step="step-1",
                )
            ]
        )
        backend = MockBackend(config=config)

        sigusr1_received = False

        def _handler(signum: int, frame: Any) -> None:
            nonlocal sigusr1_received
            sigusr1_received = True

        old_handler = signal.signal(signal.SIGUSR1, _handler)
        try:
            await _collect_events(backend, worktree_path=tmp_path)
            assert sigusr1_received is True
        finally:
            signal.signal(signal.SIGUSR1, old_handler)

    @pytest.mark.asyncio
    async def test_sigusr1_sent_after_block_step(self, tmp_path: Path) -> None:
        config = MockConfig(
            scenarios=[
                MockScenario(
                    steps_to_block=["step-3"],
                    handoff_after_step="step-3",
                )
            ]
        )
        backend = MockBackend(config=config)

        sigusr1_received = False

        def _handler(signum: int, frame: Any) -> None:
            nonlocal sigusr1_received
            sigusr1_received = True

        old_handler = signal.signal(signal.SIGUSR1, _handler)
        try:
            await _collect_events(backend, worktree_path=tmp_path)
            assert sigusr1_received is True
        finally:
            signal.signal(signal.SIGUSR1, old_handler)

    @pytest.mark.asyncio
    async def test_sigusr1_sent_after_defer_step(self, tmp_path: Path) -> None:
        config = MockConfig(
            scenarios=[
                MockScenario(
                    steps_to_defer=["step-5"],
                    handoff_after_step="step-5",
                )
            ]
        )
        backend = MockBackend(config=config)

        sigusr1_received = False

        def _handler(signum: int, frame: Any) -> None:
            nonlocal sigusr1_received
            sigusr1_received = True

        old_handler = signal.signal(signal.SIGUSR1, _handler)
        try:
            await _collect_events(backend, worktree_path=tmp_path)
            assert sigusr1_received is True
        finally:
            signal.signal(signal.SIGUSR1, old_handler)

    @pytest.mark.asyncio
    async def test_no_sigusr1_when_no_handoff(self, tmp_path: Path) -> None:
        config = MockConfig(
            scenarios=[
                MockScenario(
                    steps_to_close=["step-1"],
                    handoff_after_step=None,
                )
            ]
        )
        backend = MockBackend(config=config)

        sigusr1_received = False

        def _handler(signum: int, frame: Any) -> None:
            nonlocal sigusr1_received
            sigusr1_received = True

        old_handler = signal.signal(signal.SIGUSR1, _handler)
        try:
            await _collect_events(backend, worktree_path=tmp_path)
            assert sigusr1_received is False
        finally:
            signal.signal(signal.SIGUSR1, old_handler)


# ------------------------------------------------------------------
# timeout_behavior
# ------------------------------------------------------------------


class TestTimeoutBehavior:
    @pytest.mark.asyncio
    async def test_timeout_blocks_indefinitely(self, tmp_path: Path) -> None:
        """timeout_behavior=True causes launch to block; verify with timeout."""
        config = MockConfig(scenarios=[MockScenario(timeout_behavior=True)])
        backend = MockBackend(config=config)

        events: list[Event] = []

        async def _run() -> None:
            async for event in backend.launch(
                prompt=json.dumps({"mol_id": "p", "instruction": "p"}),
                worktree_path=tmp_path,
            ):
                events.append(event)

        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(_run(), timeout=0.1)

        # Should have received the blocking text event before timeout
        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 1
        assert "blocking" in text_events[0].text


# ------------------------------------------------------------------
# kill
# ------------------------------------------------------------------


class TestKill:
    def test_kill_is_noop(self) -> None:
        backend = MockBackend()
        backend.kill()  # should not raise


# ------------------------------------------------------------------
# Event ordering
# ------------------------------------------------------------------


class TestEventOrdering:
    @pytest.mark.asyncio
    async def test_emit_events_before_step_actions(self, tmp_path: Path) -> None:
        """Scripted emit_events come before step action events."""
        config = MockConfig(
            scenarios=[
                MockScenario(
                    emit_events=[{"type": "text", "text": "scripted"}],
                    steps_to_close=["step-1"],
                )
            ]
        )
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        # First event should be the scripted text
        assert isinstance(events[0], TextEvent)
        assert events[0].text == "scripted"
        # Then the close tool events
        assert isinstance(events[1], ToolUseEvent)

    @pytest.mark.asyncio
    async def test_result_event_always_last(self, tmp_path: Path) -> None:
        config = MockConfig(
            scenarios=[
                MockScenario(
                    emit_events=[{"type": "text", "text": "first"}],
                    steps_to_close=["step-1"],
                )
            ]
        )
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        assert isinstance(events[-1], ResultEvent)


# ------------------------------------------------------------------
# Combined scenarios
# ------------------------------------------------------------------


class TestCombinedScenarios:
    @pytest.mark.asyncio
    async def test_close_block_and_defer_in_one_scenario(self, tmp_path: Path) -> None:
        config = MockConfig(
            scenarios=[
                MockScenario(
                    steps_to_close=["s1"],
                    steps_to_block=["s2"],
                    steps_to_defer=["s3"],
                    close_reasons={
                        "s1": "all done",
                        "s2": "stuck",
                        "s3": "later",
                    },
                )
            ]
        )
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        tool_use_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_use_events) == 3
        assert tool_use_events[0].tool_name == "close_step"
        assert tool_use_events[1].tool_name == "block_step"
        assert tool_use_events[2].tool_name == "defer_step"

        # Verify reasons
        for tue in tool_use_events:
            parsed = json.loads(tue.tool_input)
            if parsed["step_id"] == "s1":
                assert parsed["reason"] == "all done"
            elif parsed["step_id"] == "s2":
                assert parsed["reason"] == "stuck"
            elif parsed["step_id"] == "s3":
                assert parsed["reason"] == "later"

    @pytest.mark.asyncio
    async def test_full_config_from_file(self, tmp_path: Path) -> None:
        """End-to-end: load config from file, run two scenarios."""
        config_data = {
            "scenarios": [
                {
                    "exit_code": 1,
                    "steps_to_close": ["step-a"],
                    "close_reasons": {"step-a": "failed"},
                    "emit_events": [{"type": "text", "text": "attempt 1"}],
                },
                {
                    "exit_code": 0,
                    "steps_to_close": ["step-a", "step-b"],
                    "emit_events": [{"type": "text", "text": "attempt 2"}],
                },
            ]
        }
        config_file = tmp_path / "mock.json"
        config_file.write_text(json.dumps(config_data))

        config = load_mock_config(config_file)
        backend = MockBackend(config=config)

        # First invocation
        events1 = await _collect_events(backend, worktree_path=tmp_path)
        text1 = [e for e in events1 if isinstance(e, TextEvent)]
        result1 = [e for e in events1 if isinstance(e, ResultEvent)]
        assert text1[0].text == "attempt 1"
        assert result1[0].is_success is False

        # Second invocation
        events2 = await _collect_events(backend, worktree_path=tmp_path)
        text2 = [e for e in events2 if isinstance(e, TextEvent)]
        result2 = [e for e in events2 if isinstance(e, ResultEvent)]
        assert text2[0].text == "attempt 2"
        assert result2[0].is_success is True

        # Third invocation reuses last scenario
        events3 = await _collect_events(backend, worktree_path=tmp_path)
        text3 = [e for e in events3 if isinstance(e, TextEvent)]
        assert text3[0].text == "attempt 2"

    @pytest.mark.asyncio
    async def test_post_complete_script_runs(self, tmp_path: Path) -> None:
        """post_complete_script creates a file in repo_dir after steps."""
        # worktree_path = repo/.choochoo/worktrees/mol → repo_dir = repo
        repo_dir = tmp_path / "repo"
        repo_dir.mkdir()
        wt_dir = repo_dir / ".choochoo" / "worktrees" / "mol-1"
        wt_dir.mkdir(parents=True)

        config = MockConfig(
            scenarios=[
                MockScenario(
                    post_complete_script="touch marker.txt",
                    exit_code=0,
                )
            ]
        )
        backend = MockBackend(config=config)
        events = await _collect_events(
            backend,
            prompt=json.dumps(
                {"mol_id": "mol-1", "instruction": "Execute this molecule: mol-1"}
            ),
            worktree_path=wt_dir,
        )

        # Script should have created marker.txt in repo_dir
        assert (repo_dir / "marker.txt").exists()
        # ResultEvent still emitted
        assert isinstance(events[-1], ResultEvent)

    @pytest.mark.asyncio
    async def test_post_complete_script_none_no_op(self, tmp_path: Path) -> None:
        """When post_complete_script is None, no script runs."""
        repo_dir = tmp_path / "repo"
        repo_dir.mkdir()
        wt_dir = repo_dir / ".choochoo" / "worktrees" / "mol-1"
        wt_dir.mkdir(parents=True)

        config = MockConfig(
            scenarios=[
                MockScenario(
                    post_complete_script=None,
                    exit_code=0,
                )
            ]
        )
        backend = MockBackend(config=config)
        events = await _collect_events(
            backend,
            prompt=json.dumps(
                {"mol_id": "mol-1", "instruction": "Execute this molecule: mol-1"}
            ),
            worktree_path=wt_dir,
        )

        # No marker created
        assert not (repo_dir / "marker.txt").exists()
        assert isinstance(events[-1], ResultEvent)

    @pytest.mark.asyncio
    async def test_steps_to_leave_open_not_emitted(self, tmp_path: Path) -> None:
        """steps_to_leave_open should not produce any step events."""
        config = MockConfig(
            scenarios=[
                MockScenario(
                    steps_to_leave_open=["step-x"],
                )
            ]
        )
        backend = MockBackend(config=config)
        events = await _collect_events(backend, worktree_path=tmp_path)

        tool_use_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_use_events) == 0
