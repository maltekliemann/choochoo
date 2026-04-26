"""Tests for the exception hierarchy."""

from __future__ import annotations

import pytest

from choochoo.exceptions import (
    AdapterError,
    ApplicationError,
    BackendError,
    BdClientError,
    BeadsError,
    ChooChooError,
    CompoundSelectionError,
    GitClientError,
    MergeConflictError,
    MoleculeAlreadyClaimedError,
    NoWorkAvailableError,
    ShellError,
    VerificationError,
    WorktreeError,
)


class TestExceptionHierarchy:
    """Verify exception inheritance and message propagation."""

    def test_application_error_is_choochoo_error(self) -> None:
        assert issubclass(ApplicationError, ChooChooError)

    def test_adapter_error_is_choochoo_error(self) -> None:
        assert issubclass(AdapterError, ChooChooError)

    def test_worktree_error_is_application_error(self) -> None:
        assert issubclass(WorktreeError, ApplicationError)

    def test_merge_conflict_error_is_application_error(self) -> None:
        assert issubclass(MergeConflictError, ApplicationError)

    def test_beads_error_is_application_error(self) -> None:
        assert issubclass(BeadsError, ApplicationError)

    def test_backend_error_is_application_error(self) -> None:
        assert issubclass(BackendError, ApplicationError)

    def test_verification_error_is_application_error(self) -> None:
        assert issubclass(VerificationError, ApplicationError)

    def test_molecule_already_claimed_error_is_application_error(self) -> None:
        assert issubclass(MoleculeAlreadyClaimedError, ApplicationError)

    def test_compound_selection_error_is_application_error(self) -> None:
        assert issubclass(CompoundSelectionError, ApplicationError)

    def test_no_work_available_error_is_application_error(self) -> None:
        assert issubclass(NoWorkAvailableError, ApplicationError)

    def test_bd_client_error_is_adapter_error(self) -> None:
        assert issubclass(BdClientError, AdapterError)

    def test_git_client_error_is_adapter_error(self) -> None:
        assert issubclass(GitClientError, AdapterError)

    def test_all_application_errors_are_choochoo_errors(self) -> None:
        """All application-level exceptions can be caught with ChooChooError."""
        for exc_cls in (
            WorktreeError,
            MergeConflictError,
            BeadsError,
            BackendError,
            VerificationError,
            MoleculeAlreadyClaimedError,
            CompoundSelectionError,
            NoWorkAvailableError,
        ):
            assert issubclass(exc_cls, ChooChooError)

    def test_worktree_error_message(self) -> None:
        err = WorktreeError("failed to create worktree")
        assert str(err) == "failed to create worktree"

    def test_merge_conflict_error_message(self) -> None:
        err = MergeConflictError("branch diverged")
        assert str(err) == "branch diverged"

    def test_beads_error_message(self) -> None:
        err = BeadsError("bead not found")
        assert str(err) == "bead not found"

    def test_backend_error_message(self) -> None:
        err = BackendError("agent process crashed")
        assert str(err) == "agent process crashed"

    def test_verification_error_message(self) -> None:
        err = VerificationError("pytest failed")
        assert str(err) == "pytest failed"

    def test_molecule_already_claimed_error_message(self) -> None:
        err = MoleculeAlreadyClaimedError("claimed by another runner")
        assert str(err) == "claimed by another runner"

    def test_catch_with_application_error(self) -> None:
        """Application-level exceptions can be caught with ApplicationError."""
        with pytest.raises(ApplicationError):
            raise WorktreeError("test")

    def test_shell_error_is_adapter_error(self) -> None:
        assert issubclass(ShellError, AdapterError)

    def test_shell_error_attributes(self) -> None:
        err = ShellError(command="git status", exit_code=128, stdout="", stderr="fatal")
        assert err.command == "git status"
        assert err.exit_code == 128
        assert err.stdout == ""
        assert err.stderr == "fatal"
        assert "git status" in str(err)
        assert "128" in str(err)

    def test_bd_client_error_attributes(self) -> None:
        err = BdClientError(command="ready", exit_code=1, stderr="not found")
        assert err.command == "ready"
        assert err.exit_code == 1
        assert err.stderr == "not found"
        assert "ready" in str(err)
        assert "1" in str(err)

    def test_git_client_error_attributes(self) -> None:
        err = GitClientError(command="worktree", exit_code=128, stderr="fatal: bad ref")
        assert err.command == "worktree"
        assert err.exit_code == 128
        assert err.stderr == "fatal: bad ref"
        assert "worktree" in str(err)
        assert "128" in str(err)

    def test_compound_selection_error_message(self) -> None:
        err = CompoundSelectionError("ambiguous selection")
        assert str(err) == "ambiguous selection"

    def test_no_work_available_error_message(self) -> None:
        err = NoWorkAvailableError("nothing to do")
        assert str(err) == "nothing to do"

    def test_catch_with_choochoo_error(self) -> None:
        """Application-level exceptions can be caught with ChooChooError."""
        with pytest.raises(ChooChooError):
            raise BackendError("test")

    def test_all_adapter_errors_are_choochoo_errors(self) -> None:
        """All adapter-level exceptions can be caught with ChooChooError."""
        for exc_cls in (ShellError, BdClientError, GitClientError):
            assert issubclass(exc_cls, ChooChooError)
