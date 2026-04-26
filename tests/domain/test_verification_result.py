"""Tests for VerificationResult domain model."""

from typing import Any

from choochoo.domain.verification_result import (
    VerificationCommandFailed,
    VerificationPassed,
    VerificationResult,
)

# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


class TestVerificationPassed:
    def test_construction(self) -> None:
        result = VerificationPassed()
        assert isinstance(result, VerificationPassed)

    def test_is_verification_result(self) -> None:
        result: VerificationResult = VerificationPassed()
        assert isinstance(result, VerificationPassed)

    def test_frozen(self) -> None:
        result = VerificationPassed()
        try:
            result.x = 1  # type: ignore[attr-defined]
            assert False, "Should have raised"
        except AttributeError:
            pass


class TestVerificationCommandFailed:
    def test_construction(self) -> None:
        result = VerificationCommandFailed(
            command="pytest",
            exit_code=1,
            stdout="FAILED test_foo",
            stderr="",
        )
        assert result.command == "pytest"
        assert result.exit_code == 1
        assert result.stdout == "FAILED test_foo"
        assert result.stderr == ""

    def test_with_stderr(self) -> None:
        result = VerificationCommandFailed(
            command="make build",
            exit_code=2,
            stdout="",
            stderr="Error: missing dependency",
        )
        assert result.stderr == "Error: missing dependency"
        assert result.exit_code == 2

    def test_negative_exit_code(self) -> None:
        result = VerificationCommandFailed(
            command="./run.sh",
            exit_code=-9,
            stdout="",
            stderr="Killed",
        )
        assert result.exit_code == -9

    def test_empty_output(self) -> None:
        result = VerificationCommandFailed(
            command="true",
            exit_code=1,
            stdout="",
            stderr="",
        )
        assert result.stdout == ""
        assert result.stderr == ""


# ---------------------------------------------------------------------------
# Equality
# ---------------------------------------------------------------------------


class TestEquality:
    def test_passed_equality(self) -> None:
        assert VerificationPassed() == VerificationPassed()

    def test_failed_equality(self) -> None:
        a = VerificationCommandFailed(
            command="pytest", exit_code=1, stdout="out", stderr="err"
        )
        b = VerificationCommandFailed(
            command="pytest", exit_code=1, stdout="out", stderr="err"
        )
        assert a == b

    def test_failed_inequality(self) -> None:
        a = VerificationCommandFailed(
            command="pytest", exit_code=1, stdout="out", stderr="err"
        )
        b = VerificationCommandFailed(
            command="pytest", exit_code=2, stdout="out", stderr="err"
        )
        assert a != b

    def test_different_types_not_equal(self) -> None:
        result: Any = VerificationPassed()
        assert result != VerificationCommandFailed(
            command="x", exit_code=1, stdout="", stderr=""
        )
