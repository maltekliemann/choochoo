"""Tests for AgentSession and TokenUsage domain models."""

from pathlib import Path

import pytest

from choochoo.domain.agent_session import AgentSession, TokenUsage

# ---------------------------------------------------------------------------
# TokenUsage — Construction
# ---------------------------------------------------------------------------


class TestTokenUsageConstruction:
    def test_all_fields(self) -> None:
        usage = TokenUsage(
            input_tokens=100,
            output_tokens=200,
            cache_read_tokens=50,
            cache_write_tokens=25,
            cost_usd=0.05,
        )
        assert usage.input_tokens == 100
        assert usage.output_tokens == 200
        assert usage.cache_read_tokens == 50
        assert usage.cache_write_tokens == 25
        assert usage.cost_usd == 0.05

    def test_zero_values(self) -> None:
        usage = TokenUsage(
            input_tokens=0,
            output_tokens=0,
            cache_read_tokens=0,
            cache_write_tokens=0,
            cost_usd=0.0,
        )
        assert usage.input_tokens == 0
        assert usage.output_tokens == 0
        assert usage.cache_read_tokens == 0
        assert usage.cache_write_tokens == 0
        assert usage.cost_usd == 0.0

    def test_frozen(self) -> None:
        usage = TokenUsage(
            input_tokens=1,
            output_tokens=2,
            cache_read_tokens=3,
            cache_write_tokens=4,
            cost_usd=0.01,
        )
        try:
            usage.input_tokens = 999  # type: ignore[misc]
            assert False, "Should have raised"
        except AttributeError:
            pass


# ---------------------------------------------------------------------------
# TokenUsage — Addition
# ---------------------------------------------------------------------------


class TestTokenUsageAddition:
    def test_add_two_usages(self) -> None:
        a = TokenUsage(
            input_tokens=100,
            output_tokens=200,
            cache_read_tokens=50,
            cache_write_tokens=25,
            cost_usd=0.05,
        )
        b = TokenUsage(
            input_tokens=300,
            output_tokens=400,
            cache_read_tokens=150,
            cache_write_tokens=75,
            cost_usd=0.10,
        )
        result = a + b
        assert result.input_tokens == 400
        assert result.output_tokens == 600
        assert result.cache_read_tokens == 200
        assert result.cache_write_tokens == 100
        assert result.cost_usd == pytest.approx(0.15)

    def test_add_zero_usage(self) -> None:
        a = TokenUsage(
            input_tokens=100,
            output_tokens=200,
            cache_read_tokens=50,
            cache_write_tokens=25,
            cost_usd=0.05,
        )
        zero = TokenUsage(
            input_tokens=0,
            output_tokens=0,
            cache_read_tokens=0,
            cache_write_tokens=0,
            cost_usd=0.0,
        )
        result = a + zero
        assert result == a

    def test_add_returns_new_instance(self) -> None:
        a = TokenUsage(
            input_tokens=10,
            output_tokens=20,
            cache_read_tokens=5,
            cache_write_tokens=2,
            cost_usd=0.01,
        )
        b = TokenUsage(
            input_tokens=10,
            output_tokens=20,
            cache_read_tokens=5,
            cache_write_tokens=2,
            cost_usd=0.01,
        )
        result = a + b
        assert result is not a
        assert result is not b

    def test_add_not_implemented_for_other_types(self) -> None:
        usage = TokenUsage(
            input_tokens=1,
            output_tokens=2,
            cache_read_tokens=3,
            cache_write_tokens=4,
            cost_usd=0.01,
        )
        try:
            usage + 1  # type: ignore[operator]
            assert False, "Should have raised"
        except TypeError:
            pass

    def test_accumulate_multiple(self) -> None:
        usages = [
            TokenUsage(
                input_tokens=10,
                output_tokens=20,
                cache_read_tokens=5,
                cache_write_tokens=2,
                cost_usd=0.01,
            ),
            TokenUsage(
                input_tokens=30,
                output_tokens=40,
                cache_read_tokens=15,
                cache_write_tokens=8,
                cost_usd=0.02,
            ),
            TokenUsage(
                input_tokens=50,
                output_tokens=60,
                cache_read_tokens=25,
                cache_write_tokens=10,
                cost_usd=0.03,
            ),
        ]
        total = usages[0]
        for u in usages[1:]:
            total = total + u
        assert total.input_tokens == 90
        assert total.output_tokens == 120
        assert total.cache_read_tokens == 45
        assert total.cache_write_tokens == 20
        assert total.cost_usd == pytest.approx(0.06)


# ---------------------------------------------------------------------------
# TokenUsage — Equality
# ---------------------------------------------------------------------------


class TestTokenUsageEquality:
    def test_equal_usages(self) -> None:
        a = TokenUsage(
            input_tokens=100,
            output_tokens=200,
            cache_read_tokens=50,
            cache_write_tokens=25,
            cost_usd=0.05,
        )
        b = TokenUsage(
            input_tokens=100,
            output_tokens=200,
            cache_read_tokens=50,
            cache_write_tokens=25,
            cost_usd=0.05,
        )
        assert a == b

    def test_unequal_usages(self) -> None:
        a = TokenUsage(
            input_tokens=100,
            output_tokens=200,
            cache_read_tokens=50,
            cache_write_tokens=25,
            cost_usd=0.05,
        )
        b = TokenUsage(
            input_tokens=100,
            output_tokens=200,
            cache_read_tokens=50,
            cache_write_tokens=25,
            cost_usd=0.06,
        )
        assert a != b


# ---------------------------------------------------------------------------
# AgentSession — Construction
# ---------------------------------------------------------------------------


class TestAgentSessionConstruction:
    def test_all_fields(self) -> None:
        usage = TokenUsage(
            input_tokens=100,
            output_tokens=200,
            cache_read_tokens=50,
            cache_write_tokens=25,
            cost_usd=0.05,
        )
        session = AgentSession(
            pid=12345,
            log_file_path=Path("/tmp/agent.log"),
            token_usage=usage,
            cost_usd=0.05,
            duration_seconds=120.5,
            exit_code=0,
        )
        assert session.pid == 12345
        assert session.log_file_path == Path("/tmp/agent.log")
        assert session.token_usage == usage
        assert session.cost_usd == 0.05
        assert session.duration_seconds == 120.5
        assert session.exit_code == 0

    def test_exit_code_none(self) -> None:
        usage = TokenUsage(
            input_tokens=0,
            output_tokens=0,
            cache_read_tokens=0,
            cache_write_tokens=0,
            cost_usd=0.0,
        )
        session = AgentSession(
            pid=1,
            log_file_path=Path("/dev/null"),
            token_usage=usage,
            cost_usd=0.0,
            duration_seconds=0.0,
            exit_code=None,
        )
        assert session.exit_code is None

    def test_frozen(self) -> None:
        usage = TokenUsage(
            input_tokens=0,
            output_tokens=0,
            cache_read_tokens=0,
            cache_write_tokens=0,
            cost_usd=0.0,
        )
        session = AgentSession(
            pid=1,
            log_file_path=Path("/dev/null"),
            token_usage=usage,
            cost_usd=0.0,
            duration_seconds=0.0,
            exit_code=0,
        )
        try:
            session.pid = 999  # type: ignore[misc]
            assert False, "Should have raised"
        except AttributeError:
            pass

    def test_zero_duration_and_cost(self) -> None:
        usage = TokenUsage(
            input_tokens=0,
            output_tokens=0,
            cache_read_tokens=0,
            cache_write_tokens=0,
            cost_usd=0.0,
        )
        session = AgentSession(
            pid=1,
            log_file_path=Path("/tmp/log"),
            token_usage=usage,
            cost_usd=0.0,
            duration_seconds=0.0,
            exit_code=0,
        )
        assert session.cost_usd == 0.0
        assert session.duration_seconds == 0.0


# ---------------------------------------------------------------------------
# AgentSession — Equality
# ---------------------------------------------------------------------------


class TestAgentSessionEquality:
    def test_equal_sessions(self) -> None:
        usage = TokenUsage(
            input_tokens=100,
            output_tokens=200,
            cache_read_tokens=50,
            cache_write_tokens=25,
            cost_usd=0.05,
        )
        a = AgentSession(
            pid=1,
            log_file_path=Path("/tmp/a.log"),
            token_usage=usage,
            cost_usd=0.05,
            duration_seconds=10.0,
            exit_code=0,
        )
        b = AgentSession(
            pid=1,
            log_file_path=Path("/tmp/a.log"),
            token_usage=usage,
            cost_usd=0.05,
            duration_seconds=10.0,
            exit_code=0,
        )
        assert a == b

    def test_different_pid_not_equal(self) -> None:
        usage = TokenUsage(
            input_tokens=100,
            output_tokens=200,
            cache_read_tokens=50,
            cache_write_tokens=25,
            cost_usd=0.05,
        )
        a = AgentSession(
            pid=1,
            log_file_path=Path("/tmp/a.log"),
            token_usage=usage,
            cost_usd=0.05,
            duration_seconds=10.0,
            exit_code=0,
        )
        b = AgentSession(
            pid=2,
            log_file_path=Path("/tmp/a.log"),
            token_usage=usage,
            cost_usd=0.05,
            duration_seconds=10.0,
            exit_code=0,
        )
        assert a != b
