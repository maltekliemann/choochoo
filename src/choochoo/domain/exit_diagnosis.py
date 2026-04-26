"""ExitDiagnosis domain model — classifies agent exit into outcomes."""

from __future__ import annotations

from enum import Enum

from choochoo.domain.molecule import Molecule


class ExitDiagnosis(Enum):
    """Possible outcomes when an agent exits."""

    HANDOFF = "handoff"
    COMPLETION = "completion"
    BLOCKED = "blocked"
    UNEXPECTED_EXIT = "unexpected_exit"
    TIMEOUT = "timeout"
    CRASH = "crash"


def diagnose_exit(
    *,
    sigusr1_received: bool,
    exit_code: int,
    timeout_flag: bool,
    molecule: Molecule,
) -> ExitDiagnosis:
    """Classify an agent exit into one of six outcomes.

    Evaluation order (first match wins):

    1. SIGUSR1 received + steps remaining → Handoff
    2. Timeout flag set → Timeout
    3. Non-zero exit code → Crash
    4. Any step blocked or deferred → Blocked
    5. All steps closed BUT any has failure keyword in close_reason → Blocked
    6. All steps closed, no failure keywords → Completion
    7. Exit 0 + steps remaining + none blocked + no SIGUSR1 → UnexpectedExit
    """
    # Rule 1: SIGUSR1 + steps remaining → Handoff
    if sigusr1_received and not molecule.is_complete:
        return ExitDiagnosis.HANDOFF

    # Rule 2: Timeout flag → Timeout (checked BEFORE non-zero exit)
    if timeout_flag:
        return ExitDiagnosis.TIMEOUT

    # Rule 3: Non-zero exit → Crash
    if exit_code != 0:
        return ExitDiagnosis.CRASH

    # Rule 4: Any step blocked or deferred → Blocked
    if molecule.is_blocked:
        return ExitDiagnosis.BLOCKED

    # Rule 5: All steps closed + failure keyword in close_reason → Blocked
    if molecule.is_complete and molecule.has_failure_keywords:
        return ExitDiagnosis.BLOCKED

    # Rule 6: All steps closed, no failure keywords → Completion
    if molecule.is_complete:
        return ExitDiagnosis.COMPLETION

    # Rule 7: Exit 0 + steps remaining + none blocked + no SIGUSR1 → UnexpectedExit
    return ExitDiagnosis.UNEXPECTED_EXIT
