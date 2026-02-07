"""Tests for verification module."""

from __future__ import annotations

from pathlib import Path

import pytest

from choochoo.verification import (
    BashCheck,
    FileExistsCheck,
    FileNotExistsCheck,
    parse_acceptance_criteria,
    parse_check,
)


class TestBashCheck:
    """BashCheck runs shell commands and checks exit code."""

    async def test_passing_command(self, tmp_path: Path) -> None:
        check = BashCheck("true")
        result = await check.run(str(tmp_path))
        assert result.passed is True
        assert "bash: true" in result.check_name

    async def test_failing_command(self, tmp_path: Path) -> None:
        check = BashCheck("false")
        result = await check.run(str(tmp_path))
        assert result.passed is False

    async def test_command_output_captured(self, tmp_path: Path) -> None:
        check = BashCheck("echo hello && exit 1")
        result = await check.run(str(tmp_path))
        assert result.passed is False

    def test_custom_timeout(self) -> None:
        check = BashCheck("just check", timeout=300.0)
        assert check._timeout == 300.0

    def test_default_timeout(self) -> None:
        check = BashCheck("just check")
        assert check._timeout == 120.0

    def test_describe(self) -> None:
        check = BashCheck("just check")
        assert check.describe() == "bash: just check"


class TestFileExistsCheck:
    """FileExistsCheck passes when the file exists."""

    async def test_existing_file(self, tmp_path: Path) -> None:
        (tmp_path / "test.txt").write_text("hello")
        check = FileExistsCheck("test.txt")
        result = await check.run(str(tmp_path))
        assert result.passed is True

    async def test_missing_file(self, tmp_path: Path) -> None:
        check = FileExistsCheck("missing.txt")
        result = await check.run(str(tmp_path))
        assert result.passed is False
        assert "not found" in result.message

    def test_describe(self) -> None:
        check = FileExistsCheck("src/foo.py")
        assert check.describe() == "file_exists: src/foo.py"


class TestFileNotExistsCheck:
    """FileNotExistsCheck passes when the file is absent."""

    async def test_absent_file(self, tmp_path: Path) -> None:
        check = FileNotExistsCheck("missing.txt")
        result = await check.run(str(tmp_path))
        assert result.passed is True

    async def test_existing_file_fails(self, tmp_path: Path) -> None:
        (tmp_path / "exists.txt").write_text("hello")
        check = FileNotExistsCheck("exists.txt")
        result = await check.run(str(tmp_path))
        assert result.passed is False
        assert "still exists" in result.message


class TestParseCheck:
    """parse_check parses individual DSL lines."""

    def test_bash(self) -> None:
        check = parse_check("bash: just check")
        assert isinstance(check, BashCheck)
        assert check.describe() == "bash: just check"

    def test_bash_with_timeout(self) -> None:
        check = parse_check("bash: just check", timeout=300.0)
        assert isinstance(check, BashCheck)
        assert check._timeout == 300.0

    def test_file_exists(self) -> None:
        check = parse_check("file_exists: src/foo.py")
        assert isinstance(check, FileExistsCheck)

    def test_file_not_exists(self) -> None:
        check = parse_check("file_not_exists: old_module.py")
        assert isinstance(check, FileNotExistsCheck)

    def test_unknown_type_raises(self) -> None:
        with pytest.raises(ValueError, match="Unknown check type"):
            parse_check("foobar: arg")

    def test_invalid_format_raises(self) -> None:
        with pytest.raises(ValueError, match="Invalid check"):
            parse_check("not a valid line")

    def test_bash_empty_command_raises(self) -> None:
        with pytest.raises(ValueError, match="Invalid check"):
            parse_check("bash:")


class TestParseAcceptanceCriteria:
    """parse_acceptance_criteria parses multi-line criteria strings."""

    def test_multiple_checks(self) -> None:
        criteria = "bash: just check\nfile_exists: src/foo.py\nbash: echo ok\n"
        checks = parse_acceptance_criteria(criteria)
        assert len(checks) == 3
        assert isinstance(checks[0], BashCheck)
        assert isinstance(checks[1], FileExistsCheck)
        assert isinstance(checks[2], BashCheck)

    def test_comments_skipped(self) -> None:
        criteria = "# This is a comment\nbash: true\n"
        checks = parse_acceptance_criteria(criteria)
        assert len(checks) == 1

    def test_blank_lines_skipped(self) -> None:
        criteria = "\n\nbash: true\n\n"
        checks = parse_acceptance_criteria(criteria)
        assert len(checks) == 1

    def test_plain_text_skipped(self) -> None:
        criteria = (
            "The module should export a public API\n" "bash: just check\n" "All tests must pass\n"
        )
        checks = parse_acceptance_criteria(criteria)
        assert len(checks) == 1
        assert isinstance(checks[0], BashCheck)

    def test_unknown_dsl_prefix_is_ignored_as_plain_text(self) -> None:
        criteria = "bash: true\nnot_a_check: nope\n"
        checks = parse_acceptance_criteria(criteria)
        assert len(checks) == 1
        assert isinstance(checks[0], BashCheck)

    def test_malformed_dsl_line_raises(self) -> None:
        with pytest.raises(ValueError, match="Invalid check specification"):
            parse_acceptance_criteria("bash:\n")

    def test_empty_string(self) -> None:
        assert parse_acceptance_criteria("") == []
