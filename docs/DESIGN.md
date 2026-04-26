> 🚂 Choo! Choo! - hits you like a freight train!

## Table of Contents

- [Overview](#overview)
  - [What is Choo Choo?](#what-is-choo-choo)
  - [Technology](#technology)
- [Architecture and Behavior (Runner)](#architecture-and-behavior-runner)
  - [Beads DB](#beads-db)
    - [Definitions](#definitions)
    - [Formulas & Molecules](#formulas--molecules)
      - [Shiny (workflow)](#shiny-workflow)
      - [Rule of Five (expansion) - Gas Town reference only!](#rule-of-five-expansion---gas-town-reference-only)
      - [Shiny-Enterprise (workflow + expansion) - Gas Town reference only!](#shiny-enterprise-workflow--expansion---gas-town-reference-only)
      - [Mol-Polecat-Work - Gas Town reference only!](#mol-polecat-work---gas-town-reference-only)
    - [Molecule Lifecycle](#molecule-lifecycle)
      - [Happy Path](#happy-path)
      - [Step State Transitions](#step-state-transitions)
      - [Failure States](#failure-states)
    - [Task Ordering](#task-ordering)
    - [Compounds](#compounds)
    - [Context Injection](#context-injection)
      - [Gas Town (for reference only!)](#gas-town-for-reference-only)
      - [Available Agent Hooks](#available-agent-hooks)
    - [The Pour](#the-pour)
  - [The Command Line Interface](#the-command-line-interface)
  - [The Config Interface](#the-config-interface)
  - [Runner Output](#runner-output)
    - [Happy Path](#happy-path-1)
    - [Handoff (Agent Context Full Mid-Molecule)](#handoff-agent-context-full-mid-molecule)
    - [Failure: Inspector Rejects (Max Retries)](#failure-inspector-rejects-max-retries)
    - [Failure: Merge Conflict (Refinery Rejects)](#failure-merge-conflict-refinery-rejects)
    - [Failure: Agent Blocked (Vote Threshold)](#failure-agent-blocked-vote-threshold)
  - [Logging](#logging)
  - [The Runner Loop](#the-runner-loop)
    - [1. Picking a Compound](#1-picking-a-compound)
    - [2. Working a Molecule](#2-working-a-molecule)
    - [3. Inspector](#3-inspector)
    - [4. Refinery (Merge Gate)](#4-refinery-merge-gate)
    - [5. Next Molecule](#5-next-molecule)
    - [6. Cleanup](#6-cleanup)
    - [Vista: Handoff](#vista-handoff)
  - [Runner Paths — Every Route Through a Run](#runner-paths--every-route-through-a-run)
    - [Path 1 — Happy Path (Single Molecule)](#path-1--happy-path-single-molecule)
    - [Path 2 — Happy Path (Multi-Molecule Compound)](#path-2--happy-path-multi-molecule-compound)
    - [Path 3 — Handoff (Agent Context Full)](#path-3--handoff-agent-context-full)
    - [Path 4 — Inspector Retry → Success](#path-4--inspector-retry--success)
    - [Path 5 — Inspector Reject (Max Retries Exhausted)](#path-5--inspector-reject-max-retries-exhausted)
    - [Path 6 — Block Vote → Retry Success](#path-6--block-vote--retry-success)
    - [Path 7 — Block Vote → Threshold Reached](#path-7--block-vote--threshold-reached)
    - [Path 8 — Merge Conflict (Refinery Rejects)](#path-8--merge-conflict-refinery-rejects)
    - [Path 9 — Agent Timeout](#path-9--agent-timeout)
    - [Path 10 — Agent Crash (Non-Zero Exit)](#path-10--agent-crash-non-zero-exit)
    - [Path 11 — Unexpected Exit](#path-11--unexpected-exit)
    - [Path 12 — Crash Recovery (`--recover`)](#path-12--crash-recovery---recover)
    - [Path 13 — Handoff + Blocked Step](#path-13--handoff--blocked-step)
    - [Path 14 — Handoff + Verification Failure](#path-14--handoff--verification-failure)
    - [Path 15 — Multiple Handoffs](#path-15--multiple-handoffs)
    - [Path 16 — Deferred Step (via status)](#path-16--deferred-step-via-status)
    - [Path 17 — `bd ready` Returns Nothing](#path-17--bd-ready-returns-nothing)
    - [Exit Diagnosis Table](#exit-diagnosis-table)
  - [Creating Beads (Plugin)](#creating-beads-plugin)
    - [Epics vs Molecules](#epics-vs-molecules)
    - [Two Approaches](#two-approaches)
      - [Approach A: Human Input → Spec → Beads](#approach-a-human-input--spec--beads)
      - [Approach B: Human Input → Beads (Direct Pour)](#approach-b-human-input--beads-direct-pour)
    - [Plugin Architecture](#plugin-architecture)
      - [Backend Differences](#backend-differences)
      - [Syncing Mechanism](#syncing-mechanism)
      - [Commands](#commands)
- [Technical Description](#technical-description)
  - [Coding Guidelines](#coding-guidelines)
    - [Tooling](#tooling)
    - [Domain](#domain)
    - [Application](#application)
    - [Adapters](#adapters)
    - [Infrastructure](#infrastructure)
      - [CLI Implementation](#cli-implementation)
    - [General Rules](#general-rules)
  - [Domain Models](#domain-models)
  - [Workflows](#workflows)
  - [Adapters](#adapters-1)
    - [Shell Adapter](#shell-adapter)
    - [Beads DB Adapter](#beads-db-adapter)
    - [Git Adapter](#git-adapter)
    - [Backend](#backend)
    - [Testing](#testing)
      - [Coverage](#coverage)
      - [Three Test Tiers](#three-test-tiers)
      - [Domain Unit Tests](#domain-unit-tests)
      - [Application Unit Tests](#application-unit-tests)
      - [End-to-End Tests](#end-to-end-tests)
    - [Example: Adding User Authentication to a Flask App](#example-adding-user-authentication-to-a-flask-app)
      - [1. Install](#1-install)
      - [2. Spec](#2-spec)
      - [3. Review](#3-review)
      - [4. Pour](#4-pour)
      - [5. Run](#5-run)
      - [What a Bead Looks Like](#what-a-bead-looks-like)
      - [Granularity](#granularity)

---

# About This Document

This PRD describes **Choo Choo v1.0**, a ground-up rewrite. All specifications, architecture, and behavior described herein refer to v1.0.

## Reference Materials (`extern/`)

The `extern/` directory contains reference materials that informed the design of Choo Choo v1.0. **These files are read-only and must not be modified during implementation.** All line-number references in this PRD point to files in `extern/`.

| Path | Description |
|------|-------------|
| `extern/beads/` | Source code and documentation for **Beads (bd)**, a distributed, git-backed graph issue tracker for AI agents written in Go. Beads provides the persistent task/issue storage layer that Choo Choo builds on. |
| `extern/choochoo-v0.1/` | Source code for **Choo Choo v0.1**, the original Python-based Ralph coding toolset by MJ Meyer. Translates PRDs into autonomous agent work via a Plan → Spec → Pour → Loop pipeline. This is the predecessor to v1.0. |
| `extern/gas-town-blog.md` | Steve Yegge's blog post introducing **Gas Town**, a multi-agent orchestration system. Covers the seven worker roles, the MEOW stack, the GUPP principle, and Nondeterministic Idempotence. |
| `extern/gastown/` | Source code and documentation for **Gas Town (gt CLI)**, the full multi-agent orchestration system written in Go. Manages coordinated Claude Code agents on isolated git worktrees with Beads-backed work state, tmux UI, and molecule-based workflows. |
| `extern/gastown-deep-dive.md` | Comprehensive technical reference for Gas Town's architecture: MEOW stack layers, Beads DB design, polecat lifecycle, context injection hooks, dependency system, patrols, and plugins. |

---

# Overview

> Code by agent, review by human

- Ernest Hemingway, allegedly

## What is Choo Choo?

**Choo! Choo!** is a [Ralph Wiggum Toolset](https://ghuntley.com/ralph/) based on [Choo Choo Ralph by MJ Meyer](https://github.com/mj-meyer/choo-choo-ralph) and [Gas Town](https://github.com/steveyegge/gastown).

**Choo! Choo!** uses some of Gas Town's primitives, but the goal is to keep it lightweight. It acts as a runner for developers at level 4 or 5 on [Yegge's Dev Evolution To AI Scale](https://steve-yegge.medium.com/welcome-to-gas-town-4f25ee16dd04) - wide agent usage, YOLO mode, may or may not look at code, but not multi-agent orchestration.

The original Choo Choo Ralph [051ee8](https://github.com/mj-meyer/choo-choo-ralph/commit/051ee8bc620d3f59fc0e4e1b149ef482eeeff64c) follows the following thesis:

> Most autonomous coding setups fall into two traps:
>
> **Too simple** — Run Claude in a loop, hope for the best, watch it spiral when something breaks
> **Too complex** — Build elaborate orchestration that's harder to debug than the code it writes
>
> [...]
>
> The thesis: Simple loop + structured workflows + persistent memory = autonomous coding that actually works.

**Choo! Choo!** simplifies the design further, taking cues from Gas Town:

- **Dedicated runner** - No more janky shell scripts
- **Merge gate** - Hard requirements before merging work
- **Agentic coding tool abstraction** - Multi-backend support (see below for list of supported ACTs)

The flow is simplified to two steps:

- **Pour** - Write tasks into the task DB
- **Loop** - Run agents to complete the tasks

In Gas Town's language, we simplify to two roles: Mayor and Polecats. The goal is to drop the elaborate design of Gas Town and make something that works on a smaller scale.

- **Ideal for overnight work** - Write the tests, go to bed, review 20k lines of code in the morning
- **Cost effective** - Don't smash multiple Claude Code MAX x20 subscriptions in a day
- **More control** - For people who still read the code that they write

**Choo! Choo!** works best if you plan to do Human reviews **and** already have a clear specification. If you don't have a clear spec, it will be easier to develop the code on the fly using a typical Human-in-the-Loop Level 4 approach.

## Technology

- Dedicated CLI Runner (written in Python)
- Beads as Task DB, formulas (TOML) define the workflow
- Git worktrees for agent isolation
- Backend adapter contract per agent (Claude, Codex, Cursor), beads poured via plugin
- `just` as task runner (`just test`, `just lint`, `just e2e --backend=claude`)
- Standard Python tooling (`uv`, etc.)

---

# Architecture and Behavior (Runner)

## Beads DB

The Beads DB serves as Task DB.

### Definitions

A _bead_ is an issue struct with the following fields:

- **Core:** `id`, `title`, `description`, `design`, `acceptance_criteria`, `notes`, `spec_id`
- **Status/workflow:** `status`, `priority`, `issue_type`
- **Assignment:** `assignee`, `owner`, `estimated_minutes`
- **Timestamps:** `created_at`, `created_by`, `updated_at`, `closed_at`, `close_reason`, `closed_by_session`, `due_at`, `defer_until`
- **External:** `external_ref`, `source_system`
- **Metadata:** `metadata` (arbitrary JSON), `labels`, `dependencies`, `comments`
- **Flags:** `ephemeral`, `pinned`, `is_template`
- **Agent identity:** `hook_bead`, `role_bead`, `agent_state`, `last_activity`, `role_type`, `rig`
- **Molecule:** `mol_type`, `bonded_from`, `source_formula`, `source_location`
- **Gates:** `await_type`, `await_id`, `timeout`, `waiters`
- **Events:** `event_kind`, `actor`, `target`, `payload`
- **Tombstone:** `deleted_at`, `deleted_by`, `delete_reason`, `original_type`
- **Compaction:** `compaction_level`, `compacted_at`, `compacted_at_commit`, `original_size`
- **HOP:** `creator`, `validations`, `quality_score`, `crystallizes`
- **Slots:** `holder`
- **Work type:** `work_type` (`mutex` | `open_competition`)

Built-in issue types: `bug`, `feature`, `task`, `epic`, `chore`, `decision`, `event`

Custom types (Gas Town additions, not built into `bd`): `molecule`, `gate`, `convoy`, `merge-request`, `slot`, `agent`, `role`, `rig`, `message`

Statuses: `open`, `in_progress`, `blocked`, `deferred`, `closed`, `tombstone`, `pinned`, `hooked`

They come in the following types:

- **Bead:** An issue struct in `bd`. `id`, `title`, `status`, `description`, `type`. The base unit. Everything else is just a bead with certain fields set.
- **Epic:** A bead with `issue_type: "epic"`. Children linked via `parent-child` dependencies. Nothing more.
- **Molecule:** A root bead + child beads (steps) linked via `parent-child` dependencies. Steps have `needs` fields for ordering. Has optional `mol_type` field (`swarm`/`patrol`/`work`). Created by cooking a formula into a protomolecule, then pouring it.
- **Wisp:** A bead with `Ephemeral=true`. Not exported to JSONL, not synced via git. Used for patrol cycles and throwaway work.
- **Step bead:** A child bead of a molecule. Just a regular bead with a parent pointer and `needs` dependencies on siblings. The naming convention `root-id.1`, `root-id.2` etc. is convention, not enforced.

A _formula_ is a TOML file defining workflow steps. Gets "cooked" into a protomolecule, then "poured" into real beads. A _protomolecule_ is an intermediate template created from cooking a formula. Read-only, marked `IsTemplate=true`. Poured or wisped to create actual molecules.

We will only use molecules and (step) beads.

### Formulas & Molecules

A _formula_ defines the workflow steps that make up a molecule. There are two relevant formula types:

- **Workflow formula:** Defines a sequence of steps with `needs` dependencies. When poured, each step becomes a step bead under a root bead.
- **Expansion formula:** A template that replaces a single step with multiple steps. Used via `compose.expand` in another formula.

#### Shiny (workflow)

Source: `gastown/internal/formula/formulas/shiny.formula.toml`

The canonical "right way" workflow: design before you code, review before you ship, test before you submit.

5 steps: `design` → `implement` → `review` → `test` → `submit`

Each step has a `needs` dependency on the previous. The `submit` step is the only one that mentions committing: "Commit with clear message. Follow your role's git workflow for landing code."

#### Rule of Five (expansion) - Gas Town reference only!

Source: `gastown/internal/formula/formulas/rule-of-five.formula.toml`

An expansion formula with 5 template steps: `{target}.draft` → `{target}.refine-1` → `{target}.refine-2` → `{target}.refine-3` → `{target}.refine-4`

When applied to a step (e.g. `implement`), it **replaces** that step with 5 steps at the same level (flat, not nested). The `{target}` placeholder is substituted with the original step's ID.

No git or commit instructions — those come from later workflow steps.

#### Shiny-Enterprise (workflow + expansion) - Gas Town reference only!

Source: `gastown/internal/formula/formulas/shiny-enterprise.formula.toml`

Extends `shiny` and expands the `implement` step with rule-of-five:

```toml
extends = ["shiny"]
[compose]
[[compose.expand]]
target = "implement"
with = "rule-of-five"
```

Result: `design` → `implement.draft` → `implement.refine-1` → `implement.refine-2` → `implement.refine-3` → `implement.refine-4` → `review` → `test` → `submit` (9 steps total).

Note: Shiny-enterprise was never actually poured in Gas Town. It exists as a formula definition but all real Gas Town work used hand-created epics.

#### Mol-Polecat-Work - Gas Town reference only!

Source: `gastown/internal/formula/formulas/mol-polecat-work.formula.toml`

Gas Town's full 10-step polecat workflow. Includes Gas Town-specific steps (`gt done`, `gt mail`, sandbox cleanup, MR submission) that don't apply to Choo! Choo!. Referenced here for understanding how a production formula looks, not as something to reuse directly.

### Molecule Lifecycle

A molecule uses three statuses: `open`, `in_progress`, `closed`.

#### Happy Path

1. **Pour** — `bd mol pour` creates the root bead and all step beads. Everything starts `open`. Step ordering is encoded via `blocks` dependencies between siblings (step 1 blocks step 2, step 2 blocks step 3, etc.).
2. **Claim** — The runner claims the root bead: `bd update <root> --claim` (atomically sets `assignee = ralph-choochoo` and `status = in_progress`). Step beads stay `open`.
3. **Work** — The agent works through steps sequentially:
   - Picks the first ready step (`bd ready --mol <root> --json`)
   - Claims it (`bd update <step> --status in_progress`)
   - Does the work described in the step bead
   - Closes the step (`bd close <step>`)
   - `blocked_issues_cache` rebuilds → next step becomes unblocked
   - Repeat until no more ready steps
4. **Complete** — All steps are closed. The root bead must be closed: `bd close <root>`

#### Step State Transitions

Beads has 8 statuses: `open`, `in_progress`, `blocked`, `deferred`, `closed`, `tombstone`, `pinned`, `hooked`. Beads does NOT enforce transition rules — any status can be set to any other status (except `tombstone`, which requires `bd delete`). It's up to the caller.

Happy path:

```
open → in_progress → closed
```

Choochoo also uses:

```
in_progress → blocked     (agent marks step as blocked)
in_progress → deferred    (agent defers step)
closed      → open        (Inspector reopens on verification failure)
blocked     → open        (Inspector reopens, vote below threshold)
deferred    → open        (Inspector reopens, vote below threshold)
```

`pinned`, `hooked`, and `tombstone` are not used by choochoo.

- Closing a step does NOT affect the parent root bead. The root stays `in_progress`.
- Closing the root does NOT cascade to children. (Children should already be closed.)
- The `blocked_issues_cache` is rebuilt on every close and every status change. This is how step ordering works — step N+1 is blocked until step N closes.

#### Failure States

Beads has no `failed` or `error` status. Failure is expressed through close reasons (free text) and the state beads are left in.

**Crashed molecule:** Root bead is `in_progress`. Some steps `closed`, current step `in_progress`, remaining steps `open` (blocked by unclosed predecessors).

**Abandoned molecule:** Root bead closed with a failure close reason (e.g. `"abandoned"`, `"escalated"`). Steps may be in any state.

**Blocked/deferred step:** Step is in `blocked` or `deferred` status. The Inspector handles retries via vote threshold — see [Inspector](#3-inspector).

**Close reasons:** Free text on `bd close --reason "..."`. The `conditional-blocks` dependency type recognizes failure keywords (`failed`, `rejected`, `abandoned`, `error`, `timeout`, `wontfix`, `won't fix`, `cancelled`, `canceled`, `blocked`, `aborted`). `conditional-blocks` means "unblock me only if the blocker fails" — if the blocker closes WITH a failure keyword, the dependent unblocks; if the blocker closes without one, the dependent stays blocked (`blocked_cache.go:157-179`). For v1 we use plain `blocks` (unblocks on any close regardless of reason).

### Task Ordering

Molecules are poured independently by `bd mol pour`. By default, they have no cross-molecule dependencies, so `bd ready` surfaces all of them at once. The old runner executed them in pour order by accident (same priority + SQLite rowid ordering + `LIMIT 1`).

To guarantee execution order, chain molecules with `blocks` dependencies after pouring:

```bash
# Pour molecules
bd mol pour choochoo --var title="Set up auth"      # → proj-mol-aaa
bd mol pour choochoo --var title="Add login form"   # → proj-mol-bbb
bd mol pour choochoo --var title="Add dashboard"    # → proj-mol-ccc

# Chain them: bbb waits for aaa, ccc waits for bbb
bd dep add proj-mol-bbb proj-mol-aaa --type blocks
bd dep add proj-mol-ccc proj-mol-bbb --type blocks
```

Now `bd ready` only surfaces `proj-mol-aaa`. When the runner closes it, `proj-mol-bbb` unblocks. And so on.

This works because:

- `bd ready` filters by `blocked_issues_cache` (`ready.go:196-198`)
- The cache is rebuilt on every status change and dependency change (`blocked_cache.go`)
- The `blocks` dependency type works between any two beads regardless of molecule boundaries — 142 real cross-epic `blocks` dependencies exist in Gas Town's data
- The runner query already respects this: `AND i.id NOT IN (SELECT issue_id FROM blocked_issues_cache)` (`ready.go`)

For unordered execution (A and B in any order, then C after both):

```bash
# No dep between aaa and bbb — they are unordered (runner still processes sequentially)
bd dep add proj-mol-ccc proj-mol-aaa --type blocks
bd dep add proj-mol-ccc proj-mol-bbb --type blocks
```

### Compounds

A _compound_ is a linear dependency chain of molecules. **Choo! Choo!** can handle one compound at a time. There is no concurrency.

By definition, only one molecule of each compound is unblocked at each point in time. The cursor of a compound is this molecule.

The cursor ID of a compound is the ID of this molecule.


### Context Injection

The agent's context comes from three categories of information, injected via four sources:

| Category | Content | Source | Who writes it | Lifetime |
|----------|---------|--------|---------------|----------|
| **A — Beads/Choo Choo operations** | How to use `bd` commands (`bd ready`, `bd close`, `bd show`), the molecule work loop, step lifecycle, handoff behavior | **CLAUDE.md / AGENTS.md** | Install command (generated), human may customize | Permanent, applies to all Choo Choo work |
| **B — Workflow phases** | Generic phase instructions: "Design the feature", "Review implementation", "Commit with clear message", step ordering | **Step bead descriptions** | Formula, materialized at pour time | Per-step |
| **C — Repository rules** | Coding standards, how to run tests, directory conventions, tool configs, architectural decisions | **CLAUDE.md / AGENTS.md** | Human, checked into git | Permanent, applies to all work |
| **D — Task context** | The specific task: what to build, requirements, constraints, domain context, acceptance criteria | **Root bead description** | Mayor plugin at pour time | Per-task |

Categories A and C both live in CLAUDE.md / AGENTS.md. This means the agent always knows how to interact with Beads regardless of which formula is used. Formulas (B) stay focused on defining workflow phases — they do not need to teach the agent how `bd` works. The root bead (D) carries the task-specific payload — the agent reads it via `bd show <mol-root-id>` to understand what to build.

This separation has a practical benefit: users can create custom formulas (e.g., skipping the `design` step, or adding a `document` step) without needing to re-include Beads operational instructions in every formula. The A-type knowledge is injected once via the install command and applies universally.

The runner passes the molecule root bead ID as the agent's prompt. The agent uses `bd show <mol-root-id> --json` to read the task description and `bd ready --mol <mol-root-id> --json` to find the next step to work on. CLAUDE.md is picked up automatically by the agent backend since it's checked into the worktree. The formula disappears after pouring — it has been materialized into beads.

Agents are one-shot. New bead → new agent. If the agent's context fills up, the `PreCompact` hook triggers a handoff (see [Handoff](#vista-handoff)). The runner relaunches with the same molecule root bead ID — the agent re-queries `bd` and picks up where the previous one left off.

#### Gas Town (for reference only!)

Gas Town uses a Claude Code `SessionStart` hook to inject context. Configured in `.claude/settings.local.json`:

```json
"SessionStart": [{"hooks": [{"type": "command", "command": "gt prime --hook"}]}]
```

When Claude starts, Claude Code runs `gt prime --hook`. That command:

1. Reads session ID from stdin — Claude Code sends `{"session_id": "uuid", "transcript_path": "/path", "source": "startup|resume"}` on stdin
2. Persists session ID to `.runtime/session_id` and sets `GT_SESSION_ID` env var
3. Detects role from cwd — `polecats/<name>/` → polecat, `witness/` → witness, etc.
4. Acquires identity lock — prevents two agents claiming same worker
5. Ensures `.beads` redirect — re-creates if `git clean` deleted it
6. Outputs role context — session metadata, role-specific instructions
7. Checks for hooked work (`checkSlungWork`) — looks for `status=hooked` beads assigned to this agent
8. If work found → prints "AUTONOMOUS WORK MODE", shows the bead, and if it has an attached molecule, shows the molecule workflow with current step
9. If molecule attached → tells agent to "work through molecule steps in order, close each step with `bd close <step-id>`, then check `bd ready`"
10. Runs `bd prime` — beads workflow context
11. Runs `gt mail check --inject` — pending mail injected

All output goes to stdout, which Claude Code captures as hook output and injects into the agent's context window. Nothing is written to a file in the worktree (except the session ID in `.runtime/`). That's what "ephemeral injection" means — it's text output from a command, not a file.

#### Available Agent Hooks

**Claude Code** hooks: `SessionStart`, `SessionEnd`, `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `UserPromptSubmit`, `PermissionRequest`, `SubagentStart`, `SubagentStop`, `PreCompact`, `Stop`, `Notification`.

**Cursor** hooks (camelCase, unlike Claude Code's PascalCase):

- Original (Cursor 1.7): `beforeSubmitPrompt`, `beforeShellExecution`, `beforeMCPExecution`, `beforeReadFile`, `afterFileEdit`, `stop`
- Added later: `sessionStart`, `sessionEnd`, `preCompact`, `afterShellExecution`, `afterMCPExecution`, `afterAgentResponse`, `afterAgentThought`

Each hook receives JSON on stdin and can run shell scripts or TypeScript/Bun scripts. Both Claude Code and Cursor support session-start and pre-compaction hooks (`SessionStart`/`PreCompact` in Claude Code, `sessionStart`/`preCompact` in Cursor), so the Gas Town pattern works on either backend.

### The Pour

See [Creating Beads](#creating-beads-plugin).


## The Command Line Interface

**Positional:**
- `<compound>`: compound cursor ID (i.e. ID of the unique unblocked molecule = cursor). Defaults to the only compound if there's exactly one unblocked molecule. Errors if ambiguous.

**Flags:**
- `--keep-worktrees`: retains worktrees and branches after successful completion
- `--never-keep-worktrees`: remove failed worktrees and branches on failure (for when the user doesn't care about inspecting failures)
- `--log-dir <path>`: override session log directory (default: `platformdirs.user_log_dir("choochoo")`)
- `--quiet-agent`: suppress agent activity output (🗣️ talking, 🔧 tool use). Runner events (🤖, 🏁, 🧪, 🏭), lifecycle, and summary still display.
- `--agent-args <args>`: extra CLI arguments forwarded to the agent backend (e.g. `--agent-args "--model opus --max-turns 50"`)
- `--recover`: allow claiming `in_progress` molecules (crash recovery)
- `--timeout <duration>`: per-agent timeout in seconds
- `--backend <name>`: which agent backend to use (options: `claude`, `cursor`, `codex`)
- `--max-retries <n>`: max Inspector retries per molecule before rejecting
- `--block-threshold <n>`: number of block/deferred votes before accepting a molecule as genuinely stuck (same mechanism for both — see [Inspector](#3-inspector))

**Note.** Recall that the default behavior with regards to worktree and branch retention is to clean up on success and retain on failure.

## The Config Interface

The config is in TOML and read from `~/.choochoo/config.toml` or `./.choochoo/config.toml`, with the latter taking precedence. Every config value has a CLI counterpart.

## Runner Output

Two independent output channels:

- **CLI display** (stdout) — pretty, real-time view of agent activity: talking, thinking, tool use, lifecycle events, Inspector results, Refinery results, token usage and cost summary. Suppressed with `--quiet-agent`.
- **Diagnostic logging** (stderr) — startup info, config tracing, warnings, errors, debug traces. Controlled by the `LOGLEVEL` environment variable (default `WARNING`).

These two channels are completely independent — adjusting `LOGLEVEL` does not affect the CLI display, and `--quiet-agent` does not affect diagnostic logging.

### Happy Path

```
🚂 Choo! Choo!

  Compound: 2 molecule(s), 5 step(s) total
  ○ proj-mol-aaa  Set up auth (3 steps)
  ○ proj-mol-bbb  Add login form (2 steps)
  📂 Logs: ~/Library/Logs/choochoo/

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

[0:00] ▶ Molecule 1/2: proj-mol-aaa — Set up auth (3 steps)
[0:01]   🌿 Worktree created: worktrees/proj-mol-aaa (branch: choochoo/proj-mol-aaa)
[0:01]   🤖 Agent started (pid: 48201)
         📂 ~/Library/Logs/choochoo/proj-mol-aaa-a1b2c3d4.ndjson
[0:08]      🗣️ I'll start by examining the existing auth module and understanding the curren...
[0:08]      🔧 Read src/auth.py
[0:09]      🔧 Read src/middleware.py
[0:15]      🗣️ Now I'll implement the JWT token validation middleware...
[0:15]      🔧 Edit src/middleware.py
[0:22]      🔧 Bash: pytest tests/test_auth.py
[0:25]      🗣️ All tests pass. Closing the step.
[0:25]      🔧 Bash: bd close step-abc1
[3:40]      🔧 Bash: bd close step-abc2
[7:10]      🔧 Bash: bd close step-abc3
[8:48]   🏁 Agent exited (8m47s, exit: 0) — 3/3 steps closed
         tokens: in=125k out=18k cache=89k — cost: $0.42
[8:48]   🧪 Inspector: ✅ passed (1/1 check)
[8:48]   🏭 Refinery: merge choochoo/proj-mol-aaa → feature/user-auth
[8:48]   🏭 ✅ Fast-forward merge succeeded
[8:48]   📝 Closed proj-mol-aaa (reason: merged)
[8:48]   🗑️  Worktree removed: worktrees/proj-mol-aaa
[8:48]   ✅ Molecule 1/2 proj-mol-aaa  8m48s

──────────────────────────────────────

[8:48] ▶ Molecule 2/2: proj-mol-bbb — Add login form (2 steps)
[8:49]   🌿 Worktree created: worktrees/proj-mol-bbb (branch: choochoo/proj-mol-bbb)
[8:49]   🤖 Agent started (pid: 48530)
         📂 ~/Library/Logs/choochoo/proj-mol-bbb-e5f6a7b8.ndjson
[8:55]      🗣️ Let me check the current login form requirements...
[8:55]      🔧 Bash: bd show proj-mol-bbb
[9:10]      🔧 Edit src/components/LoginForm.tsx
[11:40]     🔧 Bash: bd close step-def1
[12:50]     🔧 Bash: bd close step-def2
[13:21]  🏁 Agent exited (4m32s, exit: 0) — 2/2 steps closed
         tokens: in=98k out=12k cache=72k — cost: $0.31
[13:21]  🧪 Inspector: ✅ passed (1/1 check)
[13:21]  🏭 Refinery: merge choochoo/proj-mol-bbb → feature/user-auth
[13:21]  🏭 ✅ Fast-forward merge succeeded
[13:21]  📝 Closed proj-mol-bbb (reason: merged)
[13:21]  🗑️  Worktree removed: worktrees/proj-mol-bbb
[13:21]  ✅ Molecule 2/2 proj-mol-bbb  4m33s

──────────────────────────────────────

[13:21] 🪦 Cleanup: tombstoned 2 molecules

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━ 📊 Summary ━━━━━━━━━━

  ✓ proj-mol-aaa  Set up auth
  ✓ proj-mol-bbb  Add login form

  2 done, 0 failed, 0 remaining
  Tokens: in=223k out=30k cache=161k
  Total: 13m21s — $0.73
  All molecules complete
```

### Handoff (Agent Context Full Mid-Molecule)

```
[0:00] ▶ Molecule 1/2: proj-mol-aaa — Set up auth (3 steps)
[0:01]   🌿 Worktree created: worktrees/proj-mol-aaa (branch: choochoo/proj-mol-aaa)
[0:01]   🤖 Agent started (pid: 48201)
         📂 ~/Library/Logs/choochoo/proj-mol-aaa-a1b2c3d4.ndjson
[0:09]      🗣️ I'll start with the authentication setup...
[0:09]      🔧 Read src/auth.py
[0:20]      🔧 Edit src/auth.py
[2:15]      🔧 Bash: bd close step-abc1
[5:50]      🔧 Bash: bd close step-abc2
[6:33]   ♻️  Handoff (6m32s) — 2/3 steps closed, 1 remaining
         tokens: in=180k out=22k cache=95k — cost: $0.58
[6:33]   🤖 Agent relaunched (pid: 49102) — 1 step remaining
         📂 ~/Library/Logs/choochoo/proj-mol-aaa-b3c4d5e6.ndjson
[6:40]      🗣️ Picking up where the previous session left off...
[6:40]      🔧 Bash: bd ready --mol proj-mol-aaa
[8:30]      🔧 Bash: bd close step-abc3
[8:48]   🏁 Agent exited (2m15s, exit: 0) — 3/3 steps closed
         tokens: in=52k out=8k cache=38k — cost: $0.15
[8:48]   🧪 Inspector: ✅ passed (1/1 check)
[8:48]   🏭 Refinery: merge choochoo/proj-mol-aaa → feature/user-auth
         ...
```

### Failure: Inspector Rejects (Max Retries)

```
[0:00] ▶ Molecule 1/2: proj-mol-aaa — Set up auth (3 steps)
[0:01]   🌿 Worktree created: worktrees/proj-mol-aaa (branch: choochoo/proj-mol-aaa)
[0:01]   🤖 Agent started (pid: 48201)
         📂 ~/Library/Logs/choochoo/proj-mol-aaa-a1b2c3d4.ndjson
[8:48]   🏁 Agent exited (8m47s, exit: 0) — 3/3 steps closed
         tokens: in=125k out=18k cache=89k — cost: $0.42
[8:48]   🧪 Inspector: ❌ FAILED (0/1 check)
           pytest tests/: exit code 1
[8:48]   🤖 Agent retry 1/3 (pid: 48302)
[14:20]  🏁 Agent exited (5m32s, exit: 0) — 3/3 steps closed
         tokens: in=130k out=16k cache=85k — cost: $0.43
[14:20]  🧪 Inspector: ❌ FAILED (0/1 check)
           pytest tests/: exit code 1
[14:20]  🤖 Agent retry 2/3 (pid: 48410)
[19:50]  🏁 Agent exited (5m30s, exit: 0) — 3/3 steps closed
         tokens: in=125k out=14k cache=76k — cost: $0.41
[19:50]  🧪 Inspector: ❌ FAILED (0/1 check)
           pytest tests/: exit code 1
[19:50]  🤖 Agent retry 3/3 (pid: 48520)
[25:20]  🏁 Agent exited (5m30s, exit: 0) — 3/3 steps closed
         tokens: in=122k out=13k cache=74k — cost: $0.40
[25:20]  🧪 Inspector: ❌ FAILED (0/1 check)
           pytest tests/: exit code 1
[25:20]  ⚠️  Rejected: proj-mol-aaa failed after 3 retries
[25:20]  ❌ Molecule 1/2 proj-mol-aaa  25m20s

──────────────────────────────────────

[25:20] ⚠️  Compound stopped: molecule proj-mol-aaa failed
[25:20] 🪦 Cleanup: tombstoned 0 molecules
[25:20]   ⚠️  Left worktree in place: worktrees/proj-mol-aaa

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━ 📊 Summary ━━━━━━━━━━

  ✗ proj-mol-aaa  Set up auth (verification failed)
  ○ proj-mol-bbb  Add login form (blocked)

  0 done, 1 failed, 1 remaining
  Tokens: in=502k out=61k cache=324k
  Total: 25m20s — $1.66
  Stopped (molecule failed)
```

### Failure: Merge Conflict (Refinery Rejects)

```
[8:48]   🏭 Refinery: merge choochoo/proj-mol-aaa → feature/user-auth
[8:48]   🏭 ❌ Fast-forward merge failed (feature branch diverged)
[8:48]   ⚠️  Fatal: resolve conflict manually in worktrees/proj-mol-aaa
[8:48]   ❌ Molecule 1/2 proj-mol-aaa  8m48s

──────────────────────────────────────

[8:48] ⚠️  Compound stopped: merge conflict on proj-mol-aaa
[8:48] 🪦 Cleanup: tombstoned 0 molecules
[8:48]   ⚠️  Left worktree in place: worktrees/proj-mol-aaa

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━ 📊 Summary ━━━━━━━━━━

  ✗ proj-mol-aaa  Set up auth (merge conflict)
  ○ proj-mol-bbb  Add login form (blocked)

  0 done, 1 failed, 1 remaining
  Tokens: in=125k out=18k cache=89k
  Total: 8m48s — $0.42
  Stopped (merge conflict)
```

### Failure: Agent Blocked (Vote Threshold)

```
[0:00] ▶ Molecule 1/2: proj-mol-aaa — Set up auth (3 steps)
[0:01]   🌿 Worktree created: worktrees/proj-mol-aaa (branch: choochoo/proj-mol-aaa)
[0:01]   🤖 Agent started (pid: 48201)
         📂 ~/Library/Logs/choochoo/proj-mol-aaa-a1b2c3d4.ndjson
[3:14]   🏁 Agent exited (3m13s, exit: 0) — 1/3 steps closed, 1 blocked
         tokens: in=35k out=5k cache=22k — cost: $0.12
[3:14]   🧪 Inspector: step marked blocked by agent
[3:14]   ⚠️  Block vote 1/3 — retrying with fresh agent
[3:14]   🤖 Agent retry 2/3 (pid: 48302)
[5:02]   🏁 Agent exited (1m48s, exit: 0) — 1/3 steps closed, 1 blocked
         tokens: in=30k out=4k cache=19k — cost: $0.11
[5:02]   🧪 Inspector: step marked blocked by agent
[5:02]   ⚠️  Block vote 2/3 — retrying with fresh agent
[5:02]   🤖 Agent retry 3/3 (pid: 48410)
[6:50]   🏁 Agent exited (1m48s, exit: 0) — 1/3 steps closed, 1 blocked
         tokens: in=30k out=5k cache=19k — cost: $0.12
[6:50]   🧪 Inspector: step marked blocked by agent
[6:50]   ⚠️  Block vote 3/3 — accepted as genuinely blocked
[6:50]   ❌ Molecule 1/2 proj-mol-aaa  6m50s

──────────────────────────────────────

[6:50] ⚠️  Compound stopped: molecule proj-mol-aaa blocked (3/3 votes)
[6:50] 🪦 Cleanup: tombstoned 0 molecules
[6:50]   ⚠️  Left worktree in place: worktrees/proj-mol-aaa

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━ 📊 Summary ━━━━━━━━━━

  ✗ proj-mol-aaa  Set up auth (blocked)
  ○ proj-mol-bbb  Add login form (blocked)

  0 done, 1 failed, 1 remaining
  Tokens: in=95k out=14k cache=60k
  Total: 6m50s — $0.35
  Stopped (molecule blocked)
```

## Logging

Two output channels:

**1. Log file** — The raw NDJSON stream from the agent subprocess is tee'd to a log file in real-time:

```
~/Library/Logs/choochoo/<mol-id>-<uuid>.ndjson
```

Log directory defaults to `platformdirs.user_log_dir("choochoo")` (macOS: `~/Library/Logs/choochoo/`, Linux: `~/.local/state/choochoo/log/`), overridable with `--log-dir`. Each agent run gets its own log file. If the agent is killed on handoff and relaunched, the new run creates a new log file (new UUID).

**2. CLI display** — See [Runner Output](#runner-output) for the full format and examples.

## The Runner Loop

Participants: Runner, Beads DB, Agent, Git

### 1. Picking a Compound

The runner queries `bd ready` for the next molecule. If there are multiple compounds, the runner needs to know which one to work on.

- **CLI parameter** specifies the compound root bead ID (or label). If there's only one starting point (one unblocked molecule), it defaults to that.
- A molecule is claimable if:
  - `status = open` AND not in `blocked_issues_cache` AND unassigned (assignee is empty)
  - OR `status = in_progress` AND `assignee = ralph-choochoo` — but only if a `--recover` flag is set (crash recovery case). On recovery, the molecule is already claimed — the runner skips `--claim` and proceeds directly to launching the agent. The worktree already exists from the previous run.
  - It must NOT be blocked by any open `blocks` dependency

On startup, the runner resolves the full compound — it follows the `blocks` dependency chain from the cursor molecule to discover all downstream molecules. This list is fixed for the run. The runner does not query `bd ready` to discover subsequent molecules; it already knows the chain and claims each molecule as it becomes the next to work.

Claiming the cursor molecule is sufficient — downstream molecules are blocked and cannot be claimed by another runner (they won't appear in `bd ready` until the current molecule closes). The runner claims each subsequent molecule as it becomes the next to work.

Claiming a molecule means `bd update <mol-root> --claim`, which maps to `ClaimIssue` (`beads/internal/storage/sqlite/queries.go:1055-1150`). This atomically sets `status = 'in_progress'` and `assignee = 'ralph-choochoo'` via compare-and-swap — only succeeds if assignee is currently empty. Step beads are NOT touched; they stay `open`. The agent claims individual steps as it works through them (`bd update <step-id> --status in_progress`).

**Note:** With concurrent runners, there is a race condition window between one runner closing a molecule and claiming the next one in the compound. A second runner could claim the next molecule first. This is a known limitation of the single-molecule claim model. For v1, Choo! Choo! targets single-runner operation.

### 2. Working a Molecule

For each molecule in the compound (in dependency order):

1. **Create git worktree** — `git worktree add -b <branch> <path>`. Path and branch are derived from the molecule's root bead ID (e.g. `worktrees/<mol-id>`). If the worktree already exists and the molecule is `in_progress`, the runner is re-entering after a crash — skip creation and resume. If the worktree exists but the molecule is not `in_progress`, error (invalid state).
2. **Launch agent** via the Backend. The backend runs the agent as a subprocess with the molecule root bead ID as prompt — see [Context Injection](#context-injection). The agent queries `bd` for task details and step ordering. The raw NDJSON output is tee'd to a log file and parsed into events for the CLI display.
3. **Agent works the molecule.** The agent works through all steps in order, closing each step bead as it completes it (`bd close <step-id>`). The agent exits on one of four conditions:
   - **Molecule complete** — all steps closed, agent exits normally.
   - **Compaction** — context window filling up. The `PreCompact` hook signals the runner, which kills the agent and performs a handoff (see [Handoff](#vista-handoff)). Some steps are closed, some are still open.
   - **Timeout** — the runner kills the agent after a configurable timeout.
   - **Blocked** — agent can't proceed, marks the step as blocked and exits.
4. **Handoff.** If the agent was killed due to compaction (steps still open), the runner performs a handoff: relaunch with the same molecule root bead ID. Go back to step 2 — new subprocess, same prompt. The new agent queries `bd` and picks up where the previous one left off (completed steps are already closed in beads). The Inspector does NOT run on handoff — the work is incomplete.
5. **Inspector.** After agent exit with all steps closed (or a step marked blocked), the Inspector runs. See [Inspector](#3-inspector).
6. **Molecule done.** All steps are closed and the Inspector has passed. The molecule is ready for the Refinery.
7. **Pass to Refinery** (merge gate) — the Refinery merges the worktree branch, closes the molecule root bead, and cleans up. See [Refinery](#4-refinery-merge-gate).

### 3. Inspector

The Inspector runs after an agent session exits with all steps closed or a step marked blocked. It does NOT run on handoff (incomplete work).

**Verification language:**

Verification commands are newline-separated bash calls — the same format as the body of a shell script. Each line is executed sequentially via `sh -c`. If any line returns a non-zero exit code, verification fails. The runner captures stdout and stderr from the failing command for the error report.

```
pytest tests/
mypy src/ --strict
ruff check src/
```

Verification commands can be set in two places:
- **Runner config / CLI parameter** — global checks that apply to every molecule (e.g. `pytest`, `mypy`).
- **`acceptance_criteria` on the bead** — per-molecule checks set at pour time. Appended after global checks.

**Verification check:**
1. Run all verification commands (global + per-molecule). Each line is a separate `sh -c` call. Fail on first non-zero exit.
2. If the check **passes**: molecule is complete, proceed to Refinery.
3. If the check **fails**: reopen only the steps the agent closed during this session (`bd update <step-id> --status open` for each), inject the error output into the root bead's comments, and retry with a fresh agent session. Steps closed by previous agents (before a handoff) are left closed.
4. The Inspector tracks retry count per molecule (in-memory). After N retries (config: `max_retries`), **reject** the molecule → compound stops.

**BLOCKED / DEFERRED handling:**

We encourage agents to use `bd update <step> --status deferred` (explicit status). However, agents may also `bd close <step> --reason "deferred"` (close with failure keyword). The Inspector handles both: after agent exit, it checks all step statuses AND all close reasons for failure keywords (`blocked`, `escalated`, `deferred`, `abandoned`, `error`, `timeout`). If found on any step, route to vote handling — do NOT run verification.

1. If the agent set a step to `blocked` or `deferred` (via status or close reason), the Inspector records a **vote** for that molecule.
2. If votes < threshold (config: `block_threshold`), reopen the blocked/deferred step and throw it back to a fresh agent — a different attempt might succeed with different reasoning.
3. If votes >= threshold, accept that the molecule is genuinely stuck → compound stops.

**Audit trail:** The Inspector writes all decisions into the bead — error output, retry count, block votes — so the state is inspectable regardless of what the runner does next.

### 4. Refinery (Merge Gate)

After each molecule completes, the runner merges the worktree branch into the _feature branch_ (the branch the user started choochoo on — could be `main`, could be a feature branch).

No tests at the merge gate. The Inspector already verified the molecule. With a single agent and no parallel work, the merge commit is identical to what was tested — unless the user committed to the feature branch in the meantime, which creates a conflict (see below).

**Happy path:**

1. `git merge --ff-only <worktree-branch>` from the main repo (not from inside the worktree). This should be a fast-forward since the feature branch hasn't diverged.
2. Close the molecule root bead: `bd close <root-id> --reason "merged"`.
3. Remove the worktree: `git worktree remove <path>`.
4. Delete the worktree branch: `git branch -d <worktree-branch>`.

**Note.** The `--keep-worktrees` CLI flag skips steps 3 and 4.

**Git failure (merge conflict):**

Fatal. The runner stops. This can only happen if the feature branch diverged (user committed to it while choochoo was running). The molecule root bead stays `in_progress` so the user can see what happened. The worktree is left in place so the user can resolve the conflict manually.

**Merge strategy:**

Fast-forward by default (`git merge --ff-only`). If the feature branch hasn't diverged, this always succeeds. If it has diverged, it fails immediately rather than creating a merge commit with potential conflicts — fail fast, let the user sort it out.

### 5. Next Molecule

If the refinery passes, the next molecule in the compound is now unblocked (the `blocks` dependency on the previous molecule's root bead is satisfied). The runner loops back to step 2.

If the refinery fails, the runner stops. Step beads are `closed` (the agent closed them, the Inspector verified them). The root bead stays `in_progress` (it only gets closed after a successful merge). The worktree and branch are left in place. Recovery is manual — the user resolves the merge conflict, merges, and closes the root bead themselves.

### 6. Cleanup

Runs at the end of the compound (success or failure). The refinery already handles per-molecule cleanup on success (worktree removal, branch deletion). This step handles everything else.

**Always:**

1. **Kill orphaned agent subprocesses** — agents that survived an unexpected runner exit. The runner tracks child PIDs and sends SIGTERM, then SIGKILL if needed.
2. **Tombstone all molecules in the compound** (only if the entire compound completed successfully) — `bd delete` on all molecule root beads and their step beads. Tombstones are excluded from `bd ready` and `bd list` by default, keeping the DB clean. On partial failure, no tombstoning — the user needs the full chain visible for debugging.

**On failure:**

3. **Leave failed worktrees and their branches in place** — the user needs to inspect what went wrong. The worktree is checked out on the branch, so deleting the branch would break it. The molecule root bead stays `in_progress` so the state is visible.
4. Optionally: a `--never-keep-worktrees` CLI flag to remove failed worktrees and branches too (for when the user doesn't care about inspecting them).

**Note.** The `--keep-worktrees` CLI flag skips cleanup of the worktrees and branches.

### Vista: Handoff

When the agent's context window fills up, Claude Code fires a `PreCompact` hook before compacting. Choo! Choo! uses this hook to signal the runner, which kills the agent subprocess and launches a fresh one with the same molecule root bead ID.

**Hook configuration** (written by the runner into the worktree's `.claude/settings.local.json`):

```json
"PreCompact": [{
  "matcher": "",
  "hooks": [{
    "type": "command",
    "command": "kill -USR1 $CHOOCHOO_RUNNER_PID"
  }]
}]
```

**Why this works:** The runner sets `CHOOCHOO_RUNNER_PID=<os.getpid()>` in the agent subprocess environment. Environment variables are inherited: runner → Claude subprocess → hook shell. When the `PreCompact` hook fires, `kill -USR1` sends the signal to the runner process. The runner's signal handler sets a flag, the event-reading loop sees the flag, and the runner kills the agent subprocess it owns (`SIGTERM`, then `SIGKILL` after grace period).

**Timing:** The hook runs *before* compaction. Claude Code blocks on the hook, then proceeds. The runner receives SIGUSR1 asynchronously and kills the subprocess — there's a small race where Claude might start compacting before it's killed, but that's harmless since the runner is going to kill it regardless.

**Runner exit diagnosis:**

After the agent subprocess exits, the runner queries bead state:

| Exit | Bead state | Diagnosis |
|---|---|---|
| SIGUSR1 received | Steps remaining | **Handoff** → relaunch with same molecule root bead ID |
| Clean (exit 0) | All steps closed | **Completion** → Inspector |
| Clean (exit 0) | A step `blocked`/`deferred` | **Blocked** → Inspector (vote handling) |
| Clean (exit 0) | Steps remaining, none blocked | **Unexpected exit** → treat as crash |
| Timeout | Any | **Timeout** → stop compound |
| Non-zero | Any | **Crash** → stop compound |

**No state saving needed.** The agent closes steps as it works (`bd close <step-id>`). The bead DB is the state. On handoff, the runner launches a new subprocess with the same molecule root bead ID. The new agent queries `bd ready --mol <mol-id>` and picks up where the previous one left off.

**Difference from Gas Town:** Gas Town agents are long-lived and self-managing — `gt handoff` sends mail to self, clears scrollback, and respawns in the same tmux pane. Choo! Choo! agents are one-shot — the runner kills the subprocess and launches a fresh one.

**Codex backend:** Codex has no hook system, so handoff is not supported. Codex agents must complete their work in a single session or hit the timeout.



## Runner Paths — Every Route Through a Run

The runner loop has five branching points:

1. **Compound selection** — auto-select / CLI parameter / `--recover`
2. **Agent exit** — completion / handoff / blocked / unexpected / timeout / crash
3. **Inspector on completion** — pass / fail-retry / fail-reject
4. **Inspector on blocked** — vote-retry / vote-accept
5. **Refinery** — merge-success / merge-conflict

These combine into 17 distinct paths. Participants: Runner, BeadsDB (`bd`), Git, Agent (subprocess).

### Path 1 — Happy Path (Single Molecule)

All steps closed → Inspector passes → Refinery merges → Done.

```mermaid
sequenceDiagram
    participant R as Runner
    participant B as BeadsDB
    participant G as Git
    participant A as Agent

    R->>B: bd ready --unassigned --limit 1 --json
    B-->>R: mol-aaa (open, unblocked)
    R->>B: bd update mol-aaa --claim
    R->>G: git worktree add -b choochoo/mol-aaa worktrees/mol-aaa
    R->>A: Launch agent (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A->>B: bd show mol-aaa --json
    A->>B: bd ready --mol mol-aaa --json
    loop Each step
        A->>B: bd update step-N --status in_progress
        A->>A: Implement step
        A->>B: bd close step-N
    end
    A-->>R: Exit 0
    R->>B: bd ready --mol mol-aaa --json
    Note over R: All steps closed → Completion

    rect rgb(200, 230, 200)
        Note over R: Inspector
        R->>R: Run verification commands (sh -c per line)
        Note over R: ✅ All checks pass
    end

    rect rgb(200, 215, 240)
        Note over R: Refinery
        R->>G: git merge --ff-only choochoo/mol-aaa
        Note over R: ✅ Fast-forward succeeds
        R->>B: bd close mol-aaa --reason "merged"
        R->>G: git worktree remove worktrees/mol-aaa
        R->>G: git branch -d choochoo/mol-aaa
    end

    rect rgb(220, 220, 220)
        Note over R: Cleanup
        R->>B: bd delete mol-aaa + step beads (tombstone)
    end
```

### Path 2 — Happy Path (Multi-Molecule Compound)

Two or more molecules chained with `blocks` dependencies. Each molecule goes through the full cycle. After merging molecule N, molecule N+1 unblocks.

```mermaid
sequenceDiagram
    participant R as Runner
    participant B as BeadsDB
    participant G as Git
    participant A as Agent

    R->>B: bd ready --unassigned --limit 1 --json
    B-->>R: mol-aaa (first in chain)
    R->>B: bd update mol-aaa --claim

    loop Each molecule in compound (mol-aaa, mol-bbb, ...)
        R->>G: git worktree add -b choochoo/mol-N worktrees/mol-N
        R->>A: Launch agent (prompt: mol-N, env: CHOOCHOO_RUNNER_PID)
        A->>B: bd show mol-N --json
        A->>B: bd ready --mol mol-N --json
        loop Each step
            A->>B: bd update step-N.K --status in_progress
            A->>A: Implement step
            A->>B: bd close step-N.K
        end
        A-->>R: Exit 0

        Note over R: Inspector: ✅ pass
        R->>G: git merge --ff-only choochoo/mol-N
        R->>B: bd close mol-N --reason "merged"
        R->>G: git worktree remove worktrees/mol-N
        R->>G: git branch -d choochoo/mol-N

        R->>B: bd update mol-N+1 --claim
    end

    rect rgb(220, 220, 220)
        Note over R: Cleanup
        R->>B: bd delete mol-aaa, mol-bbb, ... + step beads (tombstone all)
    end
```

### Path 3 — Handoff (Agent Context Full)

Agent hits context window limit mid-molecule. PreCompact hook fires → Runner kills agent → Relaunches with same molecule root ID → New agent picks up remaining steps.

```mermaid
sequenceDiagram
    participant R as Runner
    participant B as BeadsDB
    participant G as Git
    participant A as Agent
    participant A2 as Agent (new)

    R->>B: bd update mol-aaa --claim
    R->>G: git worktree add -b choochoo/mol-aaa worktrees/mol-aaa
    R->>A: Launch agent (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)

    A->>B: bd show mol-aaa --json
    A->>B: bd ready --mol mol-aaa --json
    A->>B: bd update step-1 --status in_progress
    A->>B: bd close step-1
    A->>B: bd update step-2 --status in_progress
    A->>B: bd close step-2
    Note over A: Context window filling...
    A->>R: PreCompact hook: kill -USR1 $CHOOCHOO_RUNNER_PID
    R->>R: SIGUSR1 received → set handoff flag
    R->>A: SIGTERM → SIGKILL

    R->>B: bd ready --mol mol-aaa --json
    B-->>R: step-3 still open
    Note over R: Steps remaining + SIGUSR1 → Handoff

    R->>A2: Relaunch agent (same prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A2->>B: bd show mol-aaa --json
    A2->>B: bd ready --mol mol-aaa --json
    B-->>A2: step-3 (remaining step)
    A2->>B: bd update step-3 --status in_progress
    A2->>A2: Implement step 3
    A2->>B: bd close step-3
    A2-->>R: Exit 0

    Note over R: Inspector: ✅ pass
    Note over R: Refinery: ✅ merge
    R->>B: bd close mol-aaa --reason "merged"
```

### Path 4 — Inspector Retry → Success

Agent completes all steps, but verification fails. Inspector reopens steps, injects error, retries with fresh agent. Second attempt passes.

```mermaid
sequenceDiagram
    participant R as Runner
    participant B as BeadsDB
    participant G as Git
    participant A as Agent
    participant A2 as Agent (retry)

    R->>B: bd update mol-aaa --claim
    R->>G: git worktree add -b choochoo/mol-aaa worktrees/mol-aaa
    R->>A: Launch agent (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A->>B: bd show mol-aaa --json
    A->>B: bd ready --mol mol-aaa --json
    loop Each step
        A->>B: bd update step-N --status in_progress
        A->>A: Implement step
        A->>B: bd close step-N
    end
    A-->>R: Exit 0

    rect rgb(255, 220, 220)
        Note over R: Inspector (attempt 1)
        R->>R: Run verification commands
        Note over R: ❌ pytest: exit code 1
        R->>B: bd update step-1..N --status open (reopen this session's steps)
        R->>B: bd comment mol-aaa "Verification failed: ..."
    end

    R->>A2: Launch agent retry 2/3 (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A2->>B: bd show mol-aaa --json (sees error in comments)
    A2->>B: bd ready --mol mol-aaa --json
    loop Each step
        A2->>B: bd update step-N --status in_progress
        A2->>A2: Implement step
        A2->>B: bd close step-N
    end
    A2-->>R: Exit 0

    rect rgb(200, 230, 200)
        Note over R: Inspector (attempt 2)
        R->>R: Run verification commands
        Note over R: ✅ All checks pass
    end

    Note over R: Refinery: ✅ merge
```

### Path 5 — Inspector Reject (Max Retries Exhausted)

Verification fails N times (config: `max_retries`). Inspector rejects → compound stops.

```mermaid
sequenceDiagram
    participant R as Runner
    participant B as BeadsDB
    participant G as Git
    participant A as Agent

    R->>B: bd update mol-aaa --claim
    R->>G: git worktree add -b choochoo/mol-aaa worktrees/mol-aaa
    R->>A: Launch agent (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A->>B: bd show mol-aaa --json
    A->>B: bd ready --mol mol-aaa --json
    loop Each step
        A->>B: bd update step-N --status in_progress
        A->>A: Implement step
        A->>B: bd close step-N
    end
    A-->>R: Exit 0

    loop Attempt 1..max_retries
        rect rgb(255, 220, 220)
            Note over R: Inspector: ❌ verification failed
            R->>B: Reopen steps
            R->>B: Comment error on mol-aaa
        end
        R->>A: Retry agent (env: CHOOCHOO_RUNNER_PID)
        A->>B: bd show mol-aaa --json
        A->>B: bd ready --mol mol-aaa --json
        loop Each step
            A->>B: bd update step-N --status in_progress
            A->>A: Implement step
            A->>B: bd close step-N
        end
        A-->>R: Exit 0
    end

    rect rgb(255, 200, 200)
        Note over R: Inspector: ❌ REJECTED (max retries exhausted)
        R->>B: bd comment mol-aaa "Rejected after N retries"
    end

    rect rgb(220, 220, 220)
        Note over R: Compound stopped
        Note over R: Worktree LEFT in place
        Note over R: mol-aaa stays in_progress
        Note over R: Downstream molecules stay blocked
    end
```

### Path 6 — Block Vote → Retry Success

Agent marks a step as blocked. Inspector records a vote. Below threshold → reopen step, retry with fresh agent. Fresh agent succeeds.

```mermaid
sequenceDiagram
    participant R as Runner
    participant B as BeadsDB
    participant G as Git
    participant A as Agent
    participant A2 as Agent (retry)

    R->>B: bd update mol-aaa --claim
    R->>G: git worktree add -b choochoo/mol-aaa worktrees/mol-aaa
    R->>A: Launch agent (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A->>B: bd show mol-aaa --json
    A->>B: bd ready --mol mol-aaa --json
    A->>B: bd update step-1 --status in_progress
    A->>B: bd close step-1
    A->>B: bd update step-2 --status in_progress
    A->>B: bd update step-2 --status blocked
    A-->>R: Exit 0

    R->>B: bd ready --mol mol-aaa --json
    Note over R: step-2 blocked → Inspector (vote handling)

    rect rgb(255, 240, 200)
        Note over R: Inspector: block vote 1/3
        R->>B: bd update step-2 --status open (reopen)
        R->>B: bd comment mol-aaa "Block vote 1/3"
    end

    R->>A2: Launch fresh agent (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A2->>B: bd show mol-aaa --json
    A2->>B: bd ready --mol mol-aaa --json
    B-->>A2: step-2 (now open)
    A2->>B: bd update step-2 --status in_progress
    A2->>B: bd close step-2
    A2->>B: bd update step-3 --status in_progress
    A2->>B: bd close step-3
    A2-->>R: Exit 0

    rect rgb(200, 230, 200)
        Note over R: Inspector: ✅ verification passed
    end

    Note over R: Refinery: ✅ merge
```

### Path 7 — Block Vote → Threshold Reached

Multiple agents agree the step is genuinely blocked. Votes reach `block_threshold` → compound stops.

```mermaid
sequenceDiagram
    participant R as Runner
    participant B as BeadsDB
    participant G as Git
    participant A as Agent

    R->>B: bd update mol-aaa --claim
    R->>G: git worktree add -b choochoo/mol-aaa worktrees/mol-aaa
    R->>A: Launch agent (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A->>B: bd show mol-aaa --json
    A->>B: bd ready --mol mol-aaa --json
    A->>B: bd update step-1 --status in_progress
    A->>B: bd close step-1
    A->>B: bd update step-2 --status in_progress
    A->>B: bd update step-2 --status blocked
    A-->>R: Exit 0

    loop Vote 1..block_threshold
        rect rgb(255, 240, 200)
            Note over R: Inspector: block vote N/threshold
            R->>B: bd update step-2 --status open
            R->>B: bd comment mol-aaa "Block vote N"
        end
        R->>A: Launch fresh agent (env: CHOOCHOO_RUNNER_PID)
        A->>B: bd show mol-aaa --json
        A->>B: bd ready --mol mol-aaa --json
        A->>B: bd update step-2 --status in_progress
        A->>B: bd update step-2 --status blocked
        A-->>R: Exit 0
    end

    rect rgb(255, 200, 200)
        Note over R: Inspector: block vote threshold/threshold
        Note over R: Accepted as genuinely blocked
        R->>B: bd comment mol-aaa "Blocked (N/N votes)"
    end

    rect rgb(220, 220, 220)
        Note over R: Compound stopped
        Note over R: Worktree LEFT in place
    end
```

### Path 8 — Merge Conflict (Refinery Rejects)

Inspector passes, but the feature branch diverged (user committed while choochoo was running). Fast-forward merge fails → fatal, compound stops.

```mermaid
sequenceDiagram
    participant R as Runner
    participant B as BeadsDB
    participant G as Git
    participant A as Agent

    R->>B: bd update mol-aaa --claim
    R->>G: git worktree add -b choochoo/mol-aaa worktrees/mol-aaa
    R->>A: Launch agent (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A->>B: bd show mol-aaa --json
    A->>B: bd ready --mol mol-aaa --json
    loop Each step
        A->>B: bd update step-N --status in_progress
        A->>A: Implement step
        A->>B: bd close step-N
    end
    A-->>R: Exit 0

    rect rgb(200, 230, 200)
        Note over R: Inspector: ✅ pass
    end

    rect rgb(255, 200, 200)
        Note over R: Refinery
        R->>G: git merge --ff-only choochoo/mol-aaa
        G-->>R: FATAL: Not possible to fast-forward
        Note over R: ❌ Merge conflict (feature branch diverged)
    end

    rect rgb(220, 220, 220)
        Note over R: Compound stopped — FATAL
        Note over R: mol-aaa stays in_progress
        Note over R: Worktree LEFT in place for manual resolution
        Note over R: Downstream molecules stay blocked
    end
```

### Path 9 — Agent Timeout

Agent exceeds `--timeout` duration. Runner kills agent → compound stops.

```mermaid
sequenceDiagram
    participant R as Runner
    participant B as BeadsDB
    participant G as Git
    participant A as Agent

    R->>B: bd update mol-aaa --claim
    R->>G: git worktree add -b choochoo/mol-aaa worktrees/mol-aaa
    R->>A: Launch agent (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A->>B: bd show mol-aaa --json
    A->>B: bd ready --mol mol-aaa --json
    A->>B: bd update step-1 --status in_progress
    A->>B: bd close step-1
    A->>B: bd update step-2 --status in_progress
    Note over A: Still working...

    R->>R: Timeout reached
    R->>A: SIGTERM → SIGKILL

    R->>B: bd ready --mol mol-aaa --json
    Note over R: Timeout exit → stop compound

    rect rgb(220, 220, 220)
        Note over R: Compound stopped
        Note over R: mol-aaa stays in_progress
        Note over R: Worktree LEFT in place
    end
```

### Path 10 — Agent Crash (Non-Zero Exit)

Agent subprocess exits with non-zero code → compound stops.

```mermaid
sequenceDiagram
    participant R as Runner
    participant B as BeadsDB
    participant G as Git
    participant A as Agent

    R->>B: bd update mol-aaa --claim
    R->>G: git worktree add -b choochoo/mol-aaa worktrees/mol-aaa
    R->>A: Launch agent (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A->>B: bd show mol-aaa --json
    A->>B: bd ready --mol mol-aaa --json
    A->>B: bd update step-1 --status in_progress
    A->>B: bd close step-1
    A-->>R: Exit 1 (crash)

    Note over R: Non-zero exit → stop compound

    rect rgb(220, 220, 220)
        Note over R: Compound stopped
        Note over R: mol-aaa stays in_progress
        Note over R: step-1 closed, step-2..N open
        Note over R: Worktree LEFT in place
    end
```

### Path 11 — Unexpected Exit

Agent exits cleanly (exit 0) but steps remain open and none are blocked. This shouldn't happen — the agent should either complete all steps, mark one blocked, or hit compaction. Treated as a crash.

```mermaid
sequenceDiagram
    participant R as Runner
    participant B as BeadsDB
    participant G as Git
    participant A as Agent

    R->>B: bd update mol-aaa --claim
    R->>G: git worktree add -b choochoo/mol-aaa worktrees/mol-aaa
    R->>A: Launch agent (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A->>B: bd show mol-aaa --json
    A->>B: bd ready --mol mol-aaa --json
    A->>B: bd update step-1 --status in_progress
    A->>B: bd close step-1
    A-->>R: Exit 0

    R->>B: bd ready --mol mol-aaa --json
    B-->>R: step-2, step-3 (still open, none blocked)
    Note over R: Exit 0 + steps remaining + no SIGUSR1 + none blocked
    Note over R: → Unexpected exit, treat as crash

    rect rgb(220, 220, 220)
        Note over R: Compound stopped
        Note over R: Worktree LEFT in place
    end
```

### Path 12 — Crash Recovery (`--recover`)

Previous run crashed mid-molecule (mol-aaa is `in_progress` with `assignee = ralph-choochoo`). User restarts with `--recover` flag. The molecule is already claimed — the runner skips `--claim` and proceeds directly to launching the agent. The worktree already exists from the previous run.

```mermaid
sequenceDiagram
    participant R as Runner
    participant B as BeadsDB
    participant G as Git
    participant A as Agent

    Note over R: Started with --recover flag

    R->>B: bd ready --json (include in_progress assigned to ralph-choochoo)
    B-->>R: mol-aaa (in_progress, partially complete)
    Note over R: Already claimed — skip --claim

    R->>G: Check worktrees/mol-aaa
    Note over G: Worktree exists from previous run

    R->>A: Launch agent (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A->>B: bd show mol-aaa --json
    A->>B: bd ready --mol mol-aaa --json
    B-->>A: step-3 (steps 1-2 already closed)
    A->>B: bd update step-3 --status in_progress
    A->>A: Implement step 3
    A->>B: bd close step-3
    A-->>R: Exit 0

    Note over R: Inspector: ✅ pass
    Note over R: Refinery: ✅ merge
    R->>B: bd close mol-aaa --reason "merged"
    R->>G: git worktree remove worktrees/mol-aaa
    R->>G: git branch -d choochoo/mol-aaa

    Note over R: Continue with remaining compound molecules...
```

### Path 13 — Handoff + Blocked Step

Agent hits compaction mid-molecule (handoff). Second agent marks a step as blocked. Runner handles handoff first, then Inspector vote on the second agent's exit.

```mermaid
sequenceDiagram
    participant R as Runner
    participant B as BeadsDB
    participant G as Git
    participant A as Agent
    participant A2 as Agent (new)
    participant A3 as Agent (retry)

    R->>B: bd update mol-aaa --claim
    R->>G: git worktree add -b choochoo/mol-aaa worktrees/mol-aaa
    R->>A: Launch agent (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)

    A->>B: bd show mol-aaa --json
    A->>B: bd ready --mol mol-aaa --json
    A->>B: bd update step-1 --status in_progress
    A->>B: bd close step-1
    Note over A: Context window filling...
    A->>R: PreCompact hook: kill -USR1 $CHOOCHOO_RUNNER_PID
    R->>R: SIGUSR1 received → set handoff flag
    R->>A: SIGTERM → SIGKILL

    R->>B: bd ready --mol mol-aaa --json
    B-->>R: step-2, step-3 still open
    Note over R: Steps remaining + SIGUSR1 → Handoff (no Inspector)

    R->>A2: Relaunch agent (same prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A2->>B: bd show mol-aaa --json
    A2->>B: bd ready --mol mol-aaa --json
    B-->>A2: step-2, step-3
    A2->>B: bd update step-2 --status in_progress
    A2->>B: bd update step-2 --status blocked
    A2-->>R: Exit 0

    R->>B: bd ready --mol mol-aaa --json
    Note over R: step-2 blocked → Inspector (vote handling)

    rect rgb(255, 240, 200)
        Note over R: Inspector: block vote 1/3
        R->>B: bd update step-2 --status open (reopen)
        R->>B: bd comment mol-aaa "Block vote 1/3"
    end

    R->>A3: Launch fresh agent (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A3->>B: bd show mol-aaa --json
    A3->>B: bd ready --mol mol-aaa --json
    A3->>B: bd update step-2 --status in_progress
    A3->>B: bd close step-2
    A3->>B: bd update step-3 --status in_progress
    A3->>B: bd close step-3
    A3-->>R: Exit 0

    rect rgb(200, 230, 200)
        Note over R: Inspector: ✅ verification passed
    end

    Note over R: Refinery: ✅ merge
    R->>B: bd close mol-aaa --reason "merged"
```

### Path 14 — Handoff + Verification Failure

Agent hits compaction (handoff). Second agent completes all steps. Inspector fails verification. Third agent retries and succeeds.

```mermaid
sequenceDiagram
    participant R as Runner
    participant B as BeadsDB
    participant G as Git
    participant A as Agent
    participant A2 as Agent (new)
    participant A3 as Agent (retry)

    R->>B: bd update mol-aaa --claim
    R->>G: git worktree add -b choochoo/mol-aaa worktrees/mol-aaa
    R->>A: Launch agent (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)

    A->>B: bd show mol-aaa --json
    A->>B: bd ready --mol mol-aaa --json
    A->>B: bd update step-1 --status in_progress
    A->>B: bd close step-1
    A->>B: bd update step-2 --status in_progress
    A->>B: bd close step-2
    Note over A: Context window filling...
    A->>R: PreCompact hook: kill -USR1 $CHOOCHOO_RUNNER_PID
    R->>R: SIGUSR1 received → set handoff flag
    R->>A: SIGTERM → SIGKILL

    R->>B: bd ready --mol mol-aaa --json
    B-->>R: step-3 still open
    Note over R: Steps remaining + SIGUSR1 → Handoff

    R->>A2: Relaunch agent (same prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A2->>B: bd show mol-aaa --json
    A2->>B: bd ready --mol mol-aaa --json
    B-->>A2: step-3
    A2->>B: bd update step-3 --status in_progress
    A2->>B: bd close step-3
    A2-->>R: Exit 0

    rect rgb(255, 220, 220)
        Note over R: Inspector (attempt 1)
        R->>R: Run verification commands
        Note over R: ❌ pytest: exit code 1
        R->>B: bd update step-3 --status open (reopen this session's step only)
        R->>B: bd comment mol-aaa "Verification failed: ..."
    end

    R->>A3: Launch agent retry 2/3 (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A3->>B: bd show mol-aaa --json
    A3->>B: bd ready --mol mol-aaa --json
    loop Each step
        A3->>B: bd update step-N --status in_progress
        A3->>A3: Implement step
        A3->>B: bd close step-N
    end
    A3-->>R: Exit 0

    rect rgb(200, 230, 200)
        Note over R: Inspector (attempt 2)
        R->>R: Run verification commands
        Note over R: ✅ All checks pass
    end

    Note over R: Refinery: ✅ merge
    R->>B: bd close mol-aaa --reason "merged"
```

### Path 15 — Multiple Handoffs

Complex molecule requires 3+ agent sessions due to repeated compaction. Each handoff relaunches with same molecule root ID. No handoff limit — unlimited handoffs supported.

```mermaid
sequenceDiagram
    participant R as Runner
    participant B as BeadsDB
    participant G as Git
    participant A as Agent
    participant A2 as Agent (2nd)
    participant A3 as Agent (3rd)

    R->>B: bd update mol-aaa --claim
    R->>G: git worktree add -b choochoo/mol-aaa worktrees/mol-aaa
    R->>A: Launch agent (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)

    A->>B: bd show mol-aaa --json
    A->>B: bd ready --mol mol-aaa --json
    A->>B: bd update step-1 --status in_progress
    A->>B: bd close step-1
    Note over A: Context window filling...
    A->>R: PreCompact hook: kill -USR1 $CHOOCHOO_RUNNER_PID
    R->>A: SIGTERM → SIGKILL

    R->>B: bd ready --mol mol-aaa --json
    Note over R: Steps remaining + SIGUSR1 → Handoff 1

    R->>A2: Relaunch agent (same prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A2->>B: bd show mol-aaa --json
    A2->>B: bd ready --mol mol-aaa --json
    A2->>B: bd update step-2 --status in_progress
    A2->>B: bd close step-2
    Note over A2: Context window filling again...
    A2->>R: PreCompact hook: kill -USR1 $CHOOCHOO_RUNNER_PID
    R->>A2: SIGTERM → SIGKILL

    R->>B: bd ready --mol mol-aaa --json
    Note over R: Steps remaining + SIGUSR1 → Handoff 2

    R->>A3: Relaunch agent (same prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A3->>B: bd show mol-aaa --json
    A3->>B: bd ready --mol mol-aaa --json
    A3->>B: bd update step-3 --status in_progress
    A3->>B: bd close step-3
    A3-->>R: Exit 0

    R->>B: bd ready --mol mol-aaa --json
    Note over R: All steps closed → Completion

    rect rgb(200, 230, 200)
        Note over R: Inspector: ✅ pass
    end

    Note over R: Refinery: ✅ merge
    R->>B: bd close mol-aaa --reason "merged"
```

### Path 16 — Deferred Step (via status)

Agent sets `bd update step --status deferred`. Inspector treats identically to blocked — vote handling.

```mermaid
sequenceDiagram
    participant R as Runner
    participant B as BeadsDB
    participant G as Git
    participant A as Agent
    participant A2 as Agent (retry)

    R->>B: bd update mol-aaa --claim
    R->>G: git worktree add -b choochoo/mol-aaa worktrees/mol-aaa
    R->>A: Launch agent (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A->>B: bd show mol-aaa --json
    A->>B: bd ready --mol mol-aaa --json
    A->>B: bd update step-1 --status in_progress
    A->>B: bd close step-1
    A->>B: bd update step-2 --status in_progress
    A->>B: bd update step-2 --status deferred
    A-->>R: Exit 0

    R->>B: bd ready --mol mol-aaa --json
    Note over R: step-2 deferred → Inspector (vote handling)

    rect rgb(255, 240, 200)
        Note over R: Inspector: deferred vote 1/3
        R->>B: bd update step-2 --status open (reopen)
        R->>B: bd comment mol-aaa "Deferred vote 1/3"
    end

    R->>A2: Launch fresh agent (prompt: mol-aaa, env: CHOOCHOO_RUNNER_PID)
    A2->>B: bd show mol-aaa --json
    A2->>B: bd ready --mol mol-aaa --json
    B-->>A2: step-2 (now open)
    A2->>B: bd update step-2 --status in_progress
    A2->>B: bd close step-2
    A2->>B: bd update step-3 --status in_progress
    A2->>B: bd close step-3
    A2-->>R: Exit 0

    rect rgb(200, 230, 200)
        Note over R: Inspector: ✅ verification passed
    end

    Note over R: Refinery: ✅ merge
    R->>B: bd close mol-aaa --reason "merged"
```

### Path 17 — `bd ready` Returns Nothing

Runner starts, queries `bd ready`, gets empty result. Runner exits with informative message.

```mermaid
sequenceDiagram
    participant R as Runner
    participant B as BeadsDB

    R->>B: bd ready --unassigned --limit 1 --json
    B-->>R: (empty result)

    Note over R: No molecules available
    Note over R: Possible causes:
    Note over R: - No molecules poured
    Note over R: - All molecules already claimed
    Note over R: - All molecules complete/tombstoned

    rect rgb(220, 220, 220)
        Note over R: Runner exits with informative message
        Note over R: "No work available. Pour molecules first?"
    end
```

### Exit Diagnosis Table

How the runner diagnoses the agent's exit:

| Exit condition | Bead state | Diagnosis | Next action |
|---|---|---|---|
| SIGUSR1 received | Steps remaining | **Handoff** | Relaunch same molecule root ID (Paths 3, 13, 14, 15) |
| Clean (exit 0) | All steps closed* | **Completion** | Inspector (Paths 1, 4, 5, 8) |
| Clean (exit 0) | A step blocked/deferred | **Blocked** | Inspector vote (Paths 6, 7, 16) |
| Clean (exit 0) | Steps remaining, none blocked | **Unexpected** | Stop compound (Path 11) |
| Timeout | Any | **Timeout** | Stop compound (Path 9) |
| Non-zero exit | Any | **Crash** | Stop compound (Path 10) |

\* "All steps closed" first checks close reasons for failure keywords (`blocked`, `escalated`, `deferred`, `abandoned`, `error`, `timeout`). If any step was closed with a failure keyword, route to vote handling (Blocked), not Completion.


## Creating Beads (Plugin)

> **Note:** Plugin creation and maintenance (the spec/pour/install commands and their
> multi-backend packaging) is out of scope for the runner specification. The plugin
> source of truth lives in the `choochoo-plugins` repo, which generates output for
> Claude, Cursor, and Codex from a single canonical source.

Creating beads and executing beads are completely separate concerns. The runner's contract is: molecules exist in the Beads DB unassigned, chained with `blocks` dependencies. The runner claims the next unblocked one and works it. How those molecules got there is not the runner's problem.

This section covers how beads get into the DB. This is a plugin concern — handled by the Mayor plugin in Claude/Cursor.

### Epics vs Molecules

In Gas Town, an epic and a molecule are related but distinct:

- An **epic** is a bead with `issue_type: "epic"` — just a container with children.
- A **molecule** is a root bead + child step beads, created by pouring a formula.

When the Mayor slings an epic to a polecat, `gt sling` creates a _separate_ wisp molecule (from `mol-polecat-work` formula) and _bonds_ it to the epic via `bonded_from`. The epic bead and the molecule root are two distinct beads linked together. The polecat works the molecule steps; the epic provides the task context.

Gas Town does **not** split one epic into multiple molecules. If the Mayor wants three independent pieces of work, it creates three separate epics, each gets its own molecule via its own `gt sling` call, its own polecat, its own worktree. Cross-epic ordering is done by chaining with `blocks` dependencies.

In Choo! Choo!, `bd mol pour` creates the molecule root directly — there's no separate epic bead. The molecule root IS the task. One molecule = one unit of work for one agent session. A compound is a linear chain of molecules linked by `blocks` dependencies.

For the full Gas Town pipeline (user input → Mayor → `bd create` → `gt sling` → cook → wisp → bond → hook → polecat), see `research/gastown-deep-dive.md` §12.

### Two Approaches

Choo! Choo! offers two paths to get beads into the DB. Both produce the same output: unassigned molecules chained with `blocks` dependencies. The runner claims them at execution time.

#### Approach A: Human Input → Spec → Beads

The full-control path. For when you want to review and influence the task breakdown before execution.

1. **Plan** — You write a feature description (bullet points, PRD, conversation).
2. **Spec** — `/choochoo:spec` generates a structured task breakdown. Output: `.choochoo/{name}.spec.md` with YAML frontmatter + XML-like task tags.
3. **Review** — You read the spec, add feedback in `<review>` tags on any task. Run `/choochoo:spec` again. AI processes your feedback, regenerates affected tasks. Iterate until all `<review>` tags are empty.
4. **Pour** — `/choochoo:pour` reads the spec, creates molecules with acceptance criteria, and chains them:
   ```bash
   bd mol pour choochoo --var title="..." --var task="..."
   bd update <root-id> --acceptance "pytest tests/" --priority 1
   bd dep add <mol-2> <mol-1> --type blocks
   ```

The spec step is what distinguishes Choo! Choo! from Gas Town's model. Gas Town has no review/approval step — the Mayor decides the breakdown, the formula decides the workflow, and the polecat decides the implementation approach. The spec gives the human control over WHAT gets built and HOW at the task level.

#### Approach B: Human Input → Beads (Direct Pour)

The fast path. For when you already know what you want and don't need a review loop.

1. **Describe** — You tell the plugin what you want in natural language.
2. **Pour** — The plugin decomposes and creates molecules directly, skipping the spec file. Same `bd mol pour` calls, same output format.

Closer to Gas Town's Mayor model, but the plugin can still show the proposed breakdown before pouring (a lightweight confirmation step).


### Plugin Architecture

The plugin (the "Mayor") must work across three backends: Claude Code, Cursor, and Codex. The instructional content is identical across all three — the only differences are metadata headers, directory layout, path references, and installation mechanism.

#### Backend Differences

| | Claude Code | Cursor | Codex |
|---|---|---|---|
| **Plugin location** | Project: `.claude-plugin/` | Project: `.cursor/skills/` | Global: `~/.codex/skills/` |
| **Context file** | `CLAUDE.md` | `AGENTS.md` | `AGENTS.md` |
| **Entry points** | `commands/*.md` (separate from skills) | `skills/{name}/SKILL.md` (everything is a skill) | `skills/{name}/SKILL.md` (everything is a skill) |
| **Supporting skills** | `skills/{name}/SKILL.md` | Same directory as entry points | Same directory as entry points |
| **Metadata header** | `description`, `argument-hint` | `name`, `description`, `disable-model-invocation` | `name`, `description` |
| **Path refs** | `${CLAUDE_PLUGIN_ROOT}` env var | Relative `.cursor/skills/...` | Bundled as `assets/` in skill dir |
| **Skill naming** | Invoked as `/choochoo:pour` | Invoked as skill `pour` | Invoked as skill `choochoo-codex-pour` |
| **Install** | Marketplace (`plugin.json`) | File copy into project | Shell script to `$CODEX_HOME/skills/` |
| **Manifest** | `plugin.json` + `marketplace.json` | None (auto-discovery) | None (auto-discovery + `AGENTS.md` registry) |
| **Backend check** | `claude --version` | "Verify you are running in Cursor" | N/A |

#### Syncing Mechanism

One canonical source, generated into three backend-specific outputs.

```
choochoo-plugin/
├── source/                              # Canonical, backend-agnostic
│   ├── commands/
│   │   ├── install.md                   # Core content, no metadata header
│   │   ├── spec.md
│   │   └── pour.md
│   ├── skills/
│   │   ├── ralph-guide.md
│   │   └── spec-generation.md
│   ├── references/                      # Shared docs (spec-format.md, etc.)
│   ├── formulas/
│   │   └── choochoo.formula.toml
│   └── plugin.toml                      # Metadata per command/skill
├── generate.py                          # Source → dist/ transform
└── dist/                                # Generated, checked into git
    ├── claude/                          # → choochoo-claude repo
    │   ├── .claude-plugin/
    │   │   └── plugin.json
    │   ├── commands/
    │   │   ├── install.md
    │   │   ├── spec.md
    │   │   └── pour.md
    │   ├── skills/
    │   │   ├── ralph-guide/SKILL.md
    │   │   └── spec-generation/SKILL.md
    │   ├── formulas/
    │   └── docs/
    ├── cursor/                          # → choochoo-cursor repo
    │   └── .cursor/skills/
    │       ├── install/SKILL.md
    │       ├── spec/SKILL.md
    │       ├── pour/SKILL.md
    │       ├── ralph-guide/SKILL.md
    │       └── spec-generation/SKILL.md
    └── codex/                           # → choochoo-codex repo
        ├── AGENTS.md                    # Skill registry + trigger rules
        ├── scripts/install-skills.sh
        └── skills/
            ├── choochoo-codex-install/SKILL.md
            ├── choochoo-codex-spec/SKILL.md
            ├── choochoo-codex-pour/SKILL.md
            └── choochoo-codex-ralph/SKILL.md
```

**`plugin.toml`** defines per-command metadata that varies across backends:

```toml
[commands.install]
description = "Install choochoo into the current project"

[commands.spec]
description = "Generate or refine a spec file for choochoo from your plan"
argument-hint = "[source-file] [spec-name]"   # Claude only

[commands.pour]
description = "Create Ralph beads from ready tasks in a spec file or conversation context"
argument-hint = "[target-tasks] [spec-file] [formula]"  # Claude only

[skills.ralph-guide]
description = "Guidance for customizing Ralph workflows, formulas, learning capture, and troubleshooting."

[skills.spec-generation]
description = "Generate structured spec files for choochoo."
```

**`generate.py`** performs these transforms:

1. Read each source markdown file
2. **Prepend metadata header** per backend:
   - Claude commands: `description` + `argument-hint`
   - Cursor skills: `name` + `description` + `disable-model-invocation: true` (for commands)
   - Codex skills: `name` (prefixed `choochoo-codex-`) + `description`
3. **Replace path placeholders**: `{{PLUGIN_ROOT}}` → `${CLAUDE_PLUGIN_ROOT}` / relative path / `assets/`
4. **Replace backend check**: `{{BACKEND_CHECK}}` → `claude --version` / "Verify running in Cursor" / nothing
5. **Replace invocation syntax**: `{{INVOKE:spec}}` → `/choochoo:spec` / "the spec skill" / "the choochoo-codex-spec skill"
6. **Arrange into directory structure** per backend
7. **Generate manifests**: `plugin.json` for Claude, `AGENTS.md` for Codex, nothing for Cursor

Run with `just build-plugins` or `python generate.py`. Output checked into git.

#### Commands

Three commands, each available across all three backends:

##### Install

Sets up Choo! Choo! in the current project. Idempotent — safe to re-run.

1. **Check prerequisites**: `bd` CLI, backend CLI (Claude/Cursor/Codex), `jq`, Python 3.10+
2. **Initialize beads**: `bd init` if `.beads/` doesn't exist
3. **Check for existing formulas**: Check `.beads/formulas/` for each bundled formula (`choochoo`, `shiny`, `rule-of-five`, `shiny-enterprise`, `shiny-secure`, `security-audit`, `code-review`, `design`). If any exist, ask user whether to skip or overwrite per file.
4. **Install runner**: `pip install <path-to-runner-package>`
5. **Copy formulas**: Copy all bundled formula files to `.beads/formulas/`
6. **Create spec directory**: `.choochoo/`
7. **Inject Beads/Choo Choo agent instructions**: Append a Choo Choo section to the project's agent context file (CLAUDE.md for Claude, `AGENTS.md` for Cursor/Codex). This section contains A-type operational knowledge: the `bd` commands the agent needs (`bd show`, `bd ready`, `bd close`), the molecule work loop, step lifecycle, and handoff behavior. If the file already contains a Choo Choo section, ask user whether to skip or overwrite. The injected content is static and does not depend on the formula — it teaches the agent how Beads works, not what workflow to follow.
8. **Verify**: Check CLI available (`choochoo --help`), spec directory exists, all formulas registered (`bd formula list`), agent context file contains Choo Choo section
9. **Recommend plugins**: Suggest `dev-browser` for UI verification

Output: Verification summary (pass/fail per check), next steps (spec → pour → run).

##### Spec

Generates or refines a structured task breakdown. Three modes based on current state.

**Spec file naming**: `.choochoo/{name}.spec.md`. Multiple specs per project. Name resolution: if provided, use it; if one spec exists, use it; if multiple, ask user; if none, suggest name from context.

**Mode 1 — Generate new spec** (no spec file exists):

1. Gather context — explore codebase (patterns, conventions, existing code) and research unfamiliar technology. Claude does this with parallel sub-agents; Codex/Cursor do inline exploration.
2. Generate spec at `.choochoo/{name}.spec.md` with:
   - YAML frontmatter: `title`, `created` (from `date +%Y-%m-%d`), `poured: []`, `iteration: 1`, `auto_discovery: false`, `auto_learnings: false`
   - `<project_specification>` with `<context>` section (existing patterns, integration points, new tech, conventions)
   - `<tasks>` with `<task id="..." priority="..." category="...">` elements
   - Each task: `<title>`, `<description>`, `<steps>`, `<test_steps>`, `<review></review>` (empty = ready)
3. Report: location, task count, instructions for review

**Mode 2 — Refine from review comments** (spec exists, non-empty `<review>` tags):

1. Parse all review comments
2. Process feedback: split tasks, add detail, combine, remove, etc.
3. Regenerate affected tasks, leave approved tasks unchanged
4. Clear `<review>` tags after processing
5. Increment frontmatter `iteration`

This is the review loop: `spec → user reviews → adds comments → spec → reviews → ... → pour`

**Mode 3 — Spec exists, no comments** (all `<review>` tags empty):

Ask user: regenerate from scratch / continue reviewing / proceed to pour.

**Format rules**: No XML declaration (`<?xml ...?>`). Markdown with XML-like tags, not true XML. Empty review tags as `<review></review>`, not self-closing. Categories: `functional`, `style`, `infrastructure`, `documentation`. Priorities: 1 (high) to 4 (backlog).

##### Pour

Converts spec tasks (or conversation context) into beads. The bridge from planning to execution.

**Source resolution**: Spec file (preferred) or conversation context. If no spec found, ask user: pour directly / create spec first / cancel.

**Formula mode selection** (ask user): Let the user select the formulas to use

**Formula selection** (workflow mode only): Use provided formula, auto-select if only one exists, or ask user.

**Task granularity** (critical): Spec tasks ≠ implementation tasks. Each spec task breaks down into 5-10 implementation tasks (molecules). Target: 15-30 molecules for a single feature, 50-100 for a feature set, 150-300 for a full application. Each molecule should be a coherent, testable slice of work.

**Acceptance criteria generation**: Each molecule gets machine-checkable criteria using the verification DSL:
- `<command>` — shell command, passes if exit code 0

Mix of complexity: 2-3 checks for simple tasks, 3-5 for standard, 5-8 for complex.

**Confirmation**: Show summary (spec task count, estimated molecules, mode, formula) and require user approval before pouring. Option to save preview to `.choochoo/pour-preview.md`.

**Pour process** (sequential, no sub-agents):

For each implementation task, two commands:

```bash
# Step A: Create molecule (or singular task)
bd mol pour <formula> \
  --var title="<title>" \
  --var task="<description>" \
  --var category="<category>"

# Step B: Set acceptance criteria + priority on root bead
bd update <root-id> \
  --acceptance "<DSL checks>" \
  --priority <0-4>
```

Molecules are poured without an assignee. The runner claims them at execution time via `bd update <id> --claim`.

**Post-pour**:
1. Verify beads: `bd show <id>` for each molecule root, check fields are set correctly
2. Update spec frontmatter: add root bead IDs to `poured` array
3. Archive spec: move to `.choochoo/archive/`

**Error recovery**: If pour fails mid-way, stop immediately, delete orphaned beads, report progress and failure, leave spec in place for retry.

**Review comment handling**: If tasks have unprocessed `<review>` content, offer to run spec first (recommended), ignore and pour anyway, or cancel.

---

# Technical Description

## Coding Guidelines

We follow DDD/Clean Architecture with four layers: domain, application, adapters, infrastructure.

```
src/
├── domain/                          # Domain models, no external deps
│   ├── molecule/
│   ├── compound/
│   └── ...
├── application/
│   ├── contracts/                   # Protocols (structural subtyping)
│   └── features/                    # Workflows
├── adapters/
│   ├── beads_client/                # bd CLI wrapper
│   ├── git_client/                  # git CLI wrapper
│   ├── backends/                    # Agent backends (Claude, Codex, Cursor)
│   └── ...
└── infra/
    └── cli/                         # CLI entry point, wiring, config
```

The dependency rule: inner layers don't import from outer layers. Infrastructure → Adapter → Application → Domain. Adapters implement Application contracts using Domain types. Application only uses Adapters using contracts and dependency injection.

### Tooling

- **uv** for package management and virtual environments
- **mypy** in strict mode for type checking
- **pytest** for testing

### Domain

Domain contains rich models that own their business logic. Avoid external dependencies.

```python
class Molecule:
    root_id: str
    steps: list[Step]
    status: Status
```

Each domain model is a single module file (e.g. `molecule.py`, `compound.py`). Use a package (folder) only when a model grows large enough to split.

Use proper encapsulation.

### Application

Application contains features, which consist of one or multiple workflows. Contracts are defined as `typing.Protocol` (structural subtyping — no explicit inheritance required):

```python
class Beads(Protocol):
    def ready_unassigned(self, limit: int) -> list[Bead]: ...
    def show(self, bead_id: str) -> Bead: ...
    def close(self, bead_id: str, reason: str) -> None: ...
    # etc.
```

Workflows use dependency injection via `__init__`:

```python
class WorkMoleculeWorkflow:
    def __init__(self, beads: Beads, session: AgentSession):
        self.beads = beads
        self.session = session

    def execute(self, molecule: Molecule) -> WorkResult:
        ...
```

Each workflow is a single module file (e.g. `work_molecule.py`). Use a package only when a workflow grows large enough to split.

Tests go in a parallel `tests/` tree following standard pytest convention.

- The return type may be used to compose workflows. Only entry point workflows may return `None`.
- Contracts are defined in `contracts/` and decoupled from the adapter layer.
- For testing, pass simple fakes (classes that match the Protocol) or use `unittest.mock`.

### Adapters

The adapter layer contains clients, stores and adapters:

- **Clients** communicate with external systems. The API boundary is inside the client — domain models are converted to/from external formats inside the client.
- **Stores** wrap DBs or similar. Stores use an Anti-Corruption Layer (built-in types only) to avoid coupling the schema to domain models.
- **Adapters** wrap external dependencies (and clients) and implement application contracts.
- Each adapter, client and store defines its own exceptions.
- Adapter implementations convert those exceptions to application-level exceptions.

To be clear: clients **never** leak from the adapter layer into the application layer (they do "leak" into the infra layer since they must be created somewhere!). Wrap them in an adapter if you want to use them on the application layer.

### Infrastructure

The infrastructure layer contains everything that actually runs the code:

- CLI (entry point, argument parsing)
- Config loading
- Object initialization and wiring

#### CLI Implementation

The old choochoo runner uses **Click** (`click >= 8.1`) for CLI argument parsing and **Rich** (`rich >= 13.0`) for TTY output formatting. Both are solid choices for v1.

**Entry point:** A Click command group with a default `run` subcommand. The main `choochoo` command invokes `run` when no subcommand is given. Additional subcommands (e.g. `unblock`) can be added later.

**Two output channels** (fully independent, following the spec's [Runner Output](#runner-output) design):

- **CLI display** (stdout) — Pretty, real-time output via Rich. An `OutputFormatter` protocol with two implementations: `RichOutputFormatter` (TTY — colors, spinners, live updates) and `PlainOutputFormatter` (pipes/CI — plain text, no ANSI escapes). The formatter receives parsed agent events and renders them. Suppressed by `--quiet-agent`.
- **Diagnostic logging** (stderr) — Standard `logging` module via Rich's `RichHandler`. Controlled by `LOGLEVEL` env var. Completely independent from the CLI display.

**Async runtime:** The runner loop is `async` (using `asyncio`). Agent subprocess management, NDJSON streaming, and signal handling all use asyncio primitives. The CLI entry point wraps the async runner in `asyncio.run()`.

**Signal handling:** `SIGUSR1` for handoff (PreCompact hook), `SIGINT`/`SIGTERM` for graceful shutdown. Signal handlers set flags that the async event loop checks.

**Packages:**

| Package | Purpose | Version |
|---------|---------|---------|
| `click` | CLI framework (entry point, argument parsing, subcommands) | >= 8.1 |
| `rich` | TTY output formatting (colors, spinners, structured display) | >= 13.0 |
| `platformdirs` | Cross-platform log directory (`user_log_dir("choochoo")`) | >= 4.0 |
| `tomllib` | Config TOML parsing (stdlib in Python 3.11+) | stdlib |
| `asyncio` | Async subprocess management, event loop, signal handling | stdlib |
| `signal` | SIGUSR1 handler registration | stdlib |

**Build system:** hatchling (via `pyproject.toml`). All dependency management via `uv`.

**Config loading:** TOML config from `~/.choochoo/config.toml` or `./.choochoo/config.toml` (local takes precedence). CLI flags override config values. The old runner uses a `merge_cli_overrides()` pattern: load file config first, then merge non-None CLI values on top.

### General Rules

- Break long functions into shorter functions.
- Prefer functional style over imperative loops.
- Tests go in a parallel `tests/` tree, following standard pytest convention.
- All dependencies managed via uv (`pyproject.toml`).
- Use a justfile to run tests, lint, and formatting.
- Tests are structured as follows:

```python
class TestObjectUnderTest:
    def test_method_returns_correctly(self): ...
    def test_method_fails_on_bad_input(self): ...

class TestOtherObject:
    ...
```

- Use pytest fixtures. Fixtures must not leak implementation details — if `beads_client()` returns a specific fake, name it `beads_client_with_empty_db` or similar.
- Domain model fixtures are shared across layers via `conftest.py` or a `test_support` package.
- Exception hierarchy: `ChooChooError` base, with `ApplicationError`, `AdapterError` subtypes. Adapters catch their own exceptions and raise application-level ones.


## Domain Models

We leave the details to the implementors. Some suggestions (validity TBD):

- **Molecule** — Root bead + ordered list of steps. Tracks `root_id`, `title`, `status`, `assignee`, `description`, `acceptance_criteria`. Owns the step list. Knows whether it's complete (all steps closed), partially complete, or blocked. Does not talk to `bd` — it's a pure in-memory representation hydrated by the adapter layer.
- **Step** — Individual step bead within a molecule. Tracks `step_id`, `title`, `status`, `close_reason`. Knows its position in the ordering. Status transitions: `open → in_progress → closed` (happy), `in_progress → blocked/deferred` (stuck), `closed → open` (Inspector reopen).
- **Compound** — Linear chain of molecules linked by `blocks` dependencies. Tracks the full chain (list of molecule root IDs) and the cursor (index of the current molecule). Knows the next molecule in the chain. Resolved once at startup from the cursor molecule's dependency chain.
- **ExitDiagnosis** — Classifies the agent's exit into one of the six outcomes from the exit diagnosis table: `Handoff`, `Completion`, `Blocked`, `UnexpectedExit`, `Timeout`, `Crash`. Inputs: whether SIGUSR1 was received, exit code, and step states (all closed, any blocked/deferred, steps remaining). Contains the priority/fall-through logic. Pure function, no I/O.
- **InspectorResult** — The outcome of a single Inspector run. Either `Passed`, `VerificationFailed(errors, retry_count)`, `Rejected(retry_count)`, `VoteRecorded(vote_count, threshold)`, or `VoteThresholdReached(vote_count)`. Holds error output for injection into bead comments. The Inspector itself is an application-layer workflow that produces this domain type.
- **RefineryResult** — The outcome of a merge attempt: `Merged(commit_sha)` or `MergeConflict(error)`. Determines whether the compound continues or stops.
- **AgentSession** — Represents one agent subprocess run. Tracks `pid`, `log_file_path`, accumulated `token_usage` (input, output, cache_read, cache_write), `cost`, `duration`, `exit_code`. Multiple sessions per molecule are possible (handoffs, retries). The token/cost summary aggregates across all sessions for a molecule.
- **TokenUsage** — Value object: `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens`, `cost_usd`. Supports addition (accumulate across sessions).
- **VerificationResult** — Outcome of running verification commands: `Passed` or `Failed(command, exit_code, stdout, stderr)`. Fails on first non-zero exit.
- **VerificationCommand** — A single shell command parsed from a molecule's `acceptance_criteria`. Passes if exit code 0, fails otherwise. Parsed from the newline-separated acceptance criteria string. The Inspector iterates these to produce `VerificationResult`s.

## Workflows

We leave the details to the implementors. Some suggestions (validity TBD):

Application-layer workflows that orchestrate the runner loop. Each workflow is a single module file under `application/features/`. Workflows compose via return types — one workflow's result feeds into the next.

- **RunCompound** — Top-level entry point. Picks a compound (§Picking a Compound), iterates through its molecules via the cursor, dispatches to WorkMolecule for each. Handles compound-level outcomes: all molecules done (success), molecule rejected/conflict (stop). Returns aggregate `TokenUsage` and final status.
- **WorkMolecule** — Processes a single molecule. Creates worktree (via Git adapter), builds prompt from bead description + context injection, launches agent (via Backend adapter), streams events to CLI output, waits for exit. Runs ExitDiagnosis on the result. Dispatches to Inspect on Completion, to HandleHandoff on Handoff. Returns the diagnosis and session data.
- **Inspect** — Runs verification commands from `acceptance_criteria`. On pass: dispatches to Refine. On failure: reopens steps, injects errors into bead comments, retries (up to `max_retries`). On block vote: records vote, checks threshold. Produces `InspectorResult`.
- **Refine** — Merge gate. Runs `git merge --ff-only` from worktree branch into feature branch. On success: cleans up worktree/branch, advances compound cursor. On conflict: stops compound. Produces `RefineryResult`.
- **HandleHandoff** — Kills current agent process, relaunches fresh agent in the same worktree. The new agent picks up from the worktree's file state. Returns new `AgentSession` for the replacement agent.
- **RecoverCrash** — The `--recover` entry point. Detects orphaned `choochoo/*` worktrees and branches, reconstructs compound state, resumes from the interrupted molecule. Alternative entry point to RunCompound.
- **Cleanup** — Removes worktrees and branches after a compound completes. On full success: tombstones beads via `bd delete`. On partial failure: leaves beads intact for manual inspection.

## Adapters

### Shell Adapter

Adapter for running processes. Avoids using `subprocess` invocations directly on the application layer.

### Beads DB Adapter

The runner communicates with beads by shelling out to the `bd` CLI with `--json` output. No direct SQLite access — `bd` handles migrations, blocked cache rebuilds, and query semantics.

Source to copy: `beads/integrations/beads-mcp/src/beads_mcp/bd_client.py` (`BdCliClient` class). This is an async Python client that wraps `bd` commands as subprocess calls and parses JSON output into Pydantic models.

Commands the runner needs:

| Command | Purpose |
|---------|---------|
| `bd ready --unassigned --limit 1 --json` | Find next molecule to work on |
| `bd show <id> --json` | Get bead details (description, acceptance criteria) |
| `bd update <id> --claim` | Claim a molecule (atomic CAS: sets assignee + status) |
| `bd update <id> --status in_progress` | Claim a step (set to in_progress before working it) |
| `bd close <id> --reason "..."` | Close a step or molecule |
| `bd mol pour <formula> --var ...` | Pour molecules (used by the Mayor plugin, not the runner) |
| `bd dep add <a> <b> --type blocks` | Chain molecules for execution order |
| `bd ready --mol <mol-id> --json` | Get ready steps within a molecule |
| `bd update <id> --status open` | Reopen a step (Inspector retry/vote) |
| `bd comment <id> "..."` | Add audit trail (errors, vote counts) |
| `bd delete <id>` | Tombstone a bead (cleanup on full success) |

The old choochoo runner (`choochoo/runner/src/choochoo/beads_client.py`) used direct SQLite via `aiosqlite`. This caused bugs: the hand-rolled `_READY_EPICS_QUERY` didn't match `bd ready` semantics (no sort policy, no label filtering, no deferred handling, no external deps). DON'T REPEAT THIS.

**Integration tests required:**

- `bd ready` returns only unblocked, unassigned molecules
- `bd ready` respects `blocks` dependencies (chained molecules surface in order)
- `bd close` on last step of molecule unblocks the next molecule in the chain
- `bd ready --mol <id>` returns ready steps within a molecule in dependency order
- `bd update --status in_progress` prevents other runners from claiming the same molecule
- Round-trip: pour → chain → claim → close steps → close molecule → next molecule unblocks

### Git Adapter

Adapter for git operations. Wraps the `git` CLI the same way the Beads DB Adapter wraps `bd`. The application layer calls typed methods instead of constructing shell commands.

Operations the runner needs:

| Method | Git Command | Used By |
|--------|-------------|---------|
| `create_worktree(branch, path)` | `git worktree add -b <branch> <path>` | Working a Molecule |
| `merge_ff_only(branch)` | `git merge --ff-only <branch>` | Refinery |
| `remove_worktree(path)` | `git worktree remove <path>` | Cleanup |
| `delete_branch(branch)` | `git branch -d <branch>` | Cleanup |
| `list_worktrees()` | `git worktree list --porcelain` | Crash Recovery |
| `list_branches(pattern)` | `git branch --list <pattern>` | Crash Recovery |

All methods raise `GitError` on non-zero exit. The adapter converts these to application-level exceptions (`WorktreeError`, `MergeConflictError`, etc.).

### Backend

The Backend is an adapter contract that each supported agent implements. It launches the agent as a subprocess, streams structured output events, and provides a handle for the runner to kill the process on timeout or handoff.

Each backend:

1. Builds the CLI command for its agent, including `--dangerously-skip-permissions` (or equivalent) and any extra CLI arguments from the runner config.
2. Spawns the subprocess with `stdout=PIPE` and `stderr=PIPE`.
3. Parses the agent's structured output stream (e.g. NDJSON) into a unified event stream.
4. Tees the raw output to the log file as it streams.
5. Exposes the subprocess handle so the runner can kill it.

**Implementations:**

- **ClaudeBackend**: `claude -p <prompt> --output-format stream-json --verbose --dangerously-skip-permissions [--model <model>] [args...]`. NDJSON on stdout. Shares stream parser with Cursor.
- **CodexBackend**: `codex exec --json [args...] <prompt>`. JSONL on stdout (different event schema from Claude/Cursor). Has its own stream parser (`codex_stream_parser`) with tool name aliasing (`command_execution` → `Bash`, `file_edit` → `Edit`, etc.) and event deduplication.
- **CursorBackend**: `agent -p --output-format stream-json --force [args...] <prompt>`. NDJSON on stdout. Shares stream parser with Claude, with Cursor-specific tool name mapping (`readToolCall` → `Read`, `grepToolCall` → `Grep`, etc.). Has an output timeout watchdog (120s default) — kills process if stdout goes silent.

**Extra CLI arguments:** The runner config and `--agent-args` CLI parameter allow users to pass additional flags to the agent CLI (e.g. `--model opus`, `--max-turns 50`). These are appended to the command built by the backend.

**Event types** parsed from the NDJSON stream:

| Event | Content | Display |
|-------|---------|---------|
| `TextEvent` | Agent's conversational output | Shown in CLI |
| `ThinkingEvent` | Agent's reasoning (extended thinking) | Shown in CLI |
| `ToolUseEvent` | Tool name + input (Bash command, file path, etc.) | Shown in CLI |
| `ToolResultEvent` | Tool output, including errors | Errors shown in CLI |
| `UsageEvent` | Token counts (input, output, cache read/write) | Accumulated, shown in summary |
| `ResultEvent` | Final result: duration, cost, success/failure | Shown in summary |

**Event pipeline:** The backend reads stdout from the subprocess line by line. Each line is:

1. Appended raw to the NDJSON log file (byte-for-byte tee, no parsing).
2. Parsed as JSON into a typed event object.
3. Yielded to the runner via an async iterator.

The runner receives each event and dispatches it:

- `TextEvent`, `ThinkingEvent`, `ToolUseEvent` → passed to the CLI formatter for real-time display (unless `--quiet-agent`).
- `ToolResultEvent` → only errors are displayed.
- `UsageEvent`, `ResultEvent` → accumulated across the session. Totals (token usage: input/output/cache, cost) are displayed at the end of each molecule.

The backend also captures stderr from the subprocess. Stderr is logged but not parsed — it's for agent diagnostics (e.g. Claude Code's own debug output when `--verbose` is used).

**Raw stream formats** (what gets tee'd to the log file):

**Claude Code** — NDJSON, four message types (`system`, `assistant`, `user`, `result`). Tool names are canonical (`Read`, `Edit`, `Bash`, `Grep`, `Glob`, `Write`). Usage on every assistant message. Content blocks can mix text and tool_use in a single message.

```jsonl
{"type":"system","subtype":"init","session_id":"...","model":"claude-opus-4-6","tools":["Bash","Read","Edit",...]}
{"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"I'll start by reading..."}],"usage":{"input_tokens":2,"output_tokens":28,"cache_read_input_tokens":13367}}}
{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"toolu_017K5vf","name":"Read","input":{"file_path":"src/auth.py"}}]}}
{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"toolu_017K5vf","content":"...file contents..."}]}}
{"type":"result","subtype":"success","duration_ms":7040,"num_turns":4,"total_cost_usd":0.42,"usage":{"input_tokens":125000,"output_tokens":18000,"cache_read_input_tokens":89000}}
```

**Cursor** — NDJSON, similar structure to Claude but with differences: tool names use Cursor's own format (`readToolCall`, `grepToolCall`, `strreplace`, etc.) that need mapping. Has additional `tool_call` and `tool_result` top-level message types alongside `assistant`/`user`. The existing choochoo parser handles both Claude and Cursor with Cursor-specific branches.

```jsonl
{"type":"system","subtype":"init","session_id":"...","tools":["Read","Edit","Bash","Grep","Glob"]}
{"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"I'll check the files..."}]}}
{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"toolu_abc123","name":"readToolCall","input":{"file_path":"src/auth.py"}}]}}
{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"toolu_abc123","content":"...file contents..."}]}}
{"type":"result","subtype":"success","cost_usd":0.034,"num_turns":4}
```

Cursor tool name mapping (from choochoo's stream parser): `read`/`readToolCall` → `Read`, `grep`/`grepToolCall` → `Grep`, `strreplace` → `Edit`, `shell` → `Bash`, `list` → `LS`, etc.

**Codex** — JSONL with a completely different event schema: explicit turn/item lifecycle events instead of message content blocks. Has 8 item types. The choochoo codex parser has its own tool name aliasing (`command_execution` → `Bash`, `file_edit` → `Edit`, etc.) and event deduplication (tracks `seen_tool_use_ids`).

```jsonl
{"type":"thread.started","thread_id":"..."}
{"type":"turn.started"}
{"type":"item.started","item":{"id":"item_1","type":"command_execution","command":"bash -lc ls","status":"in_progress"}}
{"type":"item.completed","item":{"id":"item_1","type":"command_execution","command":"bash -lc ls","status":"completed","exit_code":0,"aggregated_output":"README.md\nsrc/"}}
{"type":"item.started","item":{"id":"item_2","type":"agent_message","text":"I found the following files..."}}
{"type":"item.completed","item":{"id":"item_2","type":"agent_message","text":"I found the following files..."}}
{"type":"turn.completed","usage":{"input_tokens":24763,"output_tokens":122,"cached_input_tokens":24448}}
```

Codex item types: `agent_message`, `reasoning`, `command_execution`, `file_change`, `mcp_tool_call`, `web_search`, `todo_list`, `error`.


### Testing

#### Coverage

Use **pytest-cov** (coverage.py + pytest plugin) with branch coverage. Target: 90% code coverage. Not enforced via `fail_under` — agents are expected to meet this through thorough test writing, not a gate.

**No exceptions. No `# pragma: no cover`. No `exclude_also` patterns. No coverage exclusions of any kind.** The reason the target is 90% and not 100% is precisely so that exclusion pragmas are unnecessary. If code is hard to test, simplify the code.

#### Three Test Tiers

| Tier | Tests | May import | Mocks | Real I/O |
|------|-------|-----------|-------|----------|
| **Domain unit** | Domain models, state machines, business rules | `domain/` only | None | None |
| **Application unit** | Workflows, orchestration | `domain/`, `application/` | Adapter contracts (Protocol fakes) | None |
| **End-to-end** | The 17 runner paths | Everything | None | Real `bd`, real git, real agent |

#### Domain Unit Tests

No mocks. No I/O. No dependencies on application, adapter, or infrastructure layers. If a domain test needs a mock, the domain model has a design flaw — fix the model, not the test.

Domain tests cover the business logic defined in this spec:

- **State machines:** Step status transitions (§Step State Transitions), molecule lifecycle (§Molecule Lifecycle), compound traversal (§Compounds).
- **Exit diagnosis:** The six-row diagnosis table (§Exit Diagnosis Table). Includes the close-reason-failure-keyword edge case (footnote).
- **Failure keyword detection:** The keyword set from §Inspector (`blocked`, `escalated`, `deferred`, `abandoned`, `error`, `timeout`).
- **Inspector decisions:** Verification routing, vote counting against threshold, routing logic — all per §Inspector rules.
- **Molecule claimability:** Rules from §Picking a Compound.
- **Cleanup decisions:** Tombstone-on-full-success vs no-tombstone-on-partial-failure per §Cleanup.

#### Application Unit Tests

Adapter contracts are replaced with Protocol fakes. Fakes are named descriptively (`beads_with_one_ready_molecule`, `agent_that_exits_with_blocked_step`).

Application tests exercise the orchestration logic — how the runner coordinates calls to beads, git, and the agent backend. The specific workflows emerge from the domain models and contracts; the tests verify that the orchestration matches the runner loop described in §The Runner Loop and §Working a Molecule.

#### End-to-End Tests

Real agent. Real `bd`. Real git. One test per sequence diagram (Paths 1–17). The agent runs as a real subprocess against a real beads database and a real git repo.

**Everything runs in a temp directory.** Each test gets a fresh `tempfile.mkdtemp()` with an initialized git repo, `bd init`, the choochoo formula, and a poured compound matching that path's preconditions. The fixture tears down everything after each test. The agent must never touch the real working tree.

**Bead descriptions drive agent behavior.** The e2e tests pour beads with descriptions that tell the agent exactly what to do. For example, a Path 7 (block vote threshold) test pours a bead with a description like: _"This is a test scenario. Mark step-2 as blocked using `bd update <step-2-id> --status blocked`, then exit."_ The real agent reads the bead, follows the instruction, and produces the expected exit condition. This makes the tests deterministic despite using a real agent.

**Backend parameterization:** The e2e suite accepts a `--backend` parameter (`claude`, `cursor`, `codex`) so it can run against any supported agent.

```bash
just e2e --backend=claude
just e2e --backend=codex
just e2e --backend=cursor
```

**What the 17 tests verify:** Each test pours the right bead state for its path, runs the runner, and asserts on:

- Final bead statuses (via `bd show`)
- Worktree/branch existence (via `git worktree list`, `git branch`)
- Feature branch content (via `git log`)
- CLI output patterns (summary line, error messages)
- Agent launch count (from log file count)

The sequence diagrams (Paths 1–17 in [Runner Paths](#runner-paths--every-route-through-a-run)) define the preconditions and expected outcomes. The e2e tests are the executable form of those diagrams.

**Practical constraints:** E2e tests are slow (real agent sessions) and cost money (API calls). They are NOT part of the default `just test`. They run separately via `just e2e`.


### Example: Adding User Authentication to a Flask App

This walkthrough covers the full Choo! Choo! lifecycle using Approach A (spec → review → pour → run). The project is a Flask API with a PostgreSQL database. The user wants to add JWT-based authentication.

#### 1. Install

The user has Claude Code open in their project. They run the install command:

```
> /choochoo:install

✅ bd CLI found (v0.9.2)
✅ claude CLI found (v1.0.32)
✅ Python 3.12.4
✅ bd init — .beads/ created
✅ Formulas installed: 8 formulas in .beads/formulas/
✅ Spec directory created: .choochoo/
✅ Beads/Choo Choo instructions added to CLAUDE.md
✅ Runner installed: choochoo v0.1.0

Next steps:
  1. /choochoo:spec to create a task breakdown
  2. /choochoo:pour to create beads
  3. choochoo to run the train
```

#### 2. Spec

The user describes what they want, then runs the spec command:

```
> I want to add JWT authentication to the API. Users should be able to register,
> log in, and access protected endpoints. Use bcrypt for password hashing.
> Store refresh tokens in the database.

> /choochoo:spec auth
```

Claude explores the codebase, finds the existing Flask app structure, the SQLAlchemy models, the existing test setup, and generates:

`.choochoo/auth.spec.md`:

```markdown
---
title: JWT Authentication
created: 2026-02-22
poured: []
iteration: 1
auto_discovery: false
auto_learnings: false
---

<project_specification>

<context>
- Flask app with blueprints in src/api/
- SQLAlchemy models in src/models/, using Alembic for migrations
- Existing test suite uses pytest + pytest-flask, fixtures in tests/conftest.py
- No existing auth — all endpoints are currently unprotected
- PostgreSQL via psycopg2
</context>

<tasks>

<task id="auth-1" priority="1" category="infrastructure">
  <title>User model and migration</title>
  <description>
    Create a User model with id, email (unique), password_hash, created_at.
    Create a RefreshToken model with id, user_id (FK), token (unique, indexed),
    expires_at, revoked (bool). Generate Alembic migration.
  </description>
  <steps>
    - Add User model to src/models/user.py
    - Add RefreshToken model to src/models/refresh_token.py
    - Register models in src/models/__init__.py
    - Generate Alembic migration: alembic revision --autogenerate -m "add user and refresh token tables"
    - Apply migration: alembic upgrade head
  </steps>
  <test_steps>
    - Test User model creation and uniqueness constraint on email
    - Test RefreshToken model creation and FK relationship
    - Test migration applies and rolls back cleanly
  </test_steps>
  <review></review>
</task>

<task id="auth-2" priority="1" category="functional">
  <title>Auth service layer</title>
  <description>
    Create an auth service that handles registration (bcrypt hash, create user),
    login (verify password, issue JWT access + refresh tokens), token refresh
    (validate refresh token, issue new access token), and logout (revoke refresh
    token). Access tokens expire in 15 min, refresh tokens in 7 days.
  </description>
  <steps>
    - Create src/services/auth_service.py
    - Implement register(email, password) -> User
    - Implement login(email, password) -> {access_token, refresh_token}
    - Implement refresh(refresh_token) -> {access_token}
    - Implement logout(refresh_token) -> None
    - Add JWT encoding/decoding helpers using PyJWT
  </steps>
  <test_steps>
    - Test register creates user with hashed password
    - Test register rejects duplicate email
    - Test login returns valid JWT pair
    - Test login rejects wrong password
    - Test refresh issues new access token
    - Test refresh rejects expired/revoked token
    - Test logout revokes refresh token
  </test_steps>
  <review></review>
</task>

<task id="auth-3" priority="1" category="functional">
  <title>Auth endpoints</title>
  <description>
    Create a Flask blueprint with POST /auth/register, POST /auth/login,
    POST /auth/refresh, POST /auth/logout. Add a @require_auth decorator
    that validates the JWT access token from the Authorization header and
    injects the current user into the request context.
  </description>
  <steps>
    - Create src/api/auth.py blueprint
    - Implement POST /auth/register
    - Implement POST /auth/login
    - Implement POST /auth/refresh
    - Implement POST /auth/logout
    - Implement @require_auth decorator in src/api/middleware.py
    - Register blueprint in src/app.py
  </steps>
  <test_steps>
    - Test full register → login → access protected endpoint → refresh → logout flow
    - Test each endpoint with invalid input (missing fields, bad email format)
    - Test @require_auth rejects missing/expired/malformed tokens
    - Test @require_auth injects correct user into request context
  </test_steps>
  <review></review>
</task>

<task id="auth-4" priority="2" category="functional">
  <title>Protect existing endpoints</title>
  <description>
    Add @require_auth to all existing API endpoints. Update existing tests
    to authenticate before calling protected endpoints.
  </description>
  <steps>
    - Audit all existing endpoints in src/api/
    - Add @require_auth decorator to each
    - Update test fixtures to include an authenticated client
    - Update all existing endpoint tests to use authenticated client
  </steps>
  <test_steps>
    - Test that every existing endpoint returns 401 without token
    - Test that every existing endpoint still works with valid token
    - Ensure no existing test is broken
  </test_steps>
  <review></review>
</task>

</tasks>
</project_specification>
```

```
Spec created: .choochoo/auth.spec.md
  4 tasks (3 priority-1, 1 priority-2)

Review the spec and add feedback in <review> tags, then run /choochoo:spec again.
Or if everything looks good, run /choochoo:pour to create beads.
```

#### 3. Review

The user reads the spec and has feedback on two tasks. They edit the file directly:

```xml
<task id="auth-2" priority="1" category="functional">
  ...
  <review>Split JWT config (secret, expiry times) into environment variables.
  Don't hardcode the 15min/7day values.</review>
</task>

<task id="auth-3" priority="1" category="functional">
  ...
  <review>Add rate limiting to login and register endpoints.
  Use flask-limiter, 5 attempts per minute.</review>
</task>
```

Then re-run:

```
> /choochoo:spec auth
```

Claude processes the review comments, updates auth-2 and auth-3 to incorporate the feedback, clears the `<review>` tags, and increments `iteration: 2`. The user reviews again — looks good, all `<review>` tags are empty.

#### 4. Pour

```
> /choochoo:pour auth
```

The plugin reads the spec, selects the `choochoo` formula (the only one installed), and proposes a breakdown. Each spec task maps to one molecule. The plugin shows a summary:

```
Pour preview:

  Spec: .choochoo/auth.spec.md (4 tasks)
  Formula: choochoo (5 steps: design → implement → review → test → submit)
  Molecules: 4
  Chaining: auth-1 → auth-2 → auth-3 → auth-4 (linear)

  1. proj-mol-a1b2  User model and migration         (priority 1)
  2. proj-mol-c3d4  Auth service layer                (priority 1)
  3. proj-mol-e5f6  Auth endpoints                    (priority 1)
  4. proj-mol-g7h8  Protect existing endpoints        (priority 2)

  Acceptance criteria:
    All: pytest tests/ -x
    auth-1: alembic upgrade head && alembic downgrade -1 && alembic upgrade head
    auth-3: pytest tests/test_auth_endpoints.py -x

Proceed? [Y/n]
```

The user confirms. The plugin pours:

```bash
bd mol pour choochoo --var title="User model and migration" --var task="Create a User model with id, email (unique), password_hash, created_at. Create a RefreshToken model..."
# → proj-mol-a1b2 (root) with 5 step beads: design, implement, review, test, submit

bd update proj-mol-a1b2 --acceptance "pytest tests/ -x\nalembic upgrade head && alembic downgrade -1 && alembic upgrade head" --priority 1

bd mol pour choochoo --var title="Auth service layer" --var task="Create an auth service that handles registration (bcrypt hash, create user), login..."
# → proj-mol-c3d4

bd update proj-mol-c3d4 --acceptance "pytest tests/ -x" --priority 1

# ... (auth-3, auth-4 similarly)

# Chain them:
bd dep add proj-mol-c3d4 proj-mol-a1b2 --type blocks
bd dep add proj-mol-e5f6 proj-mol-c3d4 --type blocks
bd dep add proj-mol-g7h8 proj-mol-e5f6 --type blocks
```

```
✅ Poured 4 molecules (20 step beads)
   Compound: proj-mol-a1b2 → proj-mol-c3d4 → proj-mol-e5f6 → proj-mol-g7h8

   Spec archived: .choochoo/archive/auth.spec.md
   Run: choochoo
```

#### 5. Run

The user starts the train. It's 11pm, they're going to bed.

```bash
$ choochoo
```

The runner picks up the compound. `bd ready` returns `proj-mol-a1b2` (the only unblocked molecule). What follows is the runner output from §Runner Output — the runner creates a worktree, launches Claude, Claude reads the root bead (`bd show proj-mol-a1b2`), finds the task description (the full text from the spec), works through each formula step (design → implement → review → test → submit), closing each step bead as it goes.

The agent's session looks roughly like this from the inside:

**Design step:** Agent reads the existing models, the Alembic config, the project structure. Writes a brief design comment on the step bead summarizing the approach.

**Implement step:** Agent creates `src/models/user.py` and `src/models/refresh_token.py`, updates `__init__.py`, generates the Alembic migration. Runs `bd close proj-mol-a1b2.2`.

**Review step:** Agent reviews its own implementation — checks that the FK relationship is correct, that the unique constraint is on email, that the migration is reversible. Runs `bd close proj-mol-a1b2.3`.

**Test step:** Agent writes tests in `tests/test_models_user.py` and `tests/test_models_refresh_token.py`. Runs `pytest tests/` to verify. Runs `bd close proj-mol-a1b2.4`.

**Submit step:** Agent commits with a clear message: `"Add User and RefreshToken models with Alembic migration"`. Runs `bd close proj-mol-a1b2.5`.

Agent exits. The Inspector runs `pytest tests/ -x` and the Alembic round-trip check — both pass. The Refinery merges `choochoo/proj-mol-a1b2` into `feature/user-auth` via fast-forward. Worktree cleaned up. Next molecule (`proj-mol-c3d4`) unblocks.

The runner repeats for all 4 molecules. By morning:

```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━ 📊 Summary ━━━━━━━━━━

  ✓ proj-mol-a1b2  User model and migration
  ✓ proj-mol-c3d4  Auth service layer
  ✓ proj-mol-e5f6  Auth endpoints
  ✓ proj-mol-g7h8  Protect existing endpoints

  4 done, 0 failed, 0 remaining
  Tokens: in=892k out=124k cache=645k
  Total: 47m12s — $2.87
  All molecules complete
```

The user wakes up, reviews the `feature/user-auth` branch: 4 clean commits, tests passing, auth working. They open a PR.

#### What a Bead Looks Like

The root bead of `proj-mol-a1b2` after pouring (via `bd show proj-mol-a1b2 --json`):

```json
{
  "id": "proj-mol-a1b2",
  "title": "User model and migration",
  "status": "open",
  "issue_type": "molecule",
  "assignee": "",
  "priority": 1,
  "description": "Create a User model with id, email (unique), password_hash, created_at. Create a RefreshToken model with id, user_id (FK), token (unique, indexed), expires_at, revoked (bool). Register models in src/models/__init__.py. Generate Alembic migration.\n\nSteps:\n- Add User model to src/models/user.py\n- Add RefreshToken model to src/models/refresh_token.py\n- Register models in src/models/__init__.py\n- Generate Alembic migration\n- Apply migration\n\nTest steps:\n- Test User model creation and uniqueness constraint on email\n- Test RefreshToken model creation and FK relationship\n- Test migration applies and rolls back cleanly",
  "acceptance_criteria": "pytest tests/ -x\nalembic upgrade head && alembic downgrade -1 && alembic upgrade head",
  "source_formula": "choochoo",
  "dependencies": [
    {"type": "parent-child", "target": "proj-mol-a1b2.1"},
    {"type": "parent-child", "target": "proj-mol-a1b2.2"},
    {"type": "parent-child", "target": "proj-mol-a1b2.3"},
    {"type": "parent-child", "target": "proj-mol-a1b2.4"},
    {"type": "parent-child", "target": "proj-mol-a1b2.5"}
  ]
}
```

A step bead (`proj-mol-a1b2.2`, the implement step):

```json
{
  "id": "proj-mol-a1b2.2",
  "title": "implement",
  "status": "open",
  "description": "Implement the feature described in the root bead. Write the code, create necessary files, update imports. Do not commit yet — that happens in the submit step.",
  "dependencies": [
    {"type": "parent-child", "target": "proj-mol-a1b2"},
    {"type": "blocks", "blocked_by": "proj-mol-a1b2.1"}
  ]
}
```

The step bead description is generic — it comes from the formula. The task-specific context lives in the root bead. The agent reads both: `bd show proj-mol-a1b2` for what to build, `bd ready --mol proj-mol-a1b2` for what step to work on next.

#### Granularity

In this example, each spec task mapped 1:1 to a molecule. That's appropriate for a well-scoped feature like "add auth." Each molecule is a coherent, independently testable slice of work that one agent session can complete.

For larger features, a single spec task might split into multiple molecules at pour time. For example, "Auth endpoints" could become three molecules: one for register/login, one for refresh/logout, one for the middleware. The Pour plugin handles this decomposition — the spec defines the logical tasks, the pour defines the execution units.
