# PRD: Runner-Driven Orchestration (Choo Choo Ralph v2)

## Problem

Every Ralph iteration wastes 30-40% of its context and $0.30-0.40 on ceremony the runner could handle:

- **Task discovery** (6-8 `bd` CLI calls to find and claim work)
- **Step navigation** (`bd ready --parent` returns nothing, agent falls back to 4x `bd show`)
- **Git ceremony** (agent runs `git add`, `git commit`, `git status`)
- **Beads lifecycle** (agent runs `bd update`, `bd comments add`, `bd close` on every step)
- **State re-discovery** (every iteration re-learns venv path, test commands, project structure)
- **No hard verification** (only the agent self-checks; no runner-level enforcement)

## Solution

Move orchestration responsibility from the agent to the runner:

```
BEFORE:
  Runner: count ready → generic prompt → launch → log
  Agent:  discover task → navigate steps → implement → git commit → close beads → exit

AFTER:
  Runner: health check → query beads → enriched prompt → launch agent
  Agent:  read state → implement → self-verify → write result.json + state.md → exit
  Runner: read result → hard verification → git commit → close beads
```

The agent's scope shrinks to: **read context, code, verify, report**.

---

## Architecture

### Iteration Flow

```
┌─────────────────────────────────────────────────────────────┐
│ RUNNER                                                      │
│                                                             │
│  1. Pre-flight health check                                 │
│     ├─ Run VerificationCheck instances from config           │
│     │   (BashCheck, FileExistsCheck, etc.)                   │
│     ├─ Check state.md staleness (commit hash vs HEAD)        │
│     │   STALE → exit_reason="stale_state" (critical)         │
│     └─ FAIL → stop loop, exit_reason="preflight_failed"     │
│                                                             │
│  2. Query beads (SQLite)                                    │
│     ├─ next_ready_epic(assignee) → EpicWithChildren         │
│     ├─ Includes children with descriptions, statuses        │
│     ├─ Parse acceptance_criteria into VerificationChecks     │
│     └─ NONE → exit_reason="no_work"                         │
│                                                             │
│  3. Claim epic (SQLite write)                               │
│     └─ beads_client.update_status(epic_id, "in_progress")   │
│                                                             │
│  4. Build IterationContext                                   │
│     ├─ Read StateFile (header + body)                        │
│     ├─ Get current git HEAD                                 │
│     ├─ Determine prompt type:                               │
│     │   ├─ retry_attempt > 0 → RetryPrompt                  │
│     │   └─ else → ImplementationPrompt                      │
│     └─ Assemble IterationContext dataclass                   │
│                                                             │
│  5. Build prompt → launch agent → stream events             │
│     (existing event loop, unchanged)                        │
│                                                             │
│  6. Determine outcome                                       │
│     ├─ Read result file: iteration-result-{bead_id}.json    │
│     ├─ Source of truth for success/failure (NOT exit code)   │
│     ├─ MISSING on 1st attempt → retry                        │
│     ├─ MISSING on 2nd attempt → mark blocked                 │
│     └─ outcome="done" with no files_changed → skip to 9     │
│                                                             │
│  7. Hard verification                                       │
│     ├─ Run global VerificationChecks from config             │
│     ├─ Run per-task VerificationChecks from                  │
│     │   acceptance_criteria                                  │
│     ├─ Cross-check: git diff --name-only vs files_changed   │
│     │   → Trust git diff; stage actual changes, not reported │
│     │   → Log warning if mismatch                            │
│     ├─ PASS → continue to step 8                            │
│     └─ FAIL:                                                │
│         ├─ retry < max_retries → go to step 4               │
│         │   (RetryPrompt with error context)                 │
│         └─ retry >= max_retries →                            │
│             ├─ git checkout -- . (discard changes)           │
│             ├─ beads_client.add_comment(epic, "[CRITICAL]") │
│             ├─ beads_client.update_status(epic, "blocked")  │
│             └─ Continue loop (next ready epic via SQLite)    │
│                                                             │
│  8. Commit                                                  │
│     ├─ git -c user.name="Ralph"                             │
│     │      -c user.email="ralph@choochoo.works"             │
│     │      add <actual changed files from git diff>         │
│     ├─ git commit -m <commit_message from result.json>      │
│     └─ StateFile: update header commit hash                  │
│                                                             │
│  9. Close beads (SQLite writes)                             │
│     ├─ beads_client.close(each completed step)              │
│     ├─ beads_client.add_comment(epic, "[summary] ...")      │
│     └─ beads_client.close(epic)                             │
│                                                             │
│  10. Clean up result file, next iteration                   │
└─────────────────────────────────────────────────────────────┘
```

### Retry Flow

When hard verification fails but retries remain, the runner re-launches a fresh
agent with a `RetryPrompt`. This prompt includes the verification error output
and the list of files from the previous attempt. The working tree is preserved —
the new agent sees the previous agent's changes and can fix them directly.

```
Attempt 1: agent implements → verification fails
  ├─ Working tree preserved (unstaged)
  ├─ Runner captures verification error output
  └─ Runner re-launches with RetryPrompt

Attempt 2: agent fixes → verification fails again
  └─ Same flow, attempt counter increments

Attempt 3: agent fixes → verification fails
  └─ Runner marks epic as blocked
     ├─ git checkout -- . (discard changes)
     └─ beads_client.update_status(epic, "blocked")
```

### Dependency Awareness

When an epic is blocked, the `blocked_issues_cache` table in beads automatically
blocks its dependents. The existing `ready_tasks` query excludes blocked issues.
If all epics are blocked, `next_ready_epic()` returns None and the loop exits
with `exit_reason="no_work"`. No additional logic needed in the runner.

---

## Data Model

### Beads Data Classes (`beads_client.py`)

```python
@dataclass(frozen=True)
class BeadSummary:
    """Lightweight bead for list views (existing)."""
    id: str
    title: str
    status: str
    assignee: str | None
    priority: int
    parent_id: str | None
    labels: list[str]
    issue_type: str

@dataclass(frozen=True)
class BeadDetail:
    """Full bead with description fields for prompt injection."""
    id: str
    title: str
    description: str
    acceptance_criteria: str    # parsed into VerificationChecks by runner
    status: str
    assignee: str | None
    priority: int
    parent_id: str | None
    labels: list[str]
    issue_type: str

@dataclass(frozen=True)
class EpicWithChildren:
    """An epic and its ordered child steps."""
    epic: BeadDetail
    children: list[BeadDetail]  # ordered by dependency chain
```

### State File (`state_file.py` — New File)

Markdown format. The agent reads and writes the body; the runner reads and
writes the header. Human-inspectable with `cat`.

```python
@dataclass
class StateFile:
    commit_hash: str        # git commit this state was written at
    timestamp: str          # ISO-8601
    body: str               # free-text markdown, agent-maintained

    @classmethod
    def read(cls, path: Path) -> StateFile | None:
        """Parse state file. Returns None if missing."""
        ...

    def write(self, path: Path) -> None:
        """Write state file with header + body."""
        ...

    def update_commit_hash(self, path: Path, new_hash: str) -> None:
        """Update only the header commit hash (runner calls after git commit)."""
        ...
```

**File format:**
```markdown
<!-- choochoo-state commit:abc1234 timestamp:2026-01-31T12:00:00Z -->

## Environment
- venv: runner/.venv
- test command: just check
...
```

**Staleness rules:**
- Session start, file missing → create empty file with current HEAD hash
- Pre-flight, commit hash != HEAD → `exit_reason="stale_state"` (critical failure)
- Post-verification, state not updated by agent → retry (throw back to agent)

### Iteration Result (`iteration_result.py` — New File)

```python
class Outcome(Enum):
    DONE = "done"
    NOT_DONE = "not_done"
    BLOCKED = "blocked"

@dataclass(frozen=True)
class IterationResult:
    bead_id: str
    outcome: Outcome
    steps_completed: list[str]     # ["bearings", "implement", "verify"]
    files_changed: list[str]       # ["src/foo.py", "tests/test_foo.py"]
    commit_message: str
    notes: str = ""                # free text, [GAP], [LEARNING] entries

    @classmethod
    def from_file(cls, path: Path) -> IterationResult | None:
        """Parse result JSON. Returns None if missing/invalid."""
        ...
```

**Result file naming:** `iteration-result-{bead_id}.json` — prevents stale
reads from a previous iteration. Runner cleans up the file after processing.

**Agent writes:**
```json
{
  "bead_id": "choo-mol-net",
  "outcome": "done",
  "steps_completed": ["bearings", "implement", "verify"],
  "files_changed": ["runner/src/choochoo/output_formatter.py",
                     "runner/tests/test_output_formatter.py"],
  "commit_message": "feat(output): add elapsed time tracking\n\nRefs: choo-mol-net",
  "notes": "[LEARNING] RichOutputFormatter uses time.monotonic for elapsed tracking"
}
```

---

## Verification DSL

### VerificationCheck ABC (`verification.py` — New File)

An extensible abstraction for hard checks the runner executes. Used by:
- Pre-flight health checks (from `choochoo.toml`)
- Post-iteration verification (from bead `acceptance_criteria` + global config)
- Future: Claude/Cursor skill definitions

```python
class VerificationCheck(ABC):
    """A single verification check the runner can execute."""

    @abstractmethod
    async def run(self, cwd: str) -> VerificationResult: ...

    @abstractmethod
    def describe(self) -> str:
        """Human-readable description for error messages."""
        ...

@dataclass(frozen=True)
class VerificationResult:
    passed: bool
    message: str            # stdout/stderr or description
    check_name: str         # e.g. "BashCheck(just check)"
```

### Concrete Implementations

```python
class BashCheck(VerificationCheck):
    """Run a shell command. Passes if exit code == 0."""
    def __init__(self, command: list[str], timeout: float = 120.0): ...

class FileExistsCheck(VerificationCheck):
    """Check that a file exists at the given path."""
    def __init__(self, path: str): ...

class FileNotExistsCheck(VerificationCheck):
    """Check that a file does NOT exist (for deletion tasks)."""
    def __init__(self, path: str): ...

class GrepCheck(VerificationCheck):
    """Check that a pattern exists (or doesn't) in a file."""
    def __init__(self, path: str, pattern: str, *, should_match: bool = True): ...
```

### DSL for `acceptance_criteria`

The bead's `acceptance_criteria` field contains a newline-separated list of
check specifications. The runner parses each line into a `VerificationCheck`:

```
Bash(just check)
FileExists(runner/src/choochoo/verification.py)
FileNotExists(runner/src/choochoo/old_module.py)
Grep(runner/src/choochoo/__init__.py, "from choochoo.verification")
```

**Parser:**
```python
def parse_acceptance_criteria(criteria: str) -> list[VerificationCheck]:
    """Parse acceptance_criteria text into VerificationCheck instances.

    Each line is: CheckType(arg1, arg2, ...)
    Lines starting with # are comments. Blank lines are skipped.
    """
    ...
```

### Config Integration

Global checks in `choochoo.toml` use the same DSL:

```toml
[health_check]
checks = [
    "Bash(just check)",
    "FileExists(.beads/beads.db)",
]

[verification]
checks = [
    "Bash(just check)",
]
max_retries = 3
```

Per-task checks come from the bead's `acceptance_criteria` field and are merged
with the global checks at verification time. Global checks run first.

### Claude/Cursor Skill Updates

The Claude and Cursor skills (in `claude/` and `cursor/` directories) that
define formulas and task descriptions need to be updated to:

1. **Use the verification DSL in acceptance_criteria** — When the Spec → Pour
   pipeline creates beads, it should populate `acceptance_criteria` with
   machine-checkable conditions using the DSL syntax.

2. **Remove bd orchestration instructions** — Skills that currently tell agents
   to run `bd ready`, `bd show`, `bd close` etc. must be updated to reflect
   that the runner handles orchestration.

3. **Add result.json writing instructions** — Skills should instruct agents to
   write result.json in the expected format before exiting.

4. **Reference state.md** — Skills should instruct agents to read and update
   the state file.

**Files to update:**
- `claude/.claude/skills/` — Any skills referencing bd commands or formula steps
- `claude/commands/pour.md` — Must generate `acceptance_criteria` in DSL format
- `claude/commands/spec.md` — Should include `test_steps` that map to DSL checks
- `claude/formulas/choo-choo-ralph.formula.toml` — Mirrored copy of the formula
- `cursor/` — Equivalent updates for Cursor skills

---

## Changes by Module

### 1. `prompt.py` — Prompt Abstraction

**Current:** Single `build_prompt(assignee) -> str` function.

**New:** ABC hierarchy with composable sections.

```python
@dataclass(frozen=True)
class StepContext:
    step_id: str           # e.g. "bearings"
    bead_id: str           # e.g. "choo-mol-56q"
    title: str
    description: str
    status: str            # "open", "closed"

@dataclass(frozen=True)
class TaskContext:
    epic_id: str
    epic_title: str
    epic_description: str
    acceptance_criteria: str
    category: str
    steps: list[StepContext]

@dataclass(frozen=True)
class IterationContext:
    task: TaskContext
    state: StateFile | None
    current_commit_hash: str
    retry_attempt: int                  # 0 = first try
    retry_error_context: str | None     # verification stderr
    files_from_previous: list[str]      # files changed in failed attempt
    result_file_path: str               # where to write result.json

class PromptSection(ABC):
    @abstractmethod
    def render(self, ctx: IterationContext) -> str: ...

class Prompt(ABC):
    @abstractmethod
    def build(self, ctx: IterationContext) -> str: ...

class ImplementationPrompt(Prompt):
    """Standard: read state, implement, verify, report."""
    sections = [RoleSection, TaskSection, StateSection,
                StepInstructionsSection, ResultFileSection,
                EarlyExitSection, CaptureSection]

class RetryPrompt(Prompt):
    """Retry: includes verification failure context."""
    sections = [RoleSection, TaskSection, StateSection,
                RetryContextSection, StepInstructionsSection,
                ResultFileSection, CaptureSection]
```

**Why ABC, not Protocol:** Prompts are an internal hierarchy, not a structural
contract. We own all implementations. ABC gives us shared logic (the
section-composition pattern) and explicit type safety.

**PromptSection implementations:**

| Section | Renders |
|---------|---------|
| `RoleSection` | Static preamble: you are a coding agent, no `bd` commands, just implement |
| `TaskSection` | Epic title, description, acceptance criteria, step listing with statuses |
| `StateSection` | state.md body contents. If state is None (first run), instructs agent to populate it |
| `StepInstructionsSection` | Inlined step descriptions — no need for agent to query `bd show` |
| `ResultFileSection` | Schema and path for result.json the agent must write before exiting |
| `EarlyExitSection` | "If the task is already done, write result.json with outcome 'done' and empty files_changed, then exit" |
| `RetryContextSection` | Attempt number, verification errors, files from previous attempt |
| `CaptureSection` | GAP and LEARNING capture instructions (from formula's capture_footer) |

**Backward compatibility:** Keep `build_prompt()` as a deprecated wrapper.
Remove once formula v2 is stable.

### 2. `beads_client.py` — Unified Read/Write Client

**Decision: Direct SQLite for both reads AND writes.**

The beads EXTENDING.md explicitly recommends direct SQLite access for
extensions, including writes. The only caveat: "keep transactions short."
No daemon coordination needed. This eliminates the separate `BeadsWriter`
class — the existing `SqLiteBeadsBackend` gains write methods.

New read methods:
- `async epic_with_children(epic_id: str) -> EpicWithChildren | None`
- `async next_ready_epic(assignee: str) -> EpicWithChildren | None`

New write methods:
- `async update_status(bead_id: str, status: str) -> None`
- `async close(bead_id: str) -> None`
- `async add_comment(bead_id: str, author: str, text: str) -> None`
- `async add_label(bead_id: str, label: str) -> None`

The SQLite connection changes from read-only to read-write. All write
transactions are short (single UPDATE/INSERT).

### 3. `config.py` — Extensions

```python
@dataclass
class HealthCheckConfig:
    checks: list[str] = field(default_factory=list)   # DSL strings
    enabled: bool = True

@dataclass
class VerificationConfig:
    checks: list[str] = field(default_factory=list)   # DSL strings
    max_retries: int = 3
    enabled: bool = True

# Added to Config:
health_check: HealthCheckConfig
verification: VerificationConfig
state_file: str = ".choo-choo-ralph/state.md"
result_file_dir: str = ".choo-choo-ralph/"
```

**choochoo.toml:**
```toml
backend = "claude"
assignee = "ralph"
state_file = ".choo-choo-ralph/state.md"

[health_check]
checks = [
    "Bash(just check)",
    "FileExists(.beads/beads.db)",
]

[verification]
checks = ["Bash(just check)"]
max_retries = 3
```

Per-task verification checks come from the bead's `acceptance_criteria` field,
not from config. Global config provides baseline checks (test suite, linter).

### 4. `runner.py` — Loop Overhaul

New methods on `Runner`:

```python
async def _run_preflight(self) -> bool:
    """Run health checks + state staleness check. Returns True if healthy."""

async def _run_verification(self, task: TaskContext) -> tuple[bool, str]:
    """Run global + per-task verification checks. Returns (passed, errors)."""

async def _do_git_commit(self, result: IterationResult) -> str | None:
    """git add actual changed files + commit as Ralph. Returns hash or None."""

async def _close_beads(self, task: TaskContext, result: IterationResult) -> None:
    """Close completed step beads and the epic."""

def _read_result_file(self, bead_id: str) -> IterationResult | None:
    """Parse iteration-result-{bead_id}.json. Returns None if missing."""

def _clean_result_file(self, bead_id: str) -> None:
    """Delete the result file after processing."""
```

Constructor changes:
```python
def __init__(
    self,
    config: Config,
    backend: Backend,
    beads_client: BeadsClient,       # now with write methods
    output_formatter: OutputFormatter,
    prompt: Prompt | None = None,     # injectable, defaults to ImplementationPrompt
    backend_args: list[str] | None = None,
    log_dir: Path | None = None,
)
```

**Success/failure source of truth:** The runner uses `IterationResult.outcome`
from the result file, not `ResultEvent.success` from the stream-json output.
This fixes the bug where every agent exit was reported as "failure."

### 5. `subprocess_utils.py` — New File

```python
async def run_command(
    cmd: list[str],
    cwd: str = ".",
    timeout: float = 120.0,
) -> tuple[int, str, str]:
    """Run a subprocess. Returns (returncode, stdout, stderr)."""
```

Used by: `BashCheck`, git commit.

### 6. Formula Changes (`.beads/formulas/choo-choo-ralph.formula.toml`)

**Formulas are still needed.** They define the molecule structure that
`bd mol pour` creates (which steps, in what order, with what dependencies).
The runner reads the *result* of that pour — the beads in SQLite — not the
formula TOML directly. What changes is the content of the step descriptions.

**Version bump:** `version = 1` → `version = 2`

**Root description:** Strip all `bd` navigation instructions:

```
You are implementing: {{title}}

The runner has injected full task context, step descriptions, and previous
state into your prompt. Do NOT run bd commands for discovery or lifecycle
management. Focus on implementation.

1. Read the task context and state provided in the prompt
2. Implement the changes
3. Self-verify (run tests, check types)
4. Write result.json to the path specified in the prompt
5. Update state.md with anything you learned
6. Exit

You may exit early if the task is already complete — write result.json
with outcome "done" and an empty files_changed list.
```

**Remove commit step:** `[[steps]] id = "commit"` is deleted. Runner handles git.

**Simplify step descriptions:** Strip `bd` instructions from bearings,
implement, verify. Keep domain-specific guidance. Remove "Output to
Orchestrator" sections — the agent communicates via result.json.

**Resulting steps:**
```toml
[[steps]]
id = "bearings"    # explore codebase, verify health
[[steps]]
id = "implement"   # code changes + tests
[[steps]]
id = "verify"      # run checks, confirm correctness
# commit — removed, runner handles
# gap-review, learning-capture — deferred to future
```

---

## Failure Modes

| Scenario | Runner Behavior |
|----------|----------------|
| Pre-flight health check fails | Stop loop. `exit_reason="preflight_failed"`. |
| State file stale at pre-flight | Stop loop. `exit_reason="stale_state"`. |
| State file missing at session start | Create empty state file with current HEAD hash. Continue. |
| No ready epics | Stop loop. `exit_reason="no_work"`. |
| result.json missing, 1st attempt | Retry with RetryPrompt. |
| result.json missing, 2nd attempt | Mark epic blocked. Next epic. |
| result.json invalid/unknown outcome | Treat as failure. Retry if attempts remain. |
| outcome = "done", no files_changed | Skip verification, skip git. Close beads. Next epic. |
| outcome = "blocked" | Don't retry. Mark epic blocked. Next epic. |
| Verification fails, retries remain | Don't commit, don't close. RetryPrompt with errors. Working tree preserved. |
| Verification fails, no retries left | `git checkout -- .`. Mark epic blocked. `[CRITICAL]` comment. |
| Git commit fails | Log error. Don't close beads. Mark as failure. |
| SQLite write fails | Log error. Work is committed; bead state stale but recoverable. |
| Agent changes unreported files | `git diff --name-only` is source of truth. Stage actual changes. Log warning. |

---

## Cross-Check Algorithm

After the agent exits and result.json is parsed:

1. Run `git diff --name-only` to get the actual set of changed files
2. Compare against `files_changed` from result.json
3. **Unreported files** (in git diff but not in result.json): log warning, include in staging anyway
4. **Phantom files** (in result.json but not in git diff): ignore silently
5. **Staging uses git diff output**, not the agent's self-report
6. This ensures the commit includes all actual changes regardless of agent accuracy

---

## Implementation Sequence

### Phase 1: Foundation (no behavior change)
1. **`iteration_result.py`** — IterationResult + Outcome + from_file parser
2. **`state_file.py`** — StateFile dataclass with read/write/update_commit_hash
3. **`verification.py`** — VerificationCheck ABC + BashCheck, FileExistsCheck, FileNotExistsCheck, GrepCheck + DSL parser
4. **`subprocess_utils.py`** — run_command async helper
5. **`config.py` extensions** — HealthCheckConfig, VerificationConfig using DSL strings

### Phase 2: Prompt abstraction
6. **`prompt.py` refactor** — ABC hierarchy + all PromptSection classes. Keep `build_prompt()` as deprecated wrapper.

### Phase 3: BeadsClient extensions
7. **`beads_client.py`** — BeadDetail, EpicWithChildren, new read queries, write methods. Open connection as read-write.

### Phase 4: Runner overhaul
8. **`runner.py`** — New loop: preflight → query → claim → prompt → launch → result → verify → commit → close. Use result.json as source of truth for outcome.

### Phase 5: Formula + skills + integration
9. **Formula v2** — Simplified `.beads/formulas/choo-choo-ralph.formula.toml`
10. **Claude skills** — Update skills in `claude/` to remove bd orchestration instructions, add result.json writing instructions, reference state.md, use verification DSL in acceptance_criteria
11. **Cursor skills** — Equivalent updates in `cursor/`
12. **`claude/commands/pour.md`** — Generate acceptance_criteria in DSL format during Spec → Pour
13. **`cli.py`** — Wire new dependencies (Prompt) into Runner construction

### Phase 6: Tests
14. Tests for each new module:
    - `test_iteration_result.py`
    - `test_state_file.py`
    - `test_verification.py` (ABC + concrete checks + DSL parser)
    - `test_subprocess_utils.py`
15. Expansion of existing tests:
    - `test_runner.py` — preflight, verification, retry, git commit, beads close
    - `test_prompt.py` — rewrite for ABC hierarchy
    - `test_config.py` — new config sections
    - `test_beads_client.py` — new queries + write methods

---

## Files to Create
- `runner/src/choochoo/iteration_result.py`
- `runner/src/choochoo/state_file.py`
- `runner/src/choochoo/verification.py`
- `runner/src/choochoo/subprocess_utils.py`
- `runner/tests/test_iteration_result.py`
- `runner/tests/test_state_file.py`
- `runner/tests/test_verification.py`
- `runner/tests/test_subprocess_utils.py`

## Files to Modify
- `runner/src/choochoo/prompt.py` — full rewrite (ABC hierarchy)
- `runner/src/choochoo/runner.py` — loop overhaul
- `runner/src/choochoo/config.py` — new config sections with DSL strings
- `runner/src/choochoo/beads_client.py` — new read + write methods, read-write connection
- `runner/src/choochoo/cli.py` — wire new dependencies
- `.beads/formulas/choo-choo-ralph.formula.toml` — v2 simplification
- `claude/formulas/choo-choo-ralph.formula.toml` — mirror of above
- `claude/commands/pour.md` — generate acceptance_criteria DSL
- `claude/commands/spec.md` — map test_steps to DSL checks
- `claude/.claude/skills/` — remove bd instructions, add result.json + state.md
- `cursor/` — equivalent skill updates
- `runner/tests/test_prompt.py` — rewrite for new prompt classes
- `runner/tests/test_runner.py` — major expansion
- `runner/tests/test_config.py` — new config parsing tests
- `runner/tests/test_beads_client.py` — new query + write method tests

## Verification
- `just check` (mypy + black + pytest) passes after each phase
- Manual test: run `choochoo --max-iterations 1` against a real beads db with a poured molecule
- Confirm agent prompt contains no `bd ready`, `bd show`, or `bd close` instructions
- Confirm result.json is written by agent and parsed by runner
- Confirm git commit happens from the runner as Ralph (ralph@choochoo.works)
- Confirm verification failure triggers retry with error context in prompt
- Confirm acceptance_criteria DSL parses correctly into VerificationCheck instances
- Confirm Claude/Cursor skills reference result.json and state.md correctly
