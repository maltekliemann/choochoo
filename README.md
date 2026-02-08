# Choo Choo

🚂 Choo Choo - hits you like a freight train!

**[Documentation](docs.md)** | **[Claude Plugin](https://github.com/maltekliemann/choochoo-claude)** | **[Codex Plugin](https://github.com/maltekliemann/choochoo-codex)** | **[Cursor Plugin](https://github.com/maltekliemann/choochoo-cursor)**

- [What is Choo Choo?](#what-is-choo-choo)
- [Design Thesis](#design-thesis)
- [Safety Warning](#safety-warning)
- [Project Structure](#project-structure)
- [Getting Started](#getting-started)
  - [Requirements](#requirements)
  - [Runner Installation](#runner-installation)
  - [Agentic Coding Tool Plugin](#agentic-coding-tool-plugin)
  - [Your First Choo Choo Run](#your-first-choo-choo-run)
  - [Customization](#customization)
- [Further Reading](#further-reading)

---

## What is Choo Choo?

Choo Choo is a Ralph Coding toolset forked off of [Choo Choo Ralph by M.J. Meyer](https://github.com/mj-meyer/choo-choo-ralph) and based on the [Ralph Wiggum Technique](https://ghuntley.com/ralph/).

Choo Choo translates product requirements documents (PRDs) to autonomous work handled by AI coding agents in four steps:

- **Plan** - You plan a new feature
- **Spec** - Agent creates a specification, you review
- **Pour** - Agent creates actionable tickets and stores them in a DB
- **Loop** - Agent executes the tickets in a loop

```mermaid
flowchart LR
    subgraph You
        Plan["🧠 **Plan**<br/>Write a PRD or<br/>feature plan"]
    end

    subgraph Plugin["Plugin (Spec & Pour)"]
        Spec["📋 **Spec**<br/>Agent generates spec,<br/>you review"]
        Pour["🫗 **Pour**<br/>Agent breaks spec<br/>into granular beads"]
    end

    subgraph Runner["Runner (choochoo CLI)"]
        Ralph["🚂 **Ralph Loop**<br/>Autonomous iteration:<br/>preflight → implement →<br/>verify → commit"]
    end

    Plan -->|"PRD"| Spec
    Spec -->|"reviewed spec"| Pour
    Spec -->|"refine"| Spec
    Pour -->|"beads"| Ralph
    Ralph -->|"working code"| Done["✅ Done"]
```

The **Ralph loop** runs autonomously. Each iteration processes one epic:

```mermaid
flowchart LR
    subgraph runner_pre ["Runner"]
        Preflight["Preflight<br/>(state, health)"]
        Claim["Query & Claim<br/>epic"]
    end

    subgraph agent ["Agent"]
        Bearings["Bearings"]
        Implement["Implementation"]
        Verify["Self-Verify"]
        Result["Write<br/>result.json"]
    end

    subgraph runner_post ["Runner"]
        AC["Acceptance<br/>Criteria"]
        Commit["Git Commit<br/>(as Ralph)"]
        Close["Close<br/>Beads"]
    end

    Preflight --> Claim
    Claim --> Bearings
    Bearings --> Implement
    Implement --> Verify
    Verify --> Result
    Result --> AC
    AC -->|pass| Commit
    Commit --> Close
    Close -->|"next epic"| Preflight
    AC -->|"fail (retries left)"| Bearings
    AC -->|"fail (max retries)"| Blocked["🚫 Blocked"]
```

Choo Choo currently supports the following agentic coding tools:

- Claude Code
- Codex
- Cursor

---

## Design Thesis

The original Choo Choo Ralph [051ee8](https://github.com/mj-meyer/choo-choo-ralph/commit/051ee8bc620d3f59fc0e4e1b149ef482eeeff64c) follows the following thesis:

> Most autonomous coding setups fall into two traps:
>
> **Too simple** — Run Claude in a loop, hope for the best, watch it spiral when something breaks
> **Too complex** — Build elaborate orchestration that's harder to debug than the code it writes
>
> [...]
>
> The thesis: Simple loop + structured workflows + persistent memory = autonomous coding that actually works.

We wish to extend this further by adding bells and whistles to the original concept until we're trespassing to **too complex** territory:

- **Dedicated runner** - No more installing shell scripts
- **No harvesting cart** - Memory should be handled using MCP + vector DB (or whatever else is SOTA)
- **Acceptance criteria** - Throw the task back to the agent on failure
- **Agentic coding tool abstraction** - Multi-backend support (currently supporting Claude Code, Codex and Cursor)

The tooling now consists of two major building blocks: the Choo Choo CLI `choochoo` and the Choo Choo plugin for your favorite agentic coding tool.

---

## Safety Warning

To get good results, you will have to run your agents with maximum permissions. Only use Choo Choo in a properly sandboxed environment, but be aware that this still leaves you vulnerable to leaking sensitive information.

> [!IMPORTANT]
> By using this project, you accept full responsibility for any consequences.

In only use Choo Choo in a VM with an outbound firewall. Domains required for tool installation and tests are manually whitelisted.

---

## Project Structure

This repository contains the Choo Choo `runner/` and documentation. The other repositories in the family contain plugins for the supported coding tools:

- Claude Code: https://github.com/maltekliemann/choochoo-claude
- Codex: https://github.com/maltekliemann/choochoo-codex
- Cursor: https://github.com/maltekliemann/choochoo-cursor

---

## Getting Started

### Requirements

Choo Choo requires the following tools:

- [Beads](https://github.com/steveyegge/beads), distributed, git-backed graph issue tracker for AI agents. Instructions here: https://github.com/steveyegge/beads/blob/main/docs/INSTALLING.md
- [jq](https://github.com/jqlang/jq)
- Python 3.10 and either pip or uv
- Agentic coding tool

### Runner Installation

To install the Choo Choo runner, execute one of the following:

- (Recommended) `just install` (if you have just and uv)
- `uv tool install {{runner}}` (if you have uv)
- `pip install runner/` (if you have pip)

You can now run `choochoo` in terminal.

### Agentic Coding Tool Plugin

You also need the Choo Choo plugin for your agentic coding tool to execute the spec and pour steps. Install the plugin by following the steps in one of the supported ACTs:

- Claude Code: https://github.com/maltekliemann/choochoo-claude
- Codex: https://github.com/maltekliemann/choochoo-codex
- Cursor: https://github.com/maltekliemann/choochoo-cursor

### Your First Choo Choo Run

- Go to your project and open your ACT (`claude`, `codex`, open Cursor IDE)
- Use the `choochoo-install` command/skill to let your agent guide you through the setup
- Design a PRD `new-feature.md` for a new feature in your project
- (*) Use the `choochoo-spec new-feature.md` command/skill and let your agent create a specification
- Your agent will give you the location of the spec
- Review the spec and make change requests using the XML `<review>` tag
- Continue to call `choochoo-spec new-feature.md` and review until you are satisfied
- Use `choochoo-pour` to let your agent create tickets (larger tasks will be broken into multiple tickets)
- Create a `choochoo.toml` config in your project root (sample configs for all supported ACTs can be found in `resources/`; see [docs.md](docs.md) for a complete specification)
- Run `choochoo` - you should see something like this:

```bash
parallels@ubuntu-linux-2404:/media/psf/airlock/choochoo-family/choochoo$ LOGLEVEL=debug choochoo 2> debug.log
🚂 choo choo!
[0:00] ⚠️  Created new state file at .choochoo/state.md (commit 3030898a)
[0:00] 📿 38 task(s) ready:
  ○ choo-choo-ralph-mol-mol-capd: CliBeadsWriter class skeleton with error handling
  ○ choo-choo-ralph-mol-mol-8mhs: CliBeadsWriter.update_status via bd CLI
  ○ choo-choo-ralph-mol-mol-svtn: CliBeadsWriter.claim_epic_if_open with read-then-write pattern
[...]
  ○ choo-choo-ralph-mol-mol-z9e2: Update docs.md with  config and worktree lifecycle
  ○ choo-choo-ralph-mol-mol-fxw3: Update README.md flow diagrams for worktree architecture
  ○ choo-choo-ralph-mol-mol-im44: Update contributor notes and remove brittle version control note
────────────────────────────────────────────────── [0:09] Iteration 1 ──────────────────────────────────────────────────
[0:09] 🛫 ✅ Pre-flight OK
[0:09] 📿 choo-choo-ralph-mol-mol-capd: CliBeadsWriter class skeleton with error handling (3 steps)
[0:09] 🤖 Agent started
[0:16] 🗣️ I'll start by getting my bearings on this task. Let me explore the project structure and understand the existing pattern [...]
[0:16] 🔧 Read /media/psf/airlock/choochoo-family/choochoo/.choochoo/state.md
[0:16] 🔧 LS path=/media/psf/airlock/choochoo-family/chooc [...], ignore=[], toolCallId=toolu_bdrk_01BbHfEvCq3QsfL1LoiV8Cx5
[0:16] 🔧 LS path=/media/psf/airlock/choochoo-family/chooc [...], ignore=[], toolCallId=toolu_bdrk_017YjFk9cFQn9fDdS4puYnFF
[0:20] 🗣️ Now let me examine the existing `beads_client.py` to understand the current patterns, and also check `subprocess_utils.p [...]
[...]
```

### Customization

The `choochoo-install` will create `.beads/` and `.choochoo/` folders. You can add new formulas to the `./beads/formulas` for different types of tasks.

---

## Further Reading

- [Ralph Wiggum as a "software engineer"](ghuntley.com/ralph)
- [11 Tips For AI Coding With Ralph Wiggum](https://www.aihero.dev/tips-for-ai-coding-with-ralph-wiggum)
- [Effective harnesses for long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)
