"""Tests for GitAdapter — application-facing wrapper around GitClient.

Verifies that GitAdapter:
- delegates to GitClient (via mocked GitClient)
- converts GitClientError to WorktreeError
- converts merge failures to MergeConflictError (case-insensitive)
- satisfies GitProtocol via structural subtyping
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, create_autospec

import pytest

from choochoo.adapters.git import GitAdapter
from choochoo.adapters.git_client import GitClient
from choochoo.application.contracts.git import GitProtocol
from choochoo.exceptions import (
    GitClientError,
    MergeConflictError,
    RebaseConflictError,
    WorktreeError,
)

# ------------------------------------------------------------------
# Protocol conformance
# ------------------------------------------------------------------


class TestProtocolConformance:
    def test_is_instance_of_git_protocol(self) -> None:
        adapter = GitAdapter(GitClient(git_path="/nonexistent/git"))
        assert isinstance(adapter, GitProtocol)


# ------------------------------------------------------------------
# Mock-based tests — GitAdapter with mocked GitClient
# ------------------------------------------------------------------


class TestMockGitClient:
    """Test GitAdapter by mocking GitClient to verify delegation and error mapping."""

    def _make_mock_adapter(self) -> tuple[GitAdapter, MagicMock]:
        mock_client = create_autospec(GitClient, instance=True)
        adapter = GitAdapter(mock_client)
        return adapter, mock_client

    def test_merge_ff_only_delegates(self) -> None:
        adapter, mock_client = self._make_mock_adapter()

        adapter.merge_ff_only("feat-1")

        mock_client.merge_ff_only.assert_called_once_with("feat-1")

    def test_delete_branch_delegates(self) -> None:
        adapter, mock_client = self._make_mock_adapter()

        adapter.delete_branch("feat-1")

        mock_client.delete_branch.assert_called_once_with("feat-1")

    def test_list_worktrees_delegates(self) -> None:
        adapter, mock_client = self._make_mock_adapter()
        mock_client.list_worktrees.return_value = ["/repo", "/wt-1"]

        result = adapter.list_worktrees()

        mock_client.list_worktrees.assert_called_once()
        assert result == ["/repo", "/wt-1"]

    def test_list_branches_delegates(self) -> None:
        adapter, mock_client = self._make_mock_adapter()
        mock_client.list_branches.return_value = ["feat-1", "feat-2"]

        result = adapter.list_branches("feat-*")

        mock_client.list_branches.assert_called_once_with("feat-*")
        assert result == ["feat-1", "feat-2"]

    def test_get_current_branch_delegates(self) -> None:
        adapter, mock_client = self._make_mock_adapter()
        mock_client.get_current_branch.return_value = "main"

        result = adapter.get_current_branch()

        mock_client.get_current_branch.assert_called_once()
        assert result == "main"

    def test_worktree_exists_delegates(self) -> None:
        adapter, mock_client = self._make_mock_adapter()
        mock_client.worktree_exists.return_value = True

        result = adapter.worktree_exists(Path("/tmp/wt"))

        mock_client.worktree_exists.assert_called_once_with(Path("/tmp/wt"))
        assert result is True

    def test_worktree_exists_returns_false(self) -> None:
        adapter, mock_client = self._make_mock_adapter()
        mock_client.worktree_exists.return_value = False

        result = adapter.worktree_exists(Path("/tmp/nonexistent"))

        assert result is False

    def test_merge_ff_only_raises_merge_conflict_on_ff_failure(self) -> None:
        adapter, mock_client = self._make_mock_adapter()
        mock_client.merge_ff_only.side_effect = GitClientError(
            command="merge",
            exit_code=1,
            stderr="fatal: Not possible to fast-forward, aborting.",
        )

        with pytest.raises(MergeConflictError):
            adapter.merge_ff_only("feat-1")

    def test_merge_ff_only_raises_worktree_error_on_other_failure(self) -> None:
        adapter, mock_client = self._make_mock_adapter()
        mock_client.merge_ff_only.side_effect = GitClientError(
            command="merge",
            exit_code=1,
            stderr="fatal: some other error",
        )

        with pytest.raises(WorktreeError):
            adapter.merge_ff_only("feat-1")

    def test_delete_branch_maps_error(self) -> None:
        adapter, mock_client = self._make_mock_adapter()
        mock_client.delete_branch.side_effect = GitClientError(
            command="branch", exit_code=1, stderr="not fully merged"
        )

        with pytest.raises(WorktreeError):
            adapter.delete_branch("feat-1")

    def test_list_worktrees_maps_error(self) -> None:
        adapter, mock_client = self._make_mock_adapter()
        mock_client.list_worktrees.side_effect = GitClientError(
            command="worktree", exit_code=1, stderr="error"
        )

        with pytest.raises(WorktreeError):
            adapter.list_worktrees()

    def test_list_branches_maps_error(self) -> None:
        adapter, mock_client = self._make_mock_adapter()
        mock_client.list_branches.side_effect = GitClientError(
            command="branch", exit_code=1, stderr="error"
        )

        with pytest.raises(WorktreeError):
            adapter.list_branches("feat-*")

    def test_get_current_branch_maps_error(self) -> None:
        adapter, mock_client = self._make_mock_adapter()
        mock_client.get_current_branch.side_effect = GitClientError(
            command="rev-parse", exit_code=128, stderr="fatal: not a git repository"
        )

        with pytest.raises(WorktreeError):
            adapter.get_current_branch()

    def test_get_current_branch_detached_head_error(self) -> None:
        """When git rev-parse fails on detached HEAD, adapter raises WorktreeError."""
        adapter, mock_client = self._make_mock_adapter()
        mock_client.get_current_branch.side_effect = GitClientError(
            command="rev-parse",
            exit_code=128,
            stderr="fatal: ambiguous argument 'HEAD'",
        )

        with pytest.raises(WorktreeError) as exc_info:
            adapter.get_current_branch()
        assert isinstance(exc_info.value.__cause__, GitClientError)

    def test_worktree_exists_maps_error(self) -> None:
        adapter, mock_client = self._make_mock_adapter()
        mock_client.worktree_exists.side_effect = GitClientError(
            command="worktree", exit_code=1, stderr="error"
        )

        with pytest.raises(WorktreeError):
            adapter.worktree_exists(Path("/tmp/wt"))

    def test_merge_conflict_error_is_not_worktree_error(self) -> None:
        """MergeConflictError must not be caught by WorktreeError handlers."""
        adapter, mock_client = self._make_mock_adapter()
        mock_client.merge_ff_only.side_effect = GitClientError(
            command="merge",
            exit_code=1,
            stderr="fatal: Not possible to fast-forward, aborting.",
        )

        with pytest.raises(MergeConflictError) as exc_info:
            adapter.merge_ff_only("feat-1")
        assert not isinstance(exc_info.value, WorktreeError)

    def test_get_head_sha_delegates(self) -> None:
        adapter, mock_client = self._make_mock_adapter()
        mock_client.get_head_sha.return_value = "abc123def456"

        result = adapter.get_head_sha()

        mock_client.get_head_sha.assert_called_once()
        assert result == "abc123def456"

    def test_get_head_sha_maps_error(self) -> None:
        adapter, mock_client = self._make_mock_adapter()
        mock_client.get_head_sha.side_effect = GitClientError(
            command="rev-parse", exit_code=128, stderr="fatal: not a git repo"
        )

        with pytest.raises(WorktreeError) as exc_info:
            adapter.get_head_sha()
        assert isinstance(exc_info.value.__cause__, GitClientError)


# ------------------------------------------------------------------
# merge_ff_only — case-insensitive merge conflict detection
# ------------------------------------------------------------------


class TestMergeConflictCaseInsensitive:
    """Verify that merge conflict detection is case-insensitive."""

    def test_lowercase_not_possible(self) -> None:
        mock_client = create_autospec(GitClient, instance=True)
        mock_client.merge_ff_only.side_effect = GitClientError(
            command="merge",
            exit_code=1,
            stderr="fatal: not possible to fast-forward, aborting.",
        )
        adapter = GitAdapter(mock_client)

        with pytest.raises(MergeConflictError):
            adapter.merge_ff_only("feat-1")

    def test_uppercase_not_possible(self) -> None:
        mock_client = create_autospec(GitClient, instance=True)
        mock_client.merge_ff_only.side_effect = GitClientError(
            command="merge",
            exit_code=1,
            stderr="fatal: NOT POSSIBLE TO FAST-FORWARD, aborting.",
        )
        adapter = GitAdapter(mock_client)

        with pytest.raises(MergeConflictError):
            adapter.merge_ff_only("feat-1")

    def test_mixed_case_not_possible(self) -> None:
        mock_client = create_autospec(GitClient, instance=True)
        mock_client.merge_ff_only.side_effect = GitClientError(
            command="merge",
            exit_code=1,
            stderr="Not Possible To Fast-Forward",
        )
        adapter = GitAdapter(mock_client)

        with pytest.raises(MergeConflictError):
            adapter.merge_ff_only("feat-1")

    def test_unrelated_error_not_detected_as_merge_conflict(self) -> None:
        """Errors without the fast-forward phrase raise WorktreeError."""
        mock_client = create_autospec(GitClient, instance=True)
        mock_client.merge_ff_only.side_effect = GitClientError(
            command="merge",
            exit_code=1,
            stderr="fatal: repository not found",
        )
        adapter = GitAdapter(mock_client)

        with pytest.raises(WorktreeError) as exc_info:
            adapter.merge_ff_only("feat-1")
        assert not isinstance(exc_info.value, MergeConflictError)


# ------------------------------------------------------------------
# try_trivial_rebase
# ------------------------------------------------------------------


class TestTryTrivialRebase:
    """Test GitAdapter.try_trivial_rebase delegation and error mapping."""

    _WT = Path("/tmp/worktrees/mol-1")

    def _make_mock_adapter(self) -> tuple[GitAdapter, MagicMock]:
        mock_client = create_autospec(GitClient, instance=True)
        mock_client.get_current_branch.return_value = "feature-branch"
        adapter = GitAdapter(mock_client)
        return adapter, mock_client

    def test_delegates_rebase(self) -> None:
        adapter, mock_client = self._make_mock_adapter()

        adapter.try_trivial_rebase("choochoo/mol-1", self._WT)

        mock_client.get_current_branch.assert_called_once()
        mock_client.rebase.assert_called_once_with("feature-branch", cwd=self._WT)

    def test_raises_rebase_conflict_on_conflict(self) -> None:
        adapter, mock_client = self._make_mock_adapter()
        mock_client.rebase.side_effect = GitClientError(
            command="rebase",
            exit_code=1,
            stderr="CONFLICT (content): Merge conflict in src/main.py",
        )

        with pytest.raises(RebaseConflictError):
            adapter.try_trivial_rebase("choochoo/mol-1", self._WT)

        mock_client.rebase_abort.assert_called_once_with(cwd=self._WT)

    def test_raises_rebase_conflict_on_could_not_apply(self) -> None:
        adapter, mock_client = self._make_mock_adapter()
        mock_client.rebase.side_effect = GitClientError(
            command="rebase",
            exit_code=1,
            stderr="error: could not apply abc123... some commit",
        )

        with pytest.raises(RebaseConflictError):
            adapter.try_trivial_rebase("choochoo/mol-1", self._WT)

    def test_raises_worktree_error_on_other_failure(self) -> None:
        adapter, mock_client = self._make_mock_adapter()
        mock_client.rebase.side_effect = GitClientError(
            command="rebase",
            exit_code=128,
            stderr="fatal: no such branch",
        )

        with pytest.raises(WorktreeError):
            adapter.try_trivial_rebase("choochoo/mol-1", self._WT)

    def test_abort_called_on_other_failure(self) -> None:
        adapter, mock_client = self._make_mock_adapter()
        mock_client.rebase.side_effect = GitClientError(
            command="rebase",
            exit_code=128,
            stderr="fatal: no such branch",
        )

        with pytest.raises(WorktreeError):
            adapter.try_trivial_rebase("choochoo/mol-1", self._WT)

        mock_client.rebase_abort.assert_called_once_with(cwd=self._WT)

    def test_abort_failure_is_swallowed(self) -> None:
        """If rebase_abort also fails, the original error is still raised."""
        adapter, mock_client = self._make_mock_adapter()
        mock_client.rebase.side_effect = GitClientError(
            command="rebase",
            exit_code=1,
            stderr="CONFLICT (content): Merge conflict in src/main.py",
        )
        mock_client.rebase_abort.side_effect = GitClientError(
            command="rebase", exit_code=128, stderr="No rebase in progress"
        )

        with pytest.raises(RebaseConflictError):
            adapter.try_trivial_rebase("choochoo/mol-1", self._WT)
