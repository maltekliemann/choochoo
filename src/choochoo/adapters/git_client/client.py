"""GitClient — synchronous wrapper around the ``git`` CLI.

Each public method maps to a single ``git`` subcommand, runs it as a
subprocess, and parses text output into Python types.

Raises :class:`GitClientError` on non-zero exit codes.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from choochoo.exceptions import GitClientError

logger = logging.getLogger(__name__)


class GitClient:
    """Synchronous wrapper around the ``git`` CLI.

    Parameters
    ----------
    git_path:
        Path (or bare name) of the ``git`` executable.  Defaults to ``"git"``.
    cwd:
        Working directory for all subprocess calls.  ``git`` discovers its
        repository by walking up from *cwd*.
    """

    def __init__(
        self,
        git_path: str = "git",
        cwd: Path | None = None,
    ) -> None:
        self._git_path = git_path
        self._cwd = cwd

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _run(self, *args: str) -> str:
        """Run ``git <args>`` and return captured stdout.

        Raises
        ------
        GitClientError
            On non-zero exit.
        """
        cmd = [self._git_path, *args]
        logger.debug("git: %s", " ".join(cmd))
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=self._cwd,
        )

        if result.returncode != 0:
            stderr_str = result.stderr.decode(errors="replace")
            logger.debug(
                "git %s failed (exit %d): %s",
                args[0] if args else "?",
                result.returncode,
                stderr_str[:200],
            )
            raise GitClientError(
                command=args[0] if args else "git",
                exit_code=result.returncode,
                stderr=stderr_str,
            )

        return result.stdout.decode(errors="replace")

    # ------------------------------------------------------------------
    # Public commands
    # ------------------------------------------------------------------

    def merge_ff_only(self, branch: str) -> None:
        """Fast-forward merge *branch* into the current branch.

        Maps to ``git merge --ff-only <branch>``.
        """
        self._run("merge", "--ff-only", branch)

    def delete_branch(self, branch: str) -> None:
        """Delete *branch*.

        Maps to ``git branch -d <branch>``.
        """
        self._run("branch", "-d", branch)

    def list_worktrees(self) -> list[str]:
        """Return the list of active worktree paths.

        Maps to ``git worktree list --porcelain`` and parses the output.
        """
        stdout = self._run("worktree", "list", "--porcelain")
        paths: list[str] = []
        for line in stdout.splitlines():
            if line.startswith("worktree "):
                paths.append(line[len("worktree ") :])
        return paths

    def list_branches(self, pattern: str) -> list[str]:
        """Return branch names matching *pattern*.

        Maps to ``git branch --list <pattern>``.
        """
        stdout = self._run("branch", "--list", pattern)
        branches: list[str] = []
        for line in stdout.splitlines():
            # git branch output: "  branch-name" or "* branch-name"
            name = line.lstrip("* ").strip()
            if name:
                branches.append(name)
        return branches

    def get_current_branch(self) -> str:
        """Return the name of the currently checked-out branch.

        Maps to ``git rev-parse --abbrev-ref HEAD``.
        """
        return self._run("rev-parse", "--abbrev-ref", "HEAD").strip()

    def worktree_exists(self, path: Path) -> bool:
        """Return ``True`` if a worktree exists at *path*."""
        paths = self.list_worktrees()
        return str(path) in paths

    def worktree_is_healthy(self, path: Path) -> bool:
        """Return ``True`` if the worktree at *path* has a valid ``.git`` pointer."""
        return (path / ".git").exists()

    def worktree_prune(self) -> None:
        """Remove stale worktree entries.

        Maps to ``git worktree prune``.
        """
        self._run("worktree", "prune")

    def rebase(self, onto: str, cwd: Path | None = None) -> None:
        """Rebase the current branch onto *onto*.

        Maps to ``git rebase <onto>``.  When *cwd* is given, the command
        runs in that directory instead of the client's default cwd (used
        to rebase inside a worktree).
        """
        cmd = [self._git_path, "rebase", onto]
        logger.debug("git: %s (cwd=%s)", " ".join(cmd), cwd or self._cwd)
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd or self._cwd,
        )
        if result.returncode != 0:
            stderr_str = result.stderr.decode(errors="replace")
            logger.debug(
                "git rebase failed (exit %d): %s", result.returncode, stderr_str[:200]
            )
            raise GitClientError(
                command="rebase", exit_code=result.returncode, stderr=stderr_str
            )

    def rebase_abort(self, cwd: Path | None = None) -> None:
        """Abort an in-progress rebase.

        Maps to ``git rebase --abort``.
        """
        cmd = [self._git_path, "rebase", "--abort"]
        logger.debug("git: %s (cwd=%s)", " ".join(cmd), cwd or self._cwd)
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd or self._cwd,
        )
        if result.returncode != 0:
            stderr_str = result.stderr.decode(errors="replace")
            raise GitClientError(
                command="rebase", exit_code=result.returncode, stderr=stderr_str
            )

    def get_head_sha(self) -> str:
        """Return the full SHA of the current HEAD commit.

        Maps to ``git rev-parse HEAD``.
        """
        return self._run("rev-parse", "HEAD").strip()
