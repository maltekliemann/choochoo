"""GitAdapter — application-facing adapter wrapping GitClient.

Implements :class:`GitProtocol` by delegating to :class:`GitClient` and
converting low-level :class:`GitClientError` into application-level
:class:`WorktreeError` or :class:`MergeConflictError`.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from choochoo.adapters.git_client import GitClient
from choochoo.exceptions import (
    GitClientError,
    MergeConflictError,
    RebaseConflictError,
    WorktreeError,
)

logger = logging.getLogger(__name__)


class GitAdapter:
    """Application-facing adapter for Git operations.

    Wraps a :class:`GitClient` instance, catches :class:`GitClientError`,
    and re-raises as :class:`WorktreeError` or :class:`MergeConflictError`.

    Parameters
    ----------
    client:
        The low-level ``GitClient`` to delegate to.
    """

    def __init__(self, client: GitClient) -> None:
        self._client = client

    def merge_ff_only(self, branch: str) -> None:
        """Fast-forward merge *branch* into the current branch.

        Raises :class:`MergeConflictError` if the merge cannot be
        fast-forwarded, :class:`WorktreeError` for other failures.
        """
        logger.debug("merge_ff_only: branch=%s", branch)
        try:
            self._client.merge_ff_only(branch)
        except GitClientError as exc:
            if "not possible to fast-forward" in exc.stderr.lower():
                logger.debug("Merge conflict: %s", exc)
                raise MergeConflictError(str(exc)) from exc
            raise WorktreeError(str(exc)) from exc

    def delete_branch(self, branch: str) -> None:
        """Delete *branch*."""
        try:
            self._client.delete_branch(branch)
        except GitClientError as exc:
            raise WorktreeError(str(exc)) from exc

    def list_worktrees(self) -> list[str]:
        """Return the list of active worktree paths."""
        try:
            return self._client.list_worktrees()
        except GitClientError as exc:
            raise WorktreeError(str(exc)) from exc

    def list_branches(self, pattern: str) -> list[str]:
        """Return branch names matching *pattern*."""
        try:
            return self._client.list_branches(pattern)
        except GitClientError as exc:
            raise WorktreeError(str(exc)) from exc

    def get_current_branch(self) -> str:
        """Return the name of the currently checked-out branch."""
        try:
            return self._client.get_current_branch()
        except GitClientError as exc:
            raise WorktreeError(str(exc)) from exc

    def worktree_exists(self, path: Path) -> bool:
        """Return ``True`` if a worktree exists at *path*."""
        try:
            return self._client.worktree_exists(path)
        except GitClientError as exc:
            raise WorktreeError(str(exc)) from exc

    def worktree_is_healthy(self, path: Path) -> bool:
        """Return ``True`` if the worktree at *path* is functional."""
        return self._client.worktree_is_healthy(path)

    def prune_worktrees(self) -> None:
        """Remove stale worktree entries whose directories no longer exist."""
        logger.debug("prune_worktrees")
        try:
            self._client.worktree_prune()
        except GitClientError as exc:
            raise WorktreeError(str(exc)) from exc

    def force_remove_worktree(self, path: Path) -> None:
        """Remove a corrupted worktree by deleting the directory and pruning.

        Used when ``bd worktree remove`` fails because the worktree's
        ``.git`` pointer is missing (e.g. after a force-killed session).
        """
        logger.debug("force_remove_worktree: %s", path)
        shutil.rmtree(path, ignore_errors=True)
        try:
            self._client.worktree_prune()
        except GitClientError as exc:
            raise WorktreeError(str(exc)) from exc

    def try_trivial_rebase(self, branch: str, worktree_path: Path) -> None:
        """Rebase the worktree branch onto the feature branch if trivial.

        Runs ``git rebase <feature_branch>`` from *inside* the worktree
        (where *branch* is already checked out).  If the rebase hits
        conflicts, it is aborted and :class:`RebaseConflictError` is raised.

        Raises :class:`RebaseConflictError` on conflict,
        :class:`WorktreeError` for other failures.
        """
        logger.debug(
            "try_trivial_rebase: branch=%s, worktree=%s", branch, worktree_path
        )
        try:
            current = self._client.get_current_branch()
            self._client.rebase(current, cwd=worktree_path)
        except GitClientError as exc:
            if (
                "conflict" in exc.stderr.lower()
                or "could not apply" in exc.stderr.lower()
            ):
                logger.debug("Rebase conflict, aborting: %s", exc)
                try:
                    self._client.rebase_abort(cwd=worktree_path)
                except GitClientError:
                    pass  # Best-effort abort
                raise RebaseConflictError(str(exc)) from exc
            # Other rebase failures (e.g. branch not found) — try to abort
            # in case rebase left state, then raise.
            try:
                self._client.rebase_abort(cwd=worktree_path)
            except GitClientError:
                pass
            raise WorktreeError(str(exc)) from exc

    def get_head_sha(self) -> str:
        """Return the full SHA of the current HEAD commit."""
        try:
            return self._client.get_head_sha()
        except GitClientError as exc:
            raise WorktreeError(str(exc)) from exc
