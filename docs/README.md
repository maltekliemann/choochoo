# Choo Choo Documentation

- [Core Concepts](#core-concepts)
- [The Workflow](#the-workflow)
- [The Runner](#the-runner)
- [Beads Commands](#beads-commands)
- [Configuration](#configuration)
- [Plugin Specification](#plugin-specification)
- [Troubleshooting](#troubleshooting)
- [Contributor Notes](#contributor-notes)

---

## Core Concepts

### Beads DB

The task database. Every task, step, and dependency is stored as a _bead_ — an issue struct with `id`, `title`, `description`, `status`, `assignee`, and many other fields. Beads are stored in `.beads/` using a Dolt database (version-controlled SQL) and synced via git. See [Beads](https://github.com/steveyegge/beads). **Requires bd >= v0.58.0** (SQLite backend was removed in 0.58; Dolt is the only backend).

### Molecule

A **root bead** plus **child step beads** linked via `parent-child` dependencies. Steps have `needs` fields for ordering. Created by pouring a formula.

- The root bead carries the task description (what to build) and acceptance criteria
- Step beads carry workflow phase instructions (how to work)
- Steps execute sequentially: step N+1 is blocked until step N closes

### Formula

A TOML file defining workflow steps. Gets "poured" into a molecule — each step in the formula becomes a step bead under a root bead. The default `choochoo` formula has five steps: `design` → `implement` → `review` → `test` → `submit`.

### Compound

A single linear chain of molecules linked by `blocks` dependencies:

```
mol-A → mol-B → mol-C → mol-D → ...
```

Each molecule blocks the next. Only one molecule is unblocked at any point — this is the compound's _cursor_. The runner finishes mol-A (work → inspect → merge), then advances the cursor to mol-B, and so on. If any molecule fails, the compound stops. Non-linear compounds (one molecule blocking multiple) are rejected.

### Step Lifecycle

```
open → in_progress → closed
```

Additional transitions used by the runner:

```
in_progress → blocked       (agent marks step as blocked)
in_progress → deferred      (agent defers step)
closed      → open          (Inspector reopens on verification failure)
blocked     → open          (Inspector reopens, vote below threshold)
deferred    → open          (Inspector reopens, vote below threshold)
```

---

## The Workflow

### Overview

| Phase | Who | What |
|-------|-----|------|
| **Plan** | You | Write a PRD or feature plan |
| **Spec** | Agent + You | Agent generates spec, you review via `<review>` tags |
| **Pour** | Agent | Break spec into granular molecules with acceptance criteria |
| **Loop** | Runner | Autonomous execution: work → inspect → merge → next |

### 1. Install

Run the install skill to set up Choo Choo in the project. Installs the `choochoo` Python package, copies formula files to `.beads/formulas/`, creates `.choochoo/` spec directory, and injects Beads/Choo Choo instructions into `CLAUDE.md` and `AGENTS.md`.

### 2. Spec (Optional)

Generate a structured task breakdown from a plan. Output: `.choochoo/{name}.spec.md` with YAML frontmatter + XML task tags. Each task has `id`, `priority`, `category`, `steps`, `test_steps`, `<review>`.

The `<review>` tag controls approval: empty = ready to pour, content = needs revision. Iterate on the spec until all reviews are empty.

### 3. Pour

Create molecules from ready tasks. The agent generates a batch script (`.choochoo/pour-tasks.sh`) that:

- Creates molecules via `bd mol pour` with acceptance criteria
- Chains them into a linear compound with `bd dep add` dependencies
- Archives the spec after all tasks are poured

### 4. Run

```bash
choochoo
```

The runner picks the next unblocked molecule, creates a worktree, launches an agent, verifies the result, merges the work, and moves to the next molecule.

---

## The Runner

### Permissions

All backends are launched in dangerous/YOLO permissions mode by default. This is the one setting that Choo Choo overrides — the agent runs fully autonomous with no interactive permission prompts:

| Backend | Flag |
|---------|------|
| Claude Code | `--dangerously-skip-permissions` |
| Cursor | `--force` |
| Codex | `codex exec` (full-auto by default) |

The worktree provides isolation — the agent can only damage its own copy.

### Execution Flow

1. **Pick compound** — queries `bd ready` for the next unblocked molecule
2. **Create worktree** — `git worktree add` for agent isolation
3. **Launch agent** — starts the agent subprocess with molecule root ID as prompt
4. **Agent works** — agent reads task via `bd show`, works through steps, closes each with `bd close`
5. **Inspector** — runs verification checks (acceptance criteria + global checks)
6. **Refinery** — merges worktree branch into feature branch (`--ff-only`), closes root bead, removes worktree
7. **Next** — advances compound cursor to next molecule
8. **Cleanup** — tombstones all completed molecules (on full compound success)

### Handoff

When the agent's context window fills up, the `PreCompact` hook signals the runner via `kill -USR1 $CHOOCHOO_RUNNER_PID`. The runner kills the agent and relaunches with the same molecule root ID. The new agent queries `bd ready` and picks up where the previous one left off — completed steps are already closed in the DB.

Handoffs are unlimited. No state saving needed — the Beads DB IS the state.

**Note:** Codex has no hook system, so handoff is not supported. Codex agents must complete their work in a single session or hit the timeout.

### Inspector

Runs after agent exit when all steps are closed or a step is blocked.

**On completion (all steps closed):**

1. Run verification commands (global checks from config first, then per-molecule acceptance criteria). Each command runs via `sh -c`. Fails on first non-zero exit.
2. Pass → proceed to Refinery
3. Fail → reopen steps closed this session, inject the exact verification error (command, exit code, stdout, stderr) into the root bead's comments, then retry with a fresh agent
4. After `--max-retries` retries → reject molecule, stop compound

**On blocked/deferred step:**

1. Record a vote for the molecule
2. Votes < threshold → reopen step, retry
3. Votes >= threshold → accept as genuinely stuck, stop compound

### Refinery (Merge Gate)

After Inspector passes:

1. `git merge --ff-only <worktree-branch>` — fast-forward into feature branch
2. Close molecule root bead (note: bd >= 0.57 auto-closes the root when all steps close; the runner's explicit close is a no-op in this case but ensures the root is closed with reason "merged")
3. Remove worktree and delete branch (unless `--keep-worktrees`)

If merge fails (feature branch diverged) → fatal, compound stops. Worktree left in place for manual conflict resolution.

### Exit Diagnosis

| Exit | Bead State | Diagnosis | Action |
|------|-----------|-----------|--------|
| SIGUSR1 | Steps remaining | **Handoff** | Relaunch same molecule |
| Exit 0 | All steps closed\* | **Completion** | Inspector |
| Exit 0 | Step blocked/deferred | **Blocked** | Inspector (vote) |
| Exit 0 | Steps remaining, none blocked | **Unexpected** | Stop compound |
| Timeout | Any | **Timeout** | Stop compound |
| Non-zero | Any | **Crash** | Stop compound |

\* "All steps closed" also checks close reasons for failure keywords (`blocked`, `escalated`, `deferred`, `abandoned`, `error`, `timeout`). If any step was closed with a failure keyword, routes to **Blocked** (vote handling), not Completion.

### CLI Options

```
choochoo [compound]
  --keep-worktrees         Retain worktrees after success
  --never-keep-worktrees   Remove worktrees even on failure
  --log-dir <path>         Override log directory
  --quiet-agent            Suppress agent activity output
  --agent-args <args>      Extra args for agent backend
  --recover                Allow claiming in_progress molecules
  --timeout <duration>     Per-agent timeout (seconds)
  --backend <name>         Agent backend (claude, cursor, codex)
  --max-retries <n>        Inspector retries before rejecting (default: 3)
  --block-threshold <n>    Block votes before accepting as stuck (default: 2)
```

---

## Beads Commands

Quick reference for the `bd` CLI.

### Task Management

| Command | Description |
|---------|-------------|
| `bd show <id> --json` | Read bead details (title, description, status, acceptance criteria) |
| `bd show --current --json` | Show the active issue without specifying an ID (v0.58+) |
| `bd comments <id> --json` | List comments on a bead (includes verification errors) |
| `bd comments add <id> "text"` | Add a comment to a bead |
| `bd ready --json` | Find next unblocked, unassigned bead |
| `bd ready --mol <root-id> --json` | Find next ready step in a molecule |
| `bd update <id> --status <status>` | Change bead status |
| `bd update <id> --claim` | Atomically set assignee + in_progress |
| `bd close <id>` | Mark bead as closed |
| `bd close <id> --reason "text"` | Close with a reason |
| `bd reopen <id>` | Reopen a closed bead |
| `bd create "title" --description "..."` | Create a new bead |
| `bd delete <id>` | Tombstone a bead |
| `bd purge` | Delete closed ephemeral beads (wisps) to reclaim storage (v0.58+) |

### Molecule Operations

| Command | Description |
|---------|-------------|
| `bd mol pour <formula> --var key="val"` | Create molecule from formula |
| `bd mol last-activity <mol-id>` | Show most recent activity timestamp (v0.58+) |
| `bd dep add <target> <blocker> --type blocks` | Add dependency |
| `bd formula list` | List available formulas |
| `bd children <id> --json` | List child beads of a parent |

### Agent Memory (v0.58+)

| Command | Description |
|---------|-------------|
| `bd remember "key" "value"` | Store persistent knowledge that survives sessions |
| `bd recall "key"` | Retrieve remembered knowledge |
| `bd memories` | List all stored memories |
| `bd forget "key"` | Remove a stored memory |

### Diagnostics (v0.58+)

| Command | Description |
|---------|-------------|
| `bd doctor --agent` | AI agent diagnostics for automated health checks |
| `bd doctor validate` | Dolt-native conflict detection for data integrity |
| `bd doctor --fix` | Automated repair for detected issues |
| `bd preflight --check` | Pre-push validation aligned with CI checks |

### Status Values

`open`, `in_progress`, `blocked`, `deferred`, `closed`, `tombstone`

---

## Configuration

Configuration is loaded from TOML files. CLI flags override config file values.

### Config File Locations

1. `~/.choochoo/config.toml` (global / user-level)
2. `.choochoo/config.toml` (project-local, takes precedence)

### Top-Level Fields

| Field | Type | Default | CLI Flag | Description |
|-------|------|---------|----------|-------------|
| `backend` | string | `"claude"` | `--backend` | Agent backend (`claude`, `codex`, `cursor`) |
| `keep_worktrees` | bool | `false` | `--keep-worktrees` | Retain worktrees after success |
| `never_keep_worktrees` | bool | `false` | `--never-keep-worktrees` | Remove worktrees even on failure |
| `log_dir` | string | `null` | `--log-dir` | Override session log directory |
| `quiet_agent` | bool | `false` | `--quiet-agent` | Suppress agent activity output |
| `agent_args` | string | `null` | `--agent-args` | Extra CLI arguments for agent backend |
| `recover` | bool | `false` | `--recover` | Allow claiming in_progress molecules |
| `timeout` | int | `null` | `--timeout` | Per-agent timeout in seconds |
| `max_retries` | int | `3` | `--max-retries` | Inspector retries before rejecting |
| `block_threshold` | int | `2` | `--block-threshold` | Block votes before accepting as stuck |

### `[backends.<name>]`

Per-backend CLI argument configuration.

```toml
[backends.claude]
args = ["--model", "claude-opus-4-6"]

[backends.codex]
args = ["--model", "gpt-5.3-codex"]

[backends.cursor]
args = []
```

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `args` | list[string] | `[]` | CLI arguments forwarded to the backend subprocess |
| `output_timeout` | int | `null` | Cursor-only: seconds before killing silent subprocess |

### `[verification]`

Global verification checks run after every molecule completion, in addition to the per-molecule acceptance criteria.

```toml
[verification]
checks = ["uv run pytest -q", "uv run mypy src/"]
max_retries = 3
enabled = true
timeout = 120.0
```

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `checks` | list[string] | `[]` | Shell commands run after every molecule (each via `sh -c`) |
| `max_retries` | int | `3` | Retry attempts on verification failure |
| `enabled` | bool | `true` | Whether post-iteration verification is enabled |
| `timeout` | float | `120.0` | Timeout in seconds for each verification command |

### Acceptance Criteria

Verification commands set on the root bead via `bd update --acceptance`. Each line is a shell command passed to `sh -c`; the check passes if exit code is 0.

Only use CI commands — test suites, linters, type checkers, build steps. Do NOT use file-existence checks (`test -f`), grep, or anything outside of running CI.

```
uv run pytest tests/test_auth.py -q
uv run mypy src/auth/ --no-error-summary
uv run ruff check src/auth/
```

### Example Config

```toml
backend = "claude"

[backends.claude]
args = ["--model", "claude-opus-4-6", "--effort", "high"]

[verification]
checks = ["uv run pytest -q"]
max_retries = 3
```

---

## Plugin Specification

The plugins provide three skills/commands: **install**, **spec**, and **pour**. These are executed by the agentic coding tool (Claude Code, Codex, Cursor), not the runner.

### Install

Sets up Choo Choo in a project:

1. Verifies prerequisites (`bd` >= 0.58.0, Python 3.10+)
2. Initializes beads (`bd init`)
3. Installs the `choochoo` Python package
4. Copies formula files to `.beads/formulas/`
5. Creates `.choochoo/` spec directory
6. Injects Choo Choo section into `CLAUDE.md` and `AGENTS.md`

### Spec

Generates or refines a structured specification:

| Mode | Trigger | Behavior |
|------|---------|----------|
| Generate | Target spec does not exist | Gathers codebase context, generates spec from plan |
| Refine | Spec has non-empty `<review>` tags | Processes review feedback, updates tasks, increments iteration |
| Prompt | Spec has empty `<review>` tags | Asks whether to regenerate, continue reviewing, or pour |

### Pour

Creates molecules from ready spec tasks:

1. Parses spec for ready tasks (empty `<review>` tags)
2. Breaks each spec task into 5-10 granular implementation molecules
3. Generates acceptance criteria (CI commands only)
4. Generates a batch script (`.choochoo/pour-tasks.sh`) — pouring via script is mandatory
5. Chains all molecules into a single linear compound
6. Archives spec after successful pour

---

## Troubleshooting

### Inspector Rejects (Verification Failure)

**Symptom:** Agent completes all steps, but acceptance criteria fail. Runner retries up to `--max-retries` times, then rejects.

**Fix:**
- Check the acceptance criteria: `bd show <root-id> --json`
- Check what failed: `bd comments <root-id> --json`
- Worktree is left in place — inspect the code manually

### Merge Conflicts

**Symptom:** Refinery fails with "Not possible to fast-forward."

**Cause:** Feature branch diverged. Common causes:
- Another molecule merged first, moving the target branch forward
- A stale `choochoo/<mol-id>` branch from a previous failed run was reused instead of creating a fresh one (most common when retrying after a failure — removing the worktree directory does NOT delete the branch)

**Fix (manual resolve):**
- Worktree is left in place at `.choochoo/worktrees/<mol-id>`
- Resolve the conflict manually in the worktree
- Merge and close the root bead: `bd close <root-id> --reason "merged"`

**Fix (nuclear — start the molecule over):**
```bash
# Remove worktree AND the stale branch
git worktree remove .choochoo/worktrees/<mol-id> --force
git branch -D choochoo/<mol-id>
git worktree prune

# Reopen the molecule so it can be claimed again
bd reopen <mol-id>
bd children <mol-id> --json | jq -r '.[].id' | xargs -I{} bd reopen {}
bd update <mol-id> --assignee ""

# Re-run (fresh worktree + fresh branch from current target HEAD)
choochoo
```

### Crash Recovery

**Symptom:** Runner or agent crashed mid-molecule. Root bead is `in_progress`, worktree exists.

**Fix:**
```bash
choochoo --recover
```

This allows claiming `in_progress` molecules. The runner skips worktree creation (already exists) and launches a fresh agent that picks up remaining steps.

### Full Reset

**Symptom:** Molecule is in a bad state — agent closed the root bead, merge failed, worktree left behind, `--recover` can't find it.

**Fix:**
```bash
# 1. Remove worktree and branch
git worktree remove .choochoo/worktrees/<mol-id> --force
git branch -D choochoo/<mol-id>

# 2. Reopen root bead and all steps
bd reopen <mol-id>
bd children <mol-id> --json | jq -r '.[].id' | xargs -I{} bd reopen {}

# 3. Clear assignee so bd ready can find it again
bd update <mol-id> --assignee ""

# 4. Run WITHOUT --recover (bead is now open, not in_progress)
choochoo
```

### Blocked Steps

**Symptom:** Agent marks a step as blocked. Runner retries with fresh agents. After `--block-threshold` votes, accepts as genuinely stuck.

**Fix:**
- Check the bead comments: `bd comments <step-id> --json`
- Address the underlying issue
- Reopen the step: `bd update <step-id> --status open`
- Re-run with `choochoo --recover`

### No Work Available

**Symptom:** Runner exits with "No work available."

**Causes:**
- No molecules poured yet → run the pour skill
- All molecules already claimed → check with `bd ready --json`
- All molecules complete → pour new work

---

## Contributor Notes

Use `just` for development:

```shell
Available recipes:
    check        # lint and unit tests
    fmt *ARGS    # format code
    install      # install choochoo globally
    lint *ARGS   # mypy and check formatting
    test *ARGS   # unit tests
```

### Debugging

Use `LOGLEVEL={info,debug,warn,error}` for logging:

```bash
LOGLEVEL=debug choochoo 2> debug.log
```

### My Setup

- Run Ubuntu 24.04 VM with a shared folder between host and guest using Parallels Desktop
- Use passwordless sudo to allow the agents to install packages libraries
- Keep MacBook open (or use Clamshell Mode) and combine with [coke](https://github.com/maltekliemann/coke) to avoid sleep
