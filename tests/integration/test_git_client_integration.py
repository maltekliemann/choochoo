"""Integration tests for GitClient against a real ``git`` binary.

Each test operates on a real git repository in a temp directory.
Requires ``git`` on PATH.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from choochoo.adapters.git import GitAdapter
from choochoo.adapters.git_client.client import GitClient
from choochoo.exceptions import GitClientError
from tests.integration.conftest import git, requires_git

pytestmark = [requires_git, pytest.mark.integration]


# ---------------------------------------------------------------------------
# _run
# ---------------------------------------------------------------------------


class TestRun:
    def test_returns_stdout_from_real_git(self, git_repo: Path) -> None:
        client = GitClient(cwd=git_repo)
        result = client._run("rev-parse", "--abbrev-ref", "HEAD")
        assert result.strip() == "main"

    def test_raises_on_invalid_command(self, git_repo: Path) -> None:
        client = GitClient(cwd=git_repo)
        with pytest.raises(GitClientError) as exc_info:
            client._run("not-a-real-command")
        assert exc_info.value.exit_code != 0


# ---------------------------------------------------------------------------
# get_current_branch
# ---------------------------------------------------------------------------


class TestGetCurrentBranch:
    def test_returns_main(self, git_repo: Path) -> None:
        client = GitClient(cwd=git_repo)
        assert client.get_current_branch() == "main"

    def test_returns_feature_branch(self, git_repo: Path) -> None:
        git(git_repo, "checkout", "-b", "feat-test")
        client = GitClient(cwd=git_repo)
        assert client.get_current_branch() == "feat-test"


# ---------------------------------------------------------------------------
# get_head_sha
# ---------------------------------------------------------------------------


class TestGetHeadSha:
    def test_returns_40_char_hex(self, git_repo: Path) -> None:
        client = GitClient(cwd=git_repo)
        sha = client.get_head_sha()
        assert len(sha) == 40
        assert all(c in "0123456789abcdef" for c in sha)


# ---------------------------------------------------------------------------
# create_worktree / remove_worktree / worktree_exists / list_worktrees
# ---------------------------------------------------------------------------


class TestWorktreeLifecycle:
    def test_worktree_exists_false_for_nonexistent(self, git_repo: Path) -> None:
        client = GitClient(cwd=git_repo)
        assert client.worktree_exists(Path("/nonexistent/path")) is False

    def test_list_worktrees_includes_main(self, git_repo: Path) -> None:
        client = GitClient(cwd=git_repo)
        worktrees = client.list_worktrees()
        # Main worktree should always be listed
        assert len(worktrees) >= 1
        assert str(git_repo) in worktrees

    def test_worktree_is_healthy_true(self, git_repo: Path) -> None:
        """A properly created worktree has a .git pointer file."""
        wt_path = git_repo / "worktrees" / "healthy-wt"
        git(git_repo, "worktree", "add", str(wt_path), "-b", "wt-branch")
        client = GitClient(cwd=git_repo)
        assert client.worktree_is_healthy(wt_path) is True

    def test_worktree_is_healthy_false_when_git_missing(self, git_repo: Path) -> None:
        """A worktree with .git deleted is unhealthy."""
        wt_path = git_repo / "worktrees" / "broken-wt"
        git(git_repo, "worktree", "add", str(wt_path), "-b", "broken-branch")
        (wt_path / ".git").unlink()
        client = GitClient(cwd=git_repo)
        assert client.worktree_is_healthy(wt_path) is False

    def test_worktree_prune_removes_stale_entry(self, git_repo: Path) -> None:
        """After deleting a worktree directory, prune removes git's tracking."""
        import shutil

        wt_path = git_repo / "worktrees" / "stale-wt"
        git(git_repo, "worktree", "add", str(wt_path), "-b", "stale-branch")
        client = GitClient(cwd=git_repo)
        assert client.worktree_exists(wt_path) is True

        # Delete directory manually (simulates force-kill corruption)
        shutil.rmtree(wt_path)
        # Git still tracks it
        assert client.worktree_exists(wt_path) is True

        # Prune cleans it up
        client.worktree_prune()
        assert client.worktree_exists(wt_path) is False


# ---------------------------------------------------------------------------
# force_remove_worktree (GitAdapter)
# ---------------------------------------------------------------------------


class TestForceRemoveWorktree:
    def test_removes_corrupted_worktree(self, git_repo: Path) -> None:
        """force_remove_worktree cleans up a worktree with missing .git."""
        wt_path = git_repo / "worktrees" / "corrupt-wt"
        git(git_repo, "worktree", "add", str(wt_path), "-b", "corrupt-branch")
        # Corrupt it by deleting .git
        (wt_path / ".git").unlink()

        client = GitClient(cwd=git_repo)
        adapter = GitAdapter(client)
        adapter.force_remove_worktree(wt_path)

        # Directory should be gone
        assert not wt_path.exists()
        # Git should no longer track it
        assert client.worktree_exists(wt_path) is False

    def test_removes_healthy_worktree(self, git_repo: Path) -> None:
        """force_remove_worktree also works on healthy worktrees."""
        wt_path = git_repo / "worktrees" / "healthy-force-wt"
        git(git_repo, "worktree", "add", str(wt_path), "-b", "healthy-force-branch")

        client = GitClient(cwd=git_repo)
        adapter = GitAdapter(client)
        adapter.force_remove_worktree(wt_path)

        assert not wt_path.exists()
        assert client.worktree_exists(wt_path) is False

    def test_noop_on_nonexistent_path(self, git_repo: Path) -> None:
        """force_remove_worktree is safe to call on a path that doesn't exist."""
        client = GitClient(cwd=git_repo)
        adapter = GitAdapter(client)
        adapter.force_remove_worktree(git_repo / "worktrees" / "does-not-exist")


# ---------------------------------------------------------------------------
# list_branches / delete_branch
# ---------------------------------------------------------------------------


class TestBranches:
    def test_list_branches_main(self, git_repo: Path) -> None:
        client = GitClient(cwd=git_repo)
        branches = client.list_branches("main")
        assert "main" in branches

    def test_list_branches_pattern(self, git_repo: Path) -> None:
        git(git_repo, "branch", "feat-a")
        git(git_repo, "branch", "feat-b")
        client = GitClient(cwd=git_repo)
        branches = client.list_branches("feat-*")
        assert "feat-a" in branches
        assert "feat-b" in branches
        assert "main" not in branches

    def test_list_branches_no_match(self, git_repo: Path) -> None:
        client = GitClient(cwd=git_repo)
        branches = client.list_branches("nonexistent-*")
        assert branches == []

    def test_delete_branch(self, git_repo: Path) -> None:
        git(git_repo, "branch", "feat-del")
        client = GitClient(cwd=git_repo)

        client.delete_branch("feat-del")

        branches = client.list_branches("feat-del")
        assert "feat-del" not in branches

    def test_delete_nonexistent_branch_raises(self, git_repo: Path) -> None:
        client = GitClient(cwd=git_repo)
        with pytest.raises(GitClientError):
            client.delete_branch("nonexistent-branch")


# ---------------------------------------------------------------------------
# merge_ff_only
# ---------------------------------------------------------------------------


class TestMergeFFOnly:
    def test_ff_merge_succeeds(self, git_repo: Path) -> None:
        # Create a branch with a commit, then merge it from main
        git(git_repo, "checkout", "-b", "feat-ff")
        (git_repo / "new-file.txt").write_text("content\n")
        git(git_repo, "add", "new-file.txt")
        git(git_repo, "commit", "-m", "feat commit")
        git(git_repo, "checkout", "main")

        client = GitClient(cwd=git_repo)
        client.merge_ff_only("feat-ff")

        # Verify the file exists on main now
        assert (git_repo / "new-file.txt").exists()

    def test_non_ff_merge_raises(self, git_repo: Path) -> None:
        # Create divergent branches
        git(git_repo, "checkout", "-b", "feat-diverge")
        (git_repo / "feat-file.txt").write_text("feat\n")
        git(git_repo, "add", "feat-file.txt")
        git(git_repo, "commit", "-m", "feat commit")
        git(git_repo, "checkout", "main")
        (git_repo / "main-file.txt").write_text("main\n")
        git(git_repo, "add", "main-file.txt")
        git(git_repo, "commit", "-m", "main commit")

        client = GitClient(cwd=git_repo)
        with pytest.raises(GitClientError):
            client.merge_ff_only("feat-diverge")


# ---------------------------------------------------------------------------
# cwd forwarding
# ---------------------------------------------------------------------------


class TestCwdForwarding:
    def test_cwd_is_used(self, git_repo: Path) -> None:
        client = GitClient(cwd=git_repo)
        branch = client.get_current_branch()
        assert branch == "main"

    def test_default_cwd_uses_current_dir(
        self, git_repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(git_repo)
        client = GitClient()
        branch = client.get_current_branch()
        assert branch == "main"
