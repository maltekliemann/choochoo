"""Tests for the GitClient — synchronous wrapper around the ``git`` CLI.

All tests use ``unittest.mock`` to patch ``subprocess.run``.  No real
``git`` binary or fake-script helpers are required.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from choochoo.adapters.git_client.client import GitClient
from choochoo.exceptions import GitClientError

# ------------------------------------------------------------------
# GitClientError
# ------------------------------------------------------------------


class TestGitClientError:
    def test_inherits_adapter_error(self) -> None:
        from choochoo.exceptions import AdapterError

        assert issubclass(GitClientError, AdapterError)

    def test_attributes(self) -> None:
        err = GitClientError(command="worktree", exit_code=1, stderr="not found")
        assert err.command == "worktree"
        assert err.exit_code == 1
        assert err.stderr == "not found"

    def test_message_contains_details(self) -> None:
        err = GitClientError(command="merge", exit_code=2, stderr="conflict")
        msg = str(err)
        assert "merge" in msg
        assert "2" in msg
        assert "conflict" in msg

    def test_default_stderr_is_empty(self) -> None:
        err = GitClientError(command="test", exit_code=1)
        assert err.stderr == ""

    def test_is_choochoo_error(self) -> None:
        from choochoo.exceptions import ChooChooError

        err = GitClientError(command="test", exit_code=1)
        assert isinstance(err, ChooChooError)


# ------------------------------------------------------------------
# Mock-based tests — verify subprocess.run call arguments
# ------------------------------------------------------------------


class TestMockSubprocessCalls:
    """Verify GitClient passes correct arguments to subprocess.run."""

    def _make_mock_result(
        self, stdout: str = "", stderr: str = "", returncode: int = 0
    ) -> MagicMock:
        mock = MagicMock(spec=subprocess.CompletedProcess)
        mock.stdout = stdout.encode()
        mock.stderr = stderr.encode()
        mock.returncode = returncode
        return mock

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_merge_ff_only_args(self, mock_run: MagicMock) -> None:
        mock_run.return_value = self._make_mock_result()
        client = GitClient()

        client.merge_ff_only("feat-1")

        mock_run.assert_called_once()
        args = mock_run.call_args
        assert args[0][0] == ["git", "merge", "--ff-only", "feat-1"]

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_delete_branch_args(self, mock_run: MagicMock) -> None:
        mock_run.return_value = self._make_mock_result()
        client = GitClient()

        client.delete_branch("feat-1")

        mock_run.assert_called_once()
        args = mock_run.call_args
        assert args[0][0] == ["git", "branch", "-d", "feat-1"]

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_list_worktrees_args(self, mock_run: MagicMock) -> None:
        mock_run.return_value = self._make_mock_result()
        client = GitClient()

        client.list_worktrees()

        mock_run.assert_called_once()
        args = mock_run.call_args
        assert args[0][0] == ["git", "worktree", "list", "--porcelain"]

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_list_branches_args(self, mock_run: MagicMock) -> None:
        mock_run.return_value = self._make_mock_result()
        client = GitClient()

        client.list_branches("feat-*")

        mock_run.assert_called_once()
        args = mock_run.call_args
        assert args[0][0] == ["git", "branch", "--list", "feat-*"]

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_get_current_branch_args(self, mock_run: MagicMock) -> None:
        mock_run.return_value = self._make_mock_result(stdout="main\n")
        client = GitClient()

        client.get_current_branch()

        mock_run.assert_called_once()
        args = mock_run.call_args
        assert args[0][0] == ["git", "rev-parse", "--abbrev-ref", "HEAD"]

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_custom_git_path(self, mock_run: MagicMock) -> None:
        mock_run.return_value = self._make_mock_result(stdout="main\n")
        client = GitClient(git_path="/usr/local/bin/git")

        client.get_current_branch()

        args = mock_run.call_args
        assert args[0][0][0] == "/usr/local/bin/git"

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_cwd_forwarded(self, mock_run: MagicMock) -> None:
        mock_run.return_value = self._make_mock_result(stdout="main\n")
        client = GitClient(cwd=Path("/some/dir"))

        client.get_current_branch()

        args = mock_run.call_args
        assert args[1]["cwd"] == Path("/some/dir")

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_cwd_none_by_default(self, mock_run: MagicMock) -> None:
        mock_run.return_value = self._make_mock_result(stdout="main\n")
        client = GitClient()

        client.get_current_branch()

        args = mock_run.call_args
        assert args[1]["cwd"] is None

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_nonzero_exit_raises_git_client_error(self, mock_run: MagicMock) -> None:
        mock_run.return_value = self._make_mock_result(
            returncode=128, stderr="fatal: not a git repository"
        )
        client = GitClient()

        with pytest.raises(GitClientError) as exc_info:
            client.get_current_branch()
        assert exc_info.value.exit_code == 128
        assert "not a git repository" in exc_info.value.stderr

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_command_extracted_from_first_arg(self, mock_run: MagicMock) -> None:
        mock_run.return_value = self._make_mock_result(returncode=1, stderr="error")
        client = GitClient()

        with pytest.raises(GitClientError) as exc_info:
            client.merge_ff_only("branch")
        assert exc_info.value.command == "merge"

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_merge_conflict_stderr_preserved(self, mock_run: MagicMock) -> None:
        mock_run.return_value = self._make_mock_result(
            returncode=1,
            stderr="fatal: Not possible to fast-forward, aborting.",
        )
        client = GitClient()

        with pytest.raises(GitClientError) as exc_info:
            client.merge_ff_only("feat-1")
        assert "Not possible to fast-forward" in exc_info.value.stderr

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_get_head_sha_args(self, mock_run: MagicMock) -> None:
        mock_run.return_value = self._make_mock_result(stdout="abc123def456789\n")
        client = GitClient()

        result = client.get_head_sha()

        mock_run.assert_called_once()
        args = mock_run.call_args
        assert args[0][0] == ["git", "rev-parse", "HEAD"]
        assert result == "abc123def456789"

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_worktree_exists_true_via_mock(self, mock_run: MagicMock) -> None:
        porcelain = (
            "worktree /repo\nHEAD a\nbranch refs/heads/main\n\n"
            "worktree /tmp/wt\nHEAD b\nbranch refs/heads/feat\n\n"
        )
        mock_run.return_value = self._make_mock_result(stdout=porcelain)
        client = GitClient()

        assert client.worktree_exists(Path("/tmp/wt")) is True

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_worktree_exists_false_via_mock(self, mock_run: MagicMock) -> None:
        porcelain = "worktree /repo\nHEAD a\nbranch refs/heads/main\n\n"
        mock_run.return_value = self._make_mock_result(stdout=porcelain)
        client = GitClient()

        assert client.worktree_exists(Path("/tmp/nonexistent")) is False

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_stdout_and_stderr_captured(self, mock_run: MagicMock) -> None:
        mock_run.return_value = self._make_mock_result(stdout="output\n")
        client = GitClient()

        client._run("status")

        args = mock_run.call_args
        assert args[1]["stdout"] == subprocess.PIPE
        assert args[1]["stderr"] == subprocess.PIPE


# ------------------------------------------------------------------
# Parsing edge cases — mock-based
# ------------------------------------------------------------------


class TestParsingEdgeCases:
    """Mock-based tests for output parsing logic in list_worktrees,
    list_branches, get_current_branch, and _run."""

    def _make_mock_result(
        self, stdout: str = "", stderr: str = "", returncode: int = 0
    ) -> MagicMock:
        mock = MagicMock(spec=subprocess.CompletedProcess)
        mock.stdout = stdout.encode()
        mock.stderr = stderr.encode()
        mock.returncode = returncode
        return mock

    # -- list_worktrees porcelain parsing --

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_list_worktrees_single_worktree(self, mock_run: MagicMock) -> None:
        """A repo with only the main worktree returns a single path."""
        porcelain = "worktree /home/user/repo\nHEAD abc123\nbranch refs/heads/main\n\n"
        mock_run.return_value = self._make_mock_result(stdout=porcelain)
        client = GitClient()

        result = client.list_worktrees()
        assert result == ["/home/user/repo"]

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_list_worktrees_bare_worktree(self, mock_run: MagicMock) -> None:
        """Porcelain output for bare repo; paths parsed correctly."""
        porcelain = (
            "worktree /home/user/repo.git\n"
            "HEAD abc123\n"
            "bare\n"
            "\n"
            "worktree /home/user/wt-1\n"
            "HEAD def456\n"
            "branch refs/heads/feat-1\n"
            "\n"
        )
        mock_run.return_value = self._make_mock_result(stdout=porcelain)
        client = GitClient()

        result = client.list_worktrees()
        assert result == ["/home/user/repo.git", "/home/user/wt-1"]

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_list_worktrees_detached_worktree(self, mock_run: MagicMock) -> None:
        """Porcelain output for detached worktree includes 'detached' line."""
        porcelain = (
            "worktree /home/user/repo\n"
            "HEAD abc123\n"
            "branch refs/heads/main\n"
            "\n"
            "worktree /home/user/wt-detached\n"
            "HEAD 789012\n"
            "detached\n"
            "\n"
        )
        mock_run.return_value = self._make_mock_result(stdout=porcelain)
        client = GitClient()

        result = client.list_worktrees()
        assert result == ["/home/user/repo", "/home/user/wt-detached"]

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_list_worktrees_multiple(self, mock_run: MagicMock) -> None:
        """Three worktrees are all parsed correctly."""
        porcelain = (
            "worktree /repo\nHEAD a\nbranch refs/heads/main\n\n"
            "worktree /wt-1\nHEAD b\nbranch refs/heads/feat-1\n\n"
            "worktree /wt-2\nHEAD c\nbranch refs/heads/feat-2\n\n"
        )
        mock_run.return_value = self._make_mock_result(stdout=porcelain)
        client = GitClient()

        result = client.list_worktrees()
        assert result == ["/repo", "/wt-1", "/wt-2"]

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_list_worktrees_path_with_spaces(self, mock_run: MagicMock) -> None:
        """Worktree paths containing spaces are preserved correctly."""
        porcelain = (
            "worktree /home/user/my repo\nHEAD abc123\nbranch refs/heads/main\n\n"
        )
        mock_run.return_value = self._make_mock_result(stdout=porcelain)
        client = GitClient()

        result = client.list_worktrees()
        assert result == ["/home/user/my repo"]

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_list_worktrees_ignores_non_worktree_lines(
        self, mock_run: MagicMock
    ) -> None:
        """Lines that don't start with 'worktree ' are skipped."""
        porcelain = (
            "worktree /repo\n"
            "HEAD abc123\n"
            "branch refs/heads/main\n"
            "prunable gitdir file points to non-existent location\n"
            "\n"
        )
        mock_run.return_value = self._make_mock_result(stdout=porcelain)
        client = GitClient()

        result = client.list_worktrees()
        assert result == ["/repo"]

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_list_worktrees_empty_output(self, mock_run: MagicMock) -> None:
        """Empty output returns an empty list."""
        mock_run.return_value = self._make_mock_result(stdout="")
        client = GitClient()

        result = client.list_worktrees()
        assert result == []

    # -- list_branches parsing --

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_list_branches_single_current_branch(self, mock_run: MagicMock) -> None:
        """Only the current branch (marked with *) is returned."""
        mock_run.return_value = self._make_mock_result(stdout="* main\n")
        client = GitClient()

        result = client.list_branches("main")
        assert result == ["main"]

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_list_branches_with_slashes(self, mock_run: MagicMock) -> None:
        """Branch names containing slashes are handled correctly."""
        mock_run.return_value = self._make_mock_result(
            stdout="  feature/auth\n  feature/payments\n"
        )
        client = GitClient()

        result = client.list_branches("feature/*")
        assert result == ["feature/auth", "feature/payments"]

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_list_branches_empty_lines_filtered(self, mock_run: MagicMock) -> None:
        """Empty lines in git branch output are filtered out."""
        mock_run.return_value = self._make_mock_result(
            stdout="  feat-1\n\n  feat-2\n\n"
        )
        client = GitClient()

        result = client.list_branches("feat-*")
        assert result == ["feat-1", "feat-2"]

    # -- get_current_branch parsing --

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_get_current_branch_strips_whitespace(self, mock_run: MagicMock) -> None:
        """Leading and trailing whitespace is stripped from branch name."""
        mock_run.return_value = self._make_mock_result(stdout="  feat-1  \n")
        client = GitClient()

        result = client.get_current_branch()
        assert result == "feat-1"

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_get_current_branch_detached_head_returns_head(
        self, mock_run: MagicMock
    ) -> None:
        """When detached, git rev-parse --abbrev-ref HEAD returns 'HEAD'."""
        mock_run.return_value = self._make_mock_result(stdout="  HEAD  \n")
        client = GitClient()

        result = client.get_current_branch()
        assert result == "HEAD"

    # -- _run edge case --

    @patch("choochoo.adapters.git_client.client.subprocess.run")
    def test_run_empty_args_defaults_command_to_git(self, mock_run: MagicMock) -> None:
        """When _run is called with no args, command defaults to 'git' in error."""
        mock_run.return_value = self._make_mock_result(
            returncode=1, stderr="no subcommand"
        )
        client = GitClient()

        with pytest.raises(GitClientError) as exc_info:
            client._run()
        assert exc_info.value.command == "git"
