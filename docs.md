# Choo Choo Documentation

## Command Line Interface

Run `choochoo --help` for a complete documentation of the CLI. The configuration values specified in the CLI overrule those specified in the config.

---

## Notes on Beads

Choo Choo uses [Beads](https://github.com/steveyegge/beads) as its issue tracker. Beads is an AI-native, git-backed issue tracking system that lives directly in the repository.

### What is Beads?

Beads is a distributed issue tracker designed for AI coding agents. Instead of a web UI (Jira, Linear, GitHub Issues), beads stores issues locally in the repository and syncs them through git. This makes it perfect for autonomous agents that need to discover, claim, and close tasks without leaving the terminal.

### Data Model

Beads stores its data in two forms under `.beads/`:

- **JSONL files** (`.beads/issues.jsonl`) — the canonical, git-friendly representation. Each line is a JSON object representing an issue event (create, update, close, comment). This format merges cleanly across branches and produces readable diffs.
- **SQLite database** (`.beads/beads.db`) — a derived, queryable view rebuilt from the JSONL files. The `bd` CLI and the choochoo runner query this database for fast lookups (ready tasks, blocked tasks, epic children, etc.).

Git hooks keep the SQLite database in sync with the JSONL source of truth after commits and merges.

### Key Concepts

| Concept | Description |
|---------|-------------|
| **Bead** | A single issue/task. Has an ID, title, description, status, assignee, priority, acceptance criteria, and labels. |
| **Epic** | A bead of type `epic` that acts as a parent for a group of related child beads. The runner picks up epics, not individual child beads. |
| **Molecule** | A set of beads created from a formula. Pouring a formula creates a root epic and its child step beads with dependencies wired up automatically. |
| **Tombstone** | A deletion marker in the JSONL log. When a bead is deleted, a tombstone is written so that the deletion propagates through git sync. |

### Should You Check In `.beads/`?

- **For collaboration (recommended: yes)** — Checking in `.beads/` allows multiple developers and agents to share the task backlog. The JSONL format is designed for clean merges.
- **For solo/ephemeral use (optional: no)** — If you are the only one working on the project and don't need task persistence across clones, you can `.gitignore` it. Keep in mind that the SQLite database should generally be gitignored regardless (it's derived and can be rebuilt with `bd sync`).

### How Choo Choo Uses Beads

The choochoo runner interacts with beads through the `BeadsClient`, which queries and writes to `.beads/beads.db` directly via SQLite (no `bd` CLI subprocess needed at runtime). The runner:

1. **Queries** for the next ready epic assigned to the configured assignee (default: `ralph`).
2. **Claims** the epic atomically by setting `status = 'in_progress'` (prevents race conditions with parallel runners).
3. **Closes** child step beads and the epic after successful verification and commit.
4. **Blocks** epics that fail verification after max retries, adding a `[CRITICAL]` comment.

The plugin side (`/choochoo:pour`) uses the `bd` CLI to create beads from spec tasks using `bd mol pour` (formula mode) or `bd create` (singular mode).

---

## Diagrams

### From PRD to Beads

The full Choo Choo workflow transforms a product requirements document into committed code through four phases. The first two phases (Plan, Spec) involve the human; the last two (Pour, Ralph) are autonomous.

```mermaid
flowchart LR
    subgraph Human
        Plan["**Plan**<br/>You write a PRD<br/>or feature plan"]
        Spec["**Spec**<br/>Agent generates spec,<br/>you review via<br/>&lt;review&gt; tags"]
    end

    subgraph Agent["Agent (Plugin)"]
        Pour["**Pour**<br/>Agent breaks spec<br/>into granular beads<br/>with acceptance criteria"]
    end

    subgraph Runner["Runner (choochoo CLI)"]
        Ralph["**Ralph Loop**<br/>Runner orchestrates<br/>agent iterations:<br/>preflight → implement →<br/>verify → commit → close"]
    end

    Plan -->|"PRD / notes"| Spec
    Spec -->|"reviewed .spec.md"| Pour
    Pour -->|"beads in .beads/"| Ralph
    Ralph -->|"committed code"| Done["Done"]

    Spec -->|"refine"| Spec
```

The **Spec** phase is iterative: you add `<review>` comments to tasks and re-run the spec command until all review tags are empty. Once ready, **Pour** breaks each spec task into 5-10 granular implementation beads (molecules), each with machine-checkable acceptance criteria using the verification DSL. The **Ralph Loop** then works through the beads autonomously: preflight checks, prompt construction, agent execution, hard verification, git commit, and bead closure.

### Ralph Loop

Each iteration of the Ralph loop follows this sequence. The runner drives the entire flow; the agent's scope is limited to implementation and self-verification.

```mermaid
sequenceDiagram
    participant CC as .choochoo/
    participant R as Runner
    participant B as Beads
    participant A as Agent
    participant S as Shell
    participant G as Git

    Note over R: Iteration Start

    Note over R,G: ── Preflight ──
    R->>CC: Read state.md (commit hash)
    CC-->>R: commit_hash, body
    R->>G: git rev-parse HEAD
    G-->>R: current HEAD hash
    R->>R: Compare state commit vs HEAD
    alt State is stale
        R-->>R: Exit (stale_state)
    end
    R->>G: git diff --name-only (check clean worktree)
    G-->>R: dirty files (excl. transient)
    alt Dirty tracked files
        R-->>R: Exit (preflight_failed)
    end
    R->>S: Run health check commands
    S-->>R: exit codes
    alt Health check fails
        R-->>R: Exit (preflight_failed)
    end

    Note over R,B: ── Query & Claim ──
    R->>B: next_ready_epic(assignee)
    B-->>R: EpicWithChildren (epic + steps)
    alt No ready epics
        R-->>R: Exit (no_work)
    end
    R->>B: claim_epic_if_open(epic_id)
    B-->>R: claimed? (atomic open→in_progress)
    alt Claim race lost
        R->>R: Skip, try next iteration
    end

    Note over R,A: ── Agent Execution ──
    R->>CC: Read state.md body
    CC-->>R: previous context
    R->>R: Build ImplementationPrompt (task, steps, state, result path)
    R->>A: Launch agent with prompt
    A->>A: Read state, get bearings
    A->>A: Implement changes
    A->>A: Self-verify (tests, types, lint)
    A->>CC: Write iteration-result-{id}.json
    A->>CC: Update state.md body
    A-->>R: Stream events (text, tool use, usage)

    Note over R,G: ── Post-Processing ──
    R->>CC: Read iteration-result-{id}.json
    CC-->>R: IterationResult (outcome, files, commit msg)

    alt outcome = blocked
        R->>B: add_comment (reason)
        R->>B: update_status → blocked
        Note over R: Skip to next iteration
    end

    alt outcome = done AND verification enabled
        R->>S: Run global verification checks
        S-->>R: check results
        R->>S: Run acceptance criteria (DSL checks)
        S-->>R: check results

        alt Verification fails
            alt Retries remaining
                R->>R: Build RetryPrompt with error context
                R->>A: Re-launch agent (working tree preserved)
                Note over R,A: Retry loop (max 3 attempts)
            else Max retries exhausted
                R->>B: add_comment("[CRITICAL] Failed verification")
                R->>B: update_status → blocked
                R->>G: git checkout -- . && git clean -fd
                Note over R: Changes discarded
            end
        end

        alt Verification passes
            R->>CC: Delete iteration-result-{id}.json
            R->>G: git add (actual changed files)
            R->>G: git commit -m "..." (as Ralph)
            G-->>R: new commit hash
            R->>CC: Update state.md commit hash
            R->>B: Close child step beads
            R->>B: add_comment (summary notes)
            R->>B: Close epic
        end
    end

    Note over R: Next Iteration (or exit)
```

**Exit conditions:** The runner exits the loop when any of these occur:
- Max iterations reached (`max_iterations`)
- No ready work available (`no_work`)
- Preflight fails (`preflight_failed` or `stale_state`)
- Graceful shutdown signal (`SIGTERM` finishes current iteration; `SIGINT` aborts immediately)

---

## Plugin Specification

### Install

The install command (`/choochoo:install` in Claude, `choochoo-codex-install` skill in Codex) sets up Choo Choo in a project. It performs the following steps:

1. **Prerequisites check** — Verifies that `bd` (Beads CLI), `claude`/`codex` (agent CLI), `jq`, and Python 3.10+ are installed.
2. **Initialize beads** — Runs `bd init` if `.beads/` does not exist.
3. **Install the choochoo Python package** — Runs `pip install` on the runner package, making the `choochoo` CLI available.
4. **Copy formula** — Copies `choochoo.formula.toml` into `.beads/formulas/`.
5. **Create spec directory** — Creates `.choochoo/` for spec files and state.
6. **Verify installation** — Checks that `choochoo --help` works, `.choochoo/` exists, and the formula is registered in `bd formula list`.

If any files already exist, the install command asks whether to skip or overwrite each one.

After installation, the next steps are:
1. `/choochoo:spec` to generate a spec from your plan
2. Review and approve tasks in the spec
3. `/choochoo:pour` to create beads
4. `choochoo` to start the autonomous loop

**Adding more formulas:** You can add custom formulas by placing `.toml` files in `.beads/formulas/`. See the [formulas documentation](https://github.com/maltekliemann/choochoo-claude/blob/main/docs/formulas.md) for the full specification.

### Spec

The spec command (`/choochoo:spec [source-file] [spec-name]`) generates or refines a structured specification from a plan or conversation context. Specs are stored at `.choochoo/{name}.spec.md`.

#### Arguments

| Argument | Required | Description |
|----------|----------|-------------|
| `source-file` | No | Path to a plan file. Falls back to conversation context if omitted. |
| `spec-name` | No | Name for the spec (e.g., `user-auth`). Auto-suggested if omitted. |

#### Modes of operation

| Mode | Trigger | Behavior |
|------|---------|----------|
| Generate new | Target spec does not exist | Gathers codebase context via sub-agents, generates spec from plan |
| Refine | Spec exists with non-empty `<review>` tags | Processes review feedback, updates tasks, clears review tags, increments `iteration` counter |
| Prompt | Spec exists with empty `<review>` tags | Asks whether to regenerate, continue reviewing, or proceed to pour |

#### Spec Format

Specs use YAML frontmatter + XML-like tags in Markdown. Each task has an `id`, `priority`, `category`, `<title>`, `<description>`, `<steps>`, `<test_steps>`, and a `<review>` tag. An empty `<review></review>` marks a task as ready to pour. Non-empty review content triggers refinement on the next `/choochoo:spec` run.

#### The Review Loop

```mermaid
flowchart LR
    Generate["/choochoo:spec<br/>(generate)"] --> Review["You review<br/>the spec"]
    Review -->|"add review<br/>comments"| Refine["/choochoo:spec<br/>(refine)"]
    Refine --> Review
    Review -->|"all reviews<br/>empty"| Pour["/choochoo:pour"]
```

#### Iteration Tracking

The frontmatter `iteration` field increments each time the spec is processed, providing a history of how much the spec has evolved.

### Pour

The pour command (`/choochoo:pour [target-tasks] [spec-file] [formula]`) creates beads from a reviewed spec.

#### Arguments

| Argument | Required | Description |
|----------|----------|-------------|
| `target-tasks` | No | Target number of implementation tasks (molecules). Defaults vary by project size. |
| `spec-file` | No | Spec name or path. Auto-detected if only one spec exists. |
| `formula` | No | Formula name. Auto-selected if only one exists, otherwise prompted. |

#### Workflow Modes

The user is asked to select a mode:

- **Workflow formula (recommended)** — Creates molecules via `bd mol pour`, each with structured workflow steps (bearings, implement, verify, commit, and optional gap-review/learning-capture). Best for production features.
- **Singular tasks** — Creates simple beads via `bd create` with inline execution instructions. Good for exploration, research, and one-off tasks.

#### Task Granularity

Spec tasks are high-level features. Pour breaks each spec task into 5-10 granular implementation molecules. Each molecule should be a coherent, testable slice of work — not so large it's hard to review, not so small it's wasteful.

#### Standard Layout of a Poured Molecule

```mermaid
flowchart TD
    Epic["Epic (root bead)<br/>assignee: ralph<br/>acceptance_criteria: DSL checks"]
    Bearings["bearings<br/>assignee: ralph-subagent-bearings"]
    Implement["implement<br/>assignee: ralph-subagent-implement"]
    Verify["verify<br/>assignee: ralph-subagent-verify"]
    Commit["commit<br/>assignee: ralph-inline-commit"]
    GapReview["gap-review (conditional)<br/>assignee: ralph-inline-gap-review"]
    LearningCapture["learning-capture (conditional)<br/>assignee: ralph-inline-learning-capture"]

    Epic --> Bearings
    Bearings --> Implement
    Implement --> Verify
    Verify --> Commit
    Commit --> GapReview
    Commit --> LearningCapture
```

#### Database Layout of a Poured Molecule

One iteration of Ralph works on one epic. Here is what that epic and its children look like as rows in `issues` (shown as JSON for readability). The `dependencies` table wires the parent-child relationships.

```json
// === Epic (root bead) — this is what the runner picks up ===
{
  "id": "proj-mol-x7k",
  "title": "Add login form with validation",
  "status": "open",
  "assignee": "ralph",
  "priority": 1,
  "issue_type": "epic",
  "description": "# ORCHESTRATOR: Add login form with validation\n\nYou coordinate child steps for this task.\n\n## Task\n**Category:** functional\n\nCreate a login form component with email/password fields and client-side validation.\n\n## Execution Loop\n...",
  "acceptance_criteria": "bash: uv run pytest tests/test_login.py -q\nfile_exists: src/components/auth/LoginForm.tsx\nbash: uv run mypy src/components/auth/ --no-error-summary"
}

// === Child step beads (created by `bd mol pour` from the formula) ===
{
  "id": "proj-mol-x7k-bearings",
  "title": "Get bearings for Add login form with validation",
  "status": "open",
  "assignee": "ralph-subagent-bearings",
  "priority": 0,
  "issue_type": "task",
  "description": "# BEARINGS PHASE\n\n## Goal\n1. Verify the codebase is in a healthy state\n2. Understand the relevant code for this task\n...",
  "acceptance_criteria": ""
}

{
  "id": "proj-mol-x7k-implement",
  "title": "Implement Add login form with validation",
  "status": "open",
  "assignee": "ralph-subagent-implement",
  "priority": 1,
  "issue_type": "task",
  "description": "# IMPLEMENTATION PHASE\n\n## Goal\nMake the code changes to implement the feature/fix.\n...",
  "acceptance_criteria": ""
}

{
  "id": "proj-mol-x7k-verify",
  "title": "Verify Add login form with validation",
  "status": "open",
  "assignee": "ralph-subagent-verify",
  "priority": 2,
  "issue_type": "task",
  "description": "# VERIFICATION PHASE\n\n## Goal\nValidate that the implementation works correctly.\n...",
  "acceptance_criteria": ""
}

{
  "id": "proj-mol-x7k-commit",
  "title": "Commit Add login form with validation",
  "status": "open",
  "assignee": "ralph-inline-commit",
  "priority": 3,
  "issue_type": "task",
  "description": "# COMMIT PHASE\n...",
  "acceptance_criteria": ""
}
```

```json
// === dependencies table (parent-child relationships) ===
[
  { "issue_id": "proj-mol-x7k-bearings",  "depends_on_id": "proj-mol-x7k", "type": "parent-child" },
  { "issue_id": "proj-mol-x7k-implement", "depends_on_id": "proj-mol-x7k", "type": "parent-child" },
  { "issue_id": "proj-mol-x7k-verify",    "depends_on_id": "proj-mol-x7k", "type": "parent-child" },
  { "issue_id": "proj-mol-x7k-commit",    "depends_on_id": "proj-mol-x7k", "type": "parent-child" }
]

// === labels table ===
[
  { "issue_id": "proj-mol-x7k-bearings",  "label": "ralph-step" },
  { "issue_id": "proj-mol-x7k-bearings",  "label": "bearings" },
  { "issue_id": "proj-mol-x7k-implement", "label": "ralph-step" },
  { "issue_id": "proj-mol-x7k-implement", "label": "implement" },
  { "issue_id": "proj-mol-x7k-verify",    "label": "ralph-step" },
  { "issue_id": "proj-mol-x7k-verify",    "label": "verify" },
  { "issue_id": "proj-mol-x7k-commit",    "label": "ralph-step" },
  { "issue_id": "proj-mol-x7k-commit",    "label": "commit" }
]
```

#### The Role of `acceptance_criteria`

Notice that `acceptance_criteria` lives only on the **epic (root bead)**, not on the child steps. This is the key field for the runner's post-processing. After the agent exits:

1. The runner reads `acceptance_criteria` from the epic.
2. It parses the string line-by-line using the verification DSL.
3. It executes each check (alongside any global `[verification].checks` from `choochoo.toml`).
4. If any check fails, the runner retries (up to `max_retries`), then blocks the epic.

#### Verification DSL Reference

| Check Type | Syntax | Passes when |
|------------|--------|-------------|
| `bash` | `bash: <command>` | Command exits with code 0 |
| `file_exists` | `file_exists: <path>` | File exists at the given path |
| `file_not_exists` | `file_not_exists: <path>` | File does NOT exist (for deletion tasks) |

Lines starting with `#` are comments. Blank lines and non-DSL lines (plain English) are silently skipped. The command after `bash:` is passed to `sh -c`, so pipes and `&&` work.

#### After Pouring

1. The spec's frontmatter `poured` array is updated with created bead IDs for traceability.
2. If all tasks were poured successfully, the spec is archived to `.choochoo/archive/`.
3. Tasks are now ready for the Ralph loop: `choochoo`.

---

## Choo Choo Config

Configuration is loaded from `choochoo.toml` in the project root. CLI flags override config file values. If no config file exists, sensible defaults are used.

### Top-Level Fields

| Field | Type | Default | CLI Flag | Description |
|-------|------|---------|----------|-------------|
| `backend` | string | `"claude"` | `--backend` | Agent backend to use. One of `claude`, `codex`, `cursor`. |
| `max_iterations` | int | `100` | `--max-iterations` | Maximum number of iteration loops before stopping. |
| `assignee` | string | `"ralph"` | `--assignee` | Assignee name used to query beads for tasks. |
| `verbose` | bool | `false` | `--verbose` | Enable verbose output with additional detail. |
| `quiet` | bool | `false` | `--quiet` | Suppress non-essential output. |
| `timestamps` | bool | `null` | `--timestamps/--no-timestamps` | Elapsed-time timestamp prefixes. Defaults to on for TTY, off for piped output. |
| `max_startup_orphan_resets` | int | `0` | — | Max number of orphaned in-progress tasks to reset to `open` at startup. `0` disables recovery. |
| `state_file` | string | `".choochoo/state.md"` | — | Path to the runner state file. |
| `result_file_dir` | string | `".choochoo/"` | — | Directory where the agent writes `iteration-result-{bead_id}.json`. |

### `[backends.<name>]`

Per-backend CLI argument configuration. Each backend can have an `args` array that is forwarded to the underlying CLI tool.

```toml
[backends.claude]
args = ["--dangerously-skip-permissions"]

[backends.codex]
args = ["--full-auto"]

[backends.cursor]
args = ["--force"]
```

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `args` | list[string] | See above | CLI arguments forwarded to the backend subprocess. |

### `[health_check]`

Pre-flight health checks run before each iteration. If any check fails, the runner exits.

```toml
[health_check]
checks = ["bash: just check"]
enabled = true
timeout = 120.0
allow_dirty_worktree = false
```

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `checks` | list[string] | `[]` | Verification DSL checks to run before each iteration (e.g., `"bash: just check"`). |
| `enabled` | bool | `true` | Whether pre-flight health checks are enabled. |
| `timeout` | float | `120.0` | Timeout in seconds for each health check command. |
| `allow_dirty_worktree` | bool | `false` | If `false`, the runner exits when modified tracked files are detected (excluding `.choochoo/state.md` and result files). Set to `true` to run with unrelated local changes. |

### `[verification]`

Post-iteration verification runs after the agent writes its result file. Combines global checks from config with per-task checks from the bead's `acceptance_criteria` field.

```toml
[verification]
checks = ["bash: just check"]
max_retries = 3
enabled = true
timeout = 120.0
```

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `checks` | list[string] | `[]` | Global verification DSL checks run after every iteration. |
| `max_retries` | int | `3` | Number of retry attempts when verification fails. After this, the bead is marked blocked. |
| `enabled` | bool | `true` | Whether post-iteration verification is enabled. |
| `timeout` | float | `120.0` | Timeout in seconds for each verification command. |

### Example Config

```toml
backend = "codex"
max_iterations = 200
assignee = "ralph"

[health_check]
checks = ["bash: just check"]

[verification]
checks = ["bash: just check"]
max_retries = 3

[backends.codex]
args = [
  "--skip-git-repo-check",
  "--dangerously-bypass-approvals-and-sandbox",
  "--model", "gpt-5.3-codex",
  "--config", "model_reasoning_effort=\"xhigh\"",
]
```

---

## Contributor Notes

Use `just` for development:

```shell
Available recipes:
    check        # lint and unit tests
    codex *ARGS  # codex e2e tests (requires `codex login` + network)
    cursor *ARGS # cursor e2e tests (requires `agent login` or CURSOR_API_KEY + network)
    fmt *ARGS    # format code
    install      # install choochoo globally
    lint *ARGS   # mypy and check formatting
    test *ARGS   # unit tests
```

### Debugging

Use `LOGLEVEL={info,debug,warn,error}` for logging. Run Choo Choo using

```shell
LOGLEVEL=debug choochoo 2> .choochoo/debug.log
```

for readable output without losing debug logs.

---

## Miscellaneous

### My Setup

- Run Ubuntu 24.04 VM with a shared folder between host and guest using Parallels Desktop
- Use `resources/firewall.sh` to block unexpected egress
- Keep MacBook open and use `caffeinate` to avoid sleep (if you want to use [Amphetamine](https://apps.apple.com/de/app/amphetamine/id937984704?l=en-GB&mt=12Amphetamine) which isn't open source)
- Use MCP server for memory

### Thoughts

- Version control handling is brittle - it might be better to completely rely on the agents to handle Git commits
- Future versions should remove the state file and double down on the conviction that all memory should be handled by a separate system
