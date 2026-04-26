"""Tests for PlainOutputFormatter — plain-text output for pipes/CI."""

from __future__ import annotations

from io import StringIO
from pathlib import Path

from choochoo.adapters.plain_output import (
    PlainOutputFormatter,
    _elapsed_str,
    _format_duration,
    _format_tokens_k,
    _token_line,
)
from choochoo.application.contracts.output_formatter import OutputFormatterProtocol
from choochoo.domain.agent_session import TokenUsage
from choochoo.domain.inspector_result import (
    Passed,
    Rejected,
    VerificationFailed,
    VoteRecorded,
    VoteThresholdReached,
)
from choochoo.domain.refinery_result import MergeConflict, Merged, RebaseConflict

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


def _make_token_usage(
    *,
    input_tokens: int = 125000,
    output_tokens: int = 18000,
    cache_read_tokens: int = 89000,
    cache_write_tokens: int = 5000,
    cost_usd: float = 0.42,
) -> TokenUsage:
    return TokenUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_write_tokens=cache_write_tokens,
        cost_usd=cost_usd,
    )


def _make_formatter(
    *, quiet_agent: bool = False
) -> tuple[PlainOutputFormatter, StringIO]:
    """Create a formatter with a captured string buffer."""
    buf = StringIO()
    fmt = PlainOutputFormatter(file=buf, quiet_agent=quiet_agent)
    return fmt, buf


def _output(buf: StringIO) -> str:
    """Return all captured output as a plain string."""
    return buf.getvalue()


# ------------------------------------------------------------------
# Protocol conformance
# ------------------------------------------------------------------


class TestProtocolConformance:
    def test_satisfies_protocol(self) -> None:
        fmt, _ = _make_formatter()
        assert isinstance(fmt, OutputFormatterProtocol)


# ------------------------------------------------------------------
# No ANSI escapes
# ------------------------------------------------------------------


class TestNoAnsiEscapes:
    """Verify that output contains no ANSI escape codes."""

    def test_banner_no_escapes(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_banner(Path("/tmp/logs"))
        out = _output(buf)
        assert "\x1b" not in out

    def test_compound_molecule_loaded_no_escapes(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_compound_molecule_loaded(0, "mol-aaa", "Title")
        out = _output(buf)
        assert "\x1b" not in out

    def test_compound_start_no_escapes(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_compound_start(["mol-aaa", "mol-bbb"], 5, Path("/tmp/logs"))
        out = _output(buf)
        assert "\x1b" not in out

    def test_molecule_start_no_escapes(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_molecule_start(0, 2, "mol-aaa", "Set up auth", 3)
        out = _output(buf)
        assert "\x1b" not in out

    def test_agent_exited_no_escapes(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_agent_exited(527.0, 0, 3, 3, _make_token_usage())
        out = _output(buf)
        assert "\x1b" not in out

    def test_summary_no_escapes(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_compound_summary(
            {"mol-aaa": "done", "mol-bbb": "failed"},
            801.0,
            _make_token_usage(),
            0.73,
        )
        out = _output(buf)
        assert "\x1b" not in out

    def test_molecule_end_no_escapes(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_molecule_end("mol-aaa", "done", 528.0)
        out = _output(buf)
        assert "\x1b" not in out

    def test_inspector_result_no_escapes(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_inspector_result(
            VerificationFailed(errors=["pytest failed"], retry_count=1)
        )
        out = _output(buf)
        assert "\x1b" not in out

    def test_refinery_result_no_escapes(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_refinery_result(MergeConflict(error="diverged"))
        out = _output(buf)
        assert "\x1b" not in out


# ------------------------------------------------------------------
# Helper functions (unit tests)
# ------------------------------------------------------------------


class TestFormatTokensK:
    def test_thousands(self) -> None:
        assert _format_tokens_k(125000) == "125k"

    def test_exact_thousand(self) -> None:
        assert _format_tokens_k(1000) == "1k"

    def test_below_thousand(self) -> None:
        assert _format_tokens_k(999) == "999"

    def test_zero(self) -> None:
        assert _format_tokens_k(0) == "0"

    def test_large(self) -> None:
        assert _format_tokens_k(1500000) == "1500k"

    def test_truncates_not_rounds(self) -> None:
        assert _format_tokens_k(1999) == "1k"


class TestTokenLine:
    def test_format(self) -> None:
        usage = _make_token_usage()
        line = _token_line(usage)
        assert "in=125k" in line
        assert "out=18k" in line
        assert "cache=89k" in line
        assert "\u2014" in line  # em-dash
        assert "$0.42" in line

    def test_small_tokens(self) -> None:
        usage = _make_token_usage(
            input_tokens=500, output_tokens=100, cache_read_tokens=200
        )
        line = _token_line(usage)
        assert "in=500" in line
        assert "out=100" in line
        assert "cache=200" in line


class TestFormatDuration:
    def test_seconds_only(self) -> None:
        assert _format_duration(45.0) == "45s"

    def test_minutes_and_seconds(self) -> None:
        assert _format_duration(527.0) == "8m47s"

    def test_zero(self) -> None:
        assert _format_duration(0.0) == "0s"

    def test_exact_minute(self) -> None:
        assert _format_duration(60.0) == "1m00s"

    def test_large_duration(self) -> None:
        assert _format_duration(801.0) == "13m21s"


class TestElapsedStr:
    def test_zero(self) -> None:
        assert _elapsed_str(0.0) == "[0:00:00]"

    def test_under_minute(self) -> None:
        assert _elapsed_str(8.0) == "[0:00:08]"

    def test_minutes(self) -> None:
        assert _elapsed_str(528.0) == "[0:08:48]"

    def test_over_hour(self) -> None:
        assert _elapsed_str(3661.0) == "[1:01:01]"

    def test_zero_padded_seconds(self) -> None:
        assert _elapsed_str(61.0) == "[0:01:01]"


# ------------------------------------------------------------------
# Lifecycle event output
# ------------------------------------------------------------------


class TestOnBanner:
    def test_shows_banner_and_logs(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_banner(Path("/tmp/logs"))
        out = _output(buf)
        assert "Choo! Choo!" in out
        assert "/tmp/logs" in out
        assert "Loading compound" in out


class TestOnCompoundMoleculeLoaded:
    def test_shows_molecule_with_title(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_compound_molecule_loaded(0, "mol-aaa", "Set up auth")
        out = _output(buf)
        assert "o mol-aaa" in out
        assert "Set up auth" in out

    def test_shows_molecule_without_title(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_compound_molecule_loaded(0, "mol-aaa", "")
        out = _output(buf)
        assert "mol-aaa" in out

    def test_stores_title_for_summary(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_compound_molecule_loaded(0, "mol-aaa", "Set up auth")
        buf.truncate(0)
        buf.seek(0)
        fmt.on_compound_summary({"mol-aaa": "done"}, 60.0, _make_token_usage(), 0.10)
        out = _output(buf)
        assert "Set up auth" in out


class TestOnCompoundStart:
    def test_summary(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_compound_start(["mol-aaa", "mol-bbb"], 5, Path("/tmp/logs"))
        out = _output(buf)
        assert "2 molecules" in out
        assert "5 steps" in out

    def test_singular_molecule(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_compound_start(["mol-aaa"], 1, Path("/tmp/logs"))
        out = _output(buf)
        assert "1 molecule," in out
        assert "1 step " in out


class TestOnMoleculeStart:
    def test_output(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_molecule_start(0, 2, "mol-aaa", "Set up auth", 3)
        out = _output(buf)
        assert ">" in out
        assert "Molecule 1/2" in out
        assert "mol-aaa" in out
        assert "Set up auth" in out
        assert "3 steps" in out

    def test_singular_step(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_molecule_start(0, 1, "mol-aaa", "Title", 1)
        out = _output(buf)
        assert "1 step)" in out


class TestOnWorktreeCreated:
    def test_output(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_worktree_created(Path("worktrees/mol-aaa"), "choochoo/mol-aaa")
        out = _output(buf)
        assert "Worktree created" in out
        assert "worktrees/mol-aaa" in out
        assert "choochoo/mol-aaa" in out


class TestOnAgentStarted:
    def test_output(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_agent_started(48201, Path("/tmp/log.ndjson"))
        out = _output(buf)
        assert "Agent started" in out
        assert "48201" in out
        assert "/tmp/log.ndjson" in out


class TestOnTextEvent:
    def test_output(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_text_event("I'll start by examining the auth module...")
        out = _output(buf)
        assert "[text]" in out
        assert "examining the auth module" in out

    def test_quiet_suppresses(self) -> None:
        fmt, buf = _make_formatter(quiet_agent=True)
        fmt.on_text_event("Should not appear")
        out = _output(buf)
        assert out == ""

    def test_long_text_truncated(self) -> None:
        fmt, buf = _make_formatter()
        long_text = "x" * 200
        fmt.on_text_event(long_text)
        out = _output(buf)
        assert "..." in out


class TestOnThinkingEvent:
    def test_output(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_thinking_event("Let me think about this...")
        out = _output(buf)
        assert "[thinking]" in out
        assert "think about this" in out

    def test_quiet_suppresses(self) -> None:
        fmt, buf = _make_formatter(quiet_agent=True)
        fmt.on_thinking_event("Should not appear")
        out = _output(buf)
        assert out == ""


class TestOnToolUse:
    def test_output(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_tool_use("Read", "src/auth.py")
        out = _output(buf)
        assert "[tool]" in out
        assert "Read" in out
        assert "src/auth.py" in out

    def test_quiet_suppresses(self) -> None:
        fmt, buf = _make_formatter(quiet_agent=True)
        fmt.on_tool_use("Read", "src/auth.py")
        out = _output(buf)
        assert out == ""

    def test_empty_input(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_tool_use("Read", "")
        out = _output(buf)
        assert "Read" in out


class TestOnToolResult:
    def test_error_shown(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_tool_result("command failed", True)
        out = _output(buf)
        assert "[ERROR]" in out
        assert "command failed" in out

    def test_success_not_shown(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_tool_result("file contents", False)
        out = _output(buf)
        assert out == ""


class TestOnAgentExited:
    def test_output(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_agent_exited(527.0, 0, 3, 3, _make_token_usage())
        out = _output(buf)
        assert "Agent exited" in out
        assert "8m47s" in out
        assert "exit: 0" in out
        assert "3/3 steps closed" in out
        assert "in=125k" in out
        assert "out=18k" in out
        assert "$0.42" in out

    def test_none_exit_code(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_agent_exited(60.0, None, 1, 3, _make_token_usage())
        out = _output(buf)
        assert "exit: ?" in out


class TestOnAgentRetry:
    def test_output(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_agent_retry(2, 3, 48302, Path("/tmp/retry.ndjson"))
        out = _output(buf)
        assert "Agent retry" in out
        assert "retry 2/3" in out
        assert "48302" in out
        assert "/tmp/retry.ndjson" in out


class TestOnHandoff:
    def test_output(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_handoff(392.0, 2, 1, _make_token_usage())
        out = _output(buf)
        assert "Handoff" in out
        assert "6m32s" in out
        assert "2/3 steps closed" in out
        assert "1 remaining" in out
        assert "in=125k" in out


class TestOnInspectorResult:
    def test_passed(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_inspector_result(Passed())
        out = _output(buf)
        assert "Inspector" in out
        assert "PASSED" in out

    def test_verification_failed(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_inspector_result(
            VerificationFailed(errors=["pytest failed"], retry_count=1)
        )
        out = _output(buf)
        assert "FAILED" in out
        assert "pytest failed" in out

    def test_rejected(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_inspector_result(Rejected(retry_count=3))
        out = _output(buf)
        assert "Rejected" in out
        assert "3 retries" in out

    def test_vote_recorded(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_inspector_result(VoteRecorded(vote_count=1, threshold=3))
        out = _output(buf)
        assert "block vote" in out
        assert "1/3" in out
        assert "retrying" in out

    def test_vote_threshold_reached(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_inspector_result(VoteThresholdReached(vote_count=3))
        out = _output(buf)
        assert "block vote threshold" in out
        assert "stuck" in out


class TestOnBlockVote:
    def test_output(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_block_vote(2, 3)
        out = _output(buf)
        assert "Block vote 2/3" in out
        assert "retrying" in out


class TestOnRefineryResult:
    def test_merged(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_refinery_result(Merged(commit_sha="abc123"))
        out = _output(buf)
        assert "Refinery" in out
        assert "Merged" in out

    def test_merge_conflict(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_refinery_result(MergeConflict(error="branch diverged"))
        out = _output(buf)
        assert "Refinery" in out
        assert "merge failed" in out
        assert "branch diverged" in out

    def test_rebase_conflict(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_refinery_result(RebaseConflict(error="conflict in src/main.py"))
        out = _output(buf)
        assert "Refinery" in out
        assert "Rebase conflict" in out
        assert "changes overlap" in out
        assert "conflict in src/main.py" in out


class TestOnMoleculeClosed:
    def test_output(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_molecule_closed("mol-aaa", "merged")
        out = _output(buf)
        assert "Closed" in out
        assert "mol-aaa" in out
        assert "merged" in out


class TestOnWorktreeRemoved:
    def test_output(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_worktree_removed(Path("worktrees/mol-aaa"))
        out = _output(buf)
        assert "Worktree removed" in out
        assert "worktrees/mol-aaa" in out


class TestOnWorktreePreserved:
    def test_output(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_worktree_preserved(Path("worktrees/mol-aaa"))
        out = _output(buf)
        assert "WARNING" in out
        assert "Left worktree in place" in out
        assert "worktrees/mol-aaa" in out


class TestOnWorktreeCleanupFailed:
    def test_output(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_worktree_cleanup_failed(
            Path("worktrees/mol-aaa"), "choochoo/mol-aaa", "branch is checked out"
        )
        out = _output(buf)
        assert "WARNING" in out
        assert "Failed to remove worktree" in out
        assert "worktrees/mol-aaa" in out
        assert "choochoo/mol-aaa" in out
        assert "branch is checked out" in out


class TestOnMoleculeEnd:
    def test_success(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_molecule_end("mol-aaa", "done", 528.0)
        out = _output(buf)
        assert "OK" in out
        assert "mol-aaa" in out
        assert "8m48s" in out

    def test_failure(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_molecule_end("mol-aaa", "failed", 1520.0)
        out = _output(buf)
        assert "FAIL" in out
        assert "mol-aaa" in out
        assert "25m20s" in out


class TestOnCleanup:
    def test_output(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_cleanup(2)
        out = _output(buf)
        assert "Cleanup" in out
        assert "2 molecules" in out

    def test_singular(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_cleanup(1)
        out = _output(buf)
        assert "1 molecule" in out
        assert "molecules" not in out


class TestOnCompoundSummary:
    def test_all_done(self) -> None:
        fmt, buf = _make_formatter()
        # Pre-register titles.
        fmt.on_molecule_start(0, 2, "mol-aaa", "Set up auth", 3)
        fmt.on_molecule_start(1, 2, "mol-bbb", "Add login form", 2)
        buf.truncate(0)
        buf.seek(0)
        fmt.on_compound_summary(
            {"mol-aaa": "done", "mol-bbb": "done"},
            801.0,
            _make_token_usage(
                input_tokens=223000,
                output_tokens=30000,
                cache_read_tokens=161000,
                cost_usd=0.73,
            ),
            0.73,
        )
        out = _output(buf)
        assert "Summary" in out
        assert "[done]" in out
        assert "mol-aaa" in out
        assert "Set up auth" in out
        assert "mol-bbb" in out
        assert "2 done, 0 failed, 0 remaining" in out
        assert "in=223k" in out
        assert "out=30k" in out
        assert "cache=161k" in out
        assert "13m21s" in out
        assert "$0.73" in out
        assert "All molecules complete" in out

    def test_mixed_statuses(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_molecule_start(0, 2, "mol-aaa", "Set up auth", 3)
        fmt.on_molecule_start(1, 2, "mol-bbb", "Add login form", 2)
        buf.truncate(0)
        buf.seek(0)
        fmt.on_compound_summary(
            {"mol-aaa": "failed", "mol-bbb": "blocked"},
            1520.0,
            _make_token_usage(),
            1.66,
        )
        out = _output(buf)
        assert "[FAIL]" in out
        assert "[    ]" in out
        assert "0 done, 1 failed, 1 remaining" in out
        assert "Stopped (molecule failed)" in out

    def test_merge_conflict_status(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_compound_summary(
            {"mol-aaa": "merge_conflict"},
            528.0,
            _make_token_usage(),
            0.42,
        )
        out = _output(buf)
        assert "[FAIL]" in out
        assert "merge conflict" in out


# ------------------------------------------------------------------
# Quiet-agent flag
# ------------------------------------------------------------------


class TestQuietAgent:
    """--quiet-agent suppresses text/tool events but NOT lifecycle events."""

    def test_text_suppressed(self) -> None:
        fmt, buf = _make_formatter(quiet_agent=True)
        fmt.on_text_event("suppressed")
        assert _output(buf) == ""

    def test_thinking_suppressed(self) -> None:
        fmt, buf = _make_formatter(quiet_agent=True)
        fmt.on_thinking_event("suppressed")
        assert _output(buf) == ""

    def test_tool_use_suppressed(self) -> None:
        fmt, buf = _make_formatter(quiet_agent=True)
        fmt.on_tool_use("Read", "file.py")
        assert _output(buf) == ""

    def test_lifecycle_not_suppressed(self) -> None:
        fmt, buf = _make_formatter(quiet_agent=True)
        fmt.on_agent_started(123, Path("/tmp/log"))
        assert _output(buf) != ""

    def test_agent_exited_not_suppressed(self) -> None:
        fmt, buf = _make_formatter(quiet_agent=True)
        fmt.on_agent_exited(60.0, 0, 1, 1, _make_token_usage())
        assert _output(buf) != ""

    def test_banner_not_suppressed(self) -> None:
        fmt, buf = _make_formatter(quiet_agent=True)
        fmt.on_banner(Path("/tmp"))
        assert _output(buf) != ""

    def test_compound_molecule_loaded_not_suppressed(self) -> None:
        fmt, buf = _make_formatter(quiet_agent=True)
        fmt.on_compound_molecule_loaded(0, "mol-1", "Title")
        assert _output(buf) != ""

    def test_compound_start_not_suppressed(self) -> None:
        fmt, buf = _make_formatter(quiet_agent=True)
        fmt.on_compound_start(["mol-1"], 1, Path("/tmp"))
        assert _output(buf) != ""

    def test_cleanup_not_suppressed(self) -> None:
        fmt, buf = _make_formatter(quiet_agent=True)
        fmt.on_cleanup(1)
        assert _output(buf) != ""

    def test_summary_not_suppressed(self) -> None:
        fmt, buf = _make_formatter(quiet_agent=True)
        fmt.on_compound_summary({"mol-1": "done"}, 60.0, _make_token_usage(), 0.10)
        assert _output(buf) != ""

    def test_tool_result_error_not_suppressed(self) -> None:
        fmt, buf = _make_formatter(quiet_agent=True)
        fmt.on_tool_result("error!", True)
        assert _output(buf) != ""

    def test_tool_result_success_suppressed(self) -> None:
        fmt, buf = _make_formatter(quiet_agent=True)
        fmt.on_tool_result("ok", False)
        assert _output(buf) == ""


# ------------------------------------------------------------------
# Token display format consistency
# ------------------------------------------------------------------


class TestTokenDisplayFormat:
    """Verify token display uses k suffix and em-dash, same as Rich formatter."""

    def test_agent_exited_tokens(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_agent_exited(60.0, 0, 1, 1, _make_token_usage())
        out = _output(buf)
        assert "in=125k" in out
        assert "out=18k" in out
        assert "cache=89k" in out
        assert "\u2014" in out  # em-dash
        assert "$0.42" in out

    def test_handoff_tokens(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_handoff(60.0, 1, 1, _make_token_usage())
        out = _output(buf)
        assert "in=125k" in out
        assert "\u2014" in out
        assert "$0.42" in out

    def test_summary_tokens(self) -> None:
        fmt, buf = _make_formatter()
        fmt.on_compound_summary(
            {"mol-1": "done"},
            60.0,
            _make_token_usage(),
            0.42,
        )
        out = _output(buf)
        assert "in=125k" in out
        assert "out=18k" in out
        assert "cache=89k" in out
