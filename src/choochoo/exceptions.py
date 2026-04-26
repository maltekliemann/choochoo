"""Exception hierarchy for the Choo Choo runner."""


class ChooChooError(Exception):
    """Base exception for all Choo Choo errors."""


class ApplicationError(ChooChooError):
    """Error raised by the application layer."""


class AdapterError(ChooChooError):
    """Error raised by the adapter layer."""


# ---------------------------------------------------------------------------
# Application-level exceptions
#
# These are raised by adapters after catching their own internal exceptions,
# providing a unified error surface for the application layer.
# ---------------------------------------------------------------------------


class WorktreeError(ApplicationError):
    """Error during Git worktree operations (create, remove, etc.)."""


class MergeConflictError(ApplicationError):
    """Fast-forward merge failed because the feature branch diverged."""


class RebaseConflictError(ApplicationError):
    """Trivial rebase failed due to conflicts in the worktree branch."""


class BeadsError(ApplicationError):
    """Error during Beads DB operations."""


class BackendError(ApplicationError):
    """Error during agent backend operations (launch, stream, kill)."""


class VerificationError(ApplicationError):
    """Error during verification command execution."""


class MoleculeAlreadyClaimedError(ApplicationError):
    """Molecule was already claimed by another runner."""


class CompoundSelectionError(ApplicationError):
    """Raised when compound selection fails (ambiguity, detached HEAD, etc.)."""


class NoWorkAvailableError(ApplicationError):
    """Raised when no unassigned molecules are available (Path 17)."""


# ---------------------------------------------------------------------------
# Adapter-level exceptions
# ---------------------------------------------------------------------------


class ShellError(AdapterError):
    """A subprocess exited with a non-zero status.

    Attributes
    ----------
    command:
        The full command string that was executed.
    exit_code:
        The process exit code.
    stdout:
        Captured standard output (may be empty).
    stderr:
        Captured standard error (may be empty).
    """

    def __init__(
        self,
        command: str,
        exit_code: int,
        stdout: str = "",
        stderr: str = "",
    ) -> None:
        self.command = command
        self.exit_code = exit_code
        self.stdout = stdout
        self.stderr = stderr
        super().__init__(f"Command {command!r} exited with code {exit_code}")


class BdClientError(AdapterError):
    """A ``bd`` CLI command failed.

    Attributes
    ----------
    command:
        The bd sub-command that was executed (e.g. ``"ready"``).
    exit_code:
        The process exit code.
    stderr:
        Captured standard error output.
    """

    def __init__(
        self,
        command: str,
        exit_code: int,
        stderr: str = "",
        stdout: str = "",
    ) -> None:
        self.command = command
        self.exit_code = exit_code
        self.stderr = stderr
        self.stdout = stdout
        detail = stderr or stdout
        super().__init__(f"bd {command!r} failed with exit code {exit_code}: {detail}")


class GitClientError(AdapterError):
    """A ``git`` CLI command failed.

    Attributes
    ----------
    command:
        The git sub-command that was executed (e.g. ``"worktree"``).
    exit_code:
        The process exit code.
    stderr:
        Captured standard error output.
    """

    def __init__(
        self,
        command: str,
        exit_code: int,
        stderr: str = "",
    ) -> None:
        self.command = command
        self.exit_code = exit_code
        self.stderr = stderr
        super().__init__(f"git {command!r} failed with exit code {exit_code}: {stderr}")
