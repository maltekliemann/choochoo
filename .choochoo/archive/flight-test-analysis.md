# Flight Test Analysis — Runner v2 Issues

Analysis of `flight_test.log` (32 iterations, git-camo project) against
`prd-runner-v2.md`. Focuses on hard verification, git usage, and beads cleanup.

---

## 1. Hard Verification / DSL — Completely Absent

No hard verification is happening at all. The PRD specifies the runner should
parse `acceptance_criteria` into `VerificationCheck` instances and execute them
after the agent exits (step 7 in the iteration flow). The log shows zero
evidence of this:

- No `BashCheck`, `FileExistsCheck`, `GrepCheck` execution logged anywhere
- No `_run_verification` or `_run_preflight` calls
- The DSL lines in `Test Steps` (e.g. `Bash(cargo build --workspace)`,
  `Grep(crates, gyges_domain)`) are **dumped raw into the prompt as text** for
  the agent to read — they're never parsed or executed by the runner
- The runner goes straight from reading `result.json` → git commit → close
  beads, skipping step 7 entirely
- Every iteration reports `❌ failure` (from the stream exit code), yet the
  runner commits and closes the epic anyway — meaning `result.json`'s
  `outcome: "done"` is trusted without any runner-side validation

**The entire verification/retry loop is missing.** There are no retries, no
`RetryPrompt`, no `git checkout -- .` on max retries. The runner is a rubber
stamp.

---

## 2. Git — Result Files Committed and Accumulating

Result files are not cleaned up and bleed across iterations. The PRD (step 10)
says the runner should clean result files after processing. Instead:

- Iteration 25 creates `iteration-result-git-camo-mol-thlto.json` — it gets
  committed into git
- Iteration 26 commits both its own `iteration-result-git-camo-mol-pv8uw.json`
  **and** the stale `iteration-result-git-camo-mol-thlto.json` from the
  previous iteration
- Iteration 27 commits the stale `iteration-result-git-camo-mol-pv8uw.json`
  again
- This snowball continues — every commit includes the previous iteration's
  leftover result file

There's also an unexplained `iteration-result-git-camo-mol-593fu.json` from a
bead that never appeared in any iteration header in this log — it gets committed
in iteration 25 and persists. This suggests a result file from a completely
different (possibly earlier) run leaked in.

`state.md` is also committed every time — it shows up as an unreported file in
every iteration's warning. Whether this is intentional or not, it's adding
noise to commits.

---

## 3. Beads Cleanup — Only the Epic Is Closed, Child Steps Orphaned

Per the PRD (step 9): the runner should `close(each completed step)` then
`close(epic)`. The log shows only **one close per iteration** — the epic
itself:

```
DEBUG    Closed git-camo-mol-thlto
INFO     Closed epic git-camo-mol-thlto
```

There's no evidence of child step beads (`bearings-*`, `implement-*`,
`verify-*`, `commit-*`) being closed by the runner. The PRD says
`beads_client.close(each completed step)` before closing the epic.

---

## 4. Other Notable Issues

### The "commit" step still exists in the formula

The PRD explicitly says to remove `[[steps]] id = "commit"`. The prompt clearly
shows a `commit-rename-*` step with instructions to `Run git diff`, `Stage
relevant files`, and `Create commit` — exactly what the runner is supposed to
handle. This step tells the agent to run git commands (`bd close
<this-bead-id>`, use the commit skill or git directly) which contradicts the
constraint at the top of the prompt saying "Do NOT run `git add` or `git
commit`."

### Old v1 orchestrator instructions still in the prompt

The epic-level prompt still includes the full v1 `bd ready --parent`, `bd show`,
`bd close` execution loop. The PRD says these should be stripped. The agent gets
contradictory instructions — the header says "Do NOT run `bd` commands" but the
step descriptions say "Close completed steps: `bd close <step-id>`."

### No preflight health check by the runner

The PRD's step 1 is a runner-level preflight with `VerificationCheck` instances
from config + state staleness check. None of this appears in the log. Instead,
health checks are delegated to the agent via the bearings step prompt text.

### `❌ failure` on every iteration despite successful work

Every iteration logs `❌ failure` because the runner is still using
`ResultEvent.success` from the stream output (the agent's exit code) rather than
`IterationResult.outcome` from the result file. The PRD specifically calls this
out as a bug to fix: "The runner uses `IterationResult.outcome` from the result
file, not `ResultEvent.success` from the stream-json output."
