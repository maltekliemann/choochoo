"""Tests for VerificationCommand domain model."""

from choochoo.domain.verification_command import VerificationCommand

# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


class TestVerificationCommandConstruction:
    def test_construction(self) -> None:
        cmd = VerificationCommand(command="pytest")
        assert cmd.command == "pytest"

    def test_frozen(self) -> None:
        cmd = VerificationCommand(command="pytest")
        try:
            cmd.command = "other"  # type: ignore[misc]
            assert False, "Should have raised"
        except AttributeError:
            pass


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


class TestParseSingleCommand:
    def test_single_line(self) -> None:
        commands = VerificationCommand.parse("pytest")
        assert len(commands) == 1
        assert commands[0].command == "pytest"

    def test_single_line_with_trailing_newline(self) -> None:
        commands = VerificationCommand.parse("pytest\n")
        assert len(commands) == 1
        assert commands[0].command == "pytest"


class TestParseMultipleCommands:
    def test_two_commands(self) -> None:
        criteria = "pytest\nmypy src"
        commands = VerificationCommand.parse(criteria)
        assert len(commands) == 2
        assert commands[0].command == "pytest"
        assert commands[1].command == "mypy src"

    def test_three_commands(self) -> None:
        criteria = "black --check src\nmypy src\npytest"
        commands = VerificationCommand.parse(criteria)
        assert len(commands) == 3
        assert commands[0].command == "black --check src"
        assert commands[1].command == "mypy src"
        assert commands[2].command == "pytest"


class TestParseWhitespaceHandling:
    def test_leading_whitespace_trimmed(self) -> None:
        commands = VerificationCommand.parse("  pytest")
        assert commands[0].command == "pytest"

    def test_trailing_whitespace_trimmed(self) -> None:
        commands = VerificationCommand.parse("pytest  ")
        assert commands[0].command == "pytest"

    def test_both_sides_trimmed(self) -> None:
        commands = VerificationCommand.parse("  pytest  ")
        assert commands[0].command == "pytest"

    def test_whitespace_between_commands(self) -> None:
        criteria = "  pytest  \n  mypy src  "
        commands = VerificationCommand.parse(criteria)
        assert len(commands) == 2
        assert commands[0].command == "pytest"
        assert commands[1].command == "mypy src"


class TestParseEmptyLines:
    def test_empty_string(self) -> None:
        commands = VerificationCommand.parse("")
        assert commands == []

    def test_only_whitespace(self) -> None:
        commands = VerificationCommand.parse("   ")
        assert commands == []

    def test_only_newlines(self) -> None:
        commands = VerificationCommand.parse("\n\n\n")
        assert commands == []

    def test_blank_lines_between_commands(self) -> None:
        criteria = "pytest\n\n\nmypy src"
        commands = VerificationCommand.parse(criteria)
        assert len(commands) == 2
        assert commands[0].command == "pytest"
        assert commands[1].command == "mypy src"

    def test_blank_lines_with_whitespace(self) -> None:
        criteria = "pytest\n   \n  \nmypy src"
        commands = VerificationCommand.parse(criteria)
        assert len(commands) == 2
        assert commands[0].command == "pytest"
        assert commands[1].command == "mypy src"


class TestParseEdgeCases:
    def test_command_with_shell_characters(self) -> None:
        commands = VerificationCommand.parse("bash -c 'echo hello && echo world'")
        assert len(commands) == 1
        assert commands[0].command == "bash -c 'echo hello && echo world'"

    def test_command_with_pipes(self) -> None:
        commands = VerificationCommand.parse("cat file.txt | grep error")
        assert commands[0].command == "cat file.txt | grep error"

    def test_multiline_realistic(self) -> None:
        criteria = """bash: just check
bash: pytest --tb=short
bash: mypy --strict src"""
        commands = VerificationCommand.parse(criteria)
        assert len(commands) == 3
        assert commands[0].command == "bash: just check"
        assert commands[1].command == "bash: pytest --tb=short"
        assert commands[2].command == "bash: mypy --strict src"


# ---------------------------------------------------------------------------
# Equality
# ---------------------------------------------------------------------------


class TestEquality:
    def test_equal_commands(self) -> None:
        assert VerificationCommand(command="pytest") == VerificationCommand(
            command="pytest"
        )

    def test_different_commands(self) -> None:
        assert VerificationCommand(command="pytest") != VerificationCommand(
            command="mypy"
        )
