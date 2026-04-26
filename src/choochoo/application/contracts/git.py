"""GitProtocol — contract for the Git adapter.

Defines the interface the application layer uses to interact with Git
worktrees and branches.  Adapters implement this protocol via structural
subtyping (no explicit inheritance required).
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable


@runtime_checkable
class GitProtocol(Protocol):
    """Contract for all runner-relevant Git operations."""

    def merge_ff_only(self, branch: str) -> None:
        """Fast-forward merge *branch* into the current branch.

        Maps to ``git merge --ff-only <branch>``.
        """
        ...

    def delete_branch(self, branch: str) -> None:
        """Delete *branch*.

        Maps to ``git branch -d <branch>``.
        """
        ...

    def list_worktrees(self) -> list[str]:
        """Return the list of active worktree paths.

        Maps to ``git worktree list``.
        """
        ...

    def list_branches(self, pattern: str) -> list[str]:
        """Return branch names matching *pattern*.

        Maps to ``git branch --list <pattern>``.
        """
        ...

    def get_current_branch(self) -> str:
        """Return the name of the currently checked-out branch.

        Maps to ``git branch --show-current``.
        """
        ...

    def worktree_exists(self, path: Path) -> bool:
        """Return ``True`` if a worktree exists at *path*."""
        ...

    def worktree_is_healthy(self, path: Path) -> bool:
        """Return ``True`` if the worktree at *path* is functional.

        A healthy worktree has a ``.git`` pointer file in its root.
        Force-killed sessions can leave corrupted worktrees where the
        directory exists in git's worktree list but the filesystem
        state is broken.
        """
        ...

    def prune_worktrees(self) -> None:
        """Remove stale worktree entries whose directories no longer exist.

        Maps to ``git worktree prune``.
        """
        ...

    def force_remove_worktree(self, path: Path) -> None:
        """Remove a corrupted worktree by deleting its directory and pruning.

        Used when the normal removal path (``bd worktree remove``) fails
        because the worktree's ``.git`` pointer is missing.
        """
        ...

    def try_trivial_rebase(self, branch: str, worktree_path: Path) -> None:
        """Rebase *branch* onto the current branch if trivial.

        Runs the rebase from inside the worktree (where *branch* is
        checked out).  If the rebase hits conflicts, abort and raise
        ``RebaseConflictError``.  On success, *branch* is updated
        in-place so a subsequent ``merge --ff-only`` is guaranteed
        to succeed.
        """
        ...

    def get_head_sha(self) -> str:
        """Return the full SHA of the current HEAD commit.

        Maps to ``git rev-parse HEAD``.
        """
        ...
