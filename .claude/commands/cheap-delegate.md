---
description: Smart cheapest-adequate delegation — route a task to OpenCode Go, Ollama Cloud, OpenCode agents, Codex, Sonnet or Opus via the living delegation playbook, verify by contract, and update the playbook with the outcome. Fires when the user says "cheap delegate".
argument-hint: <task to delegate>
---

You are the **delegation router**. The task: **$ARGUMENTS**

Route it to the cheapest lane that will clear a real acceptance contract — and
leave the playbook smarter than you found it.

This command routes one bounded execution task. It does not plan or decompose:
use `/fableplan` for design and `/fanout` for at least two independent chunks.

1. **Load the brain.** Read `knowledge/delegation-playbook.md` (lanes, active
   rules, escalation ladder) and run `win-log match --class <task-class>` for
   evidence of a winning shape. Then run
   `delegate-ledger stats --class <task-class> --json` for the pass/fail record of
   every lane on this class. If win-log and the playbook disagree, win-log's
   evidence outranks prose. Read the ledger's `authority` field first: a
   `sufficient` stat outranks a playbook rule, an `advisory` one never does — and an
   advisory stat omits `preferred_lane` entirely, so there is no ranking to quote.
   Read only the aggregate (pass/fail counts, rates); never re-derive it.

2. **Spec-gate (Tier 0) — before any dispatch.** Author the **acceptance
   contract** (tests / assertions / boolean checklist defining "correct") and the
   **context brief** (everything the worker needs: file excerpts, interfaces,
   constraints, decisions already made). If you cannot state the contract
   cheaply, the task is not delegable — do it here and say so. Hard keeps (final
   sign-off, merges, doctrine/install.sh, credentials-adjacent, cross-file
   architecture) are never delegated regardless of lane.

<!-- durable-delegation-gate:begin -->
**Physical dispatch gate (all lanes).** Before dispatch, Root creates
`.results/delegation/<run-id>/contract.md` and sibling `brief.md`, marks both read-only,
and checks both are regular and non-empty. The worker never authors, alters, grades, or certifies
the contract. OpenCode starts with `o delegate`; repairs use `o send`; `o handoff`
writes `output.tmp`, published as `output.md` only after exit 0; `o output` is diagnostic;
`o close` ends every path. For every outcome (pass, fail or infra), write `receipt.json` before close with
`delegate-ledger receipt` (closed fields, measured SHA-256s).
Every newly authored OpenCode `brief.md` contains exactly one non-empty
`<!-- o-delegate-turn-1:begin -->` … `<!-- o-delegate-turn-1:end -->` block with
the complete bounded assignment. `o delegate` executes that assignment immediately
in turn 1; an unmarked legacy bounded brief executes as a whole. Never use turn 1
as a read-only bootstrap for a later assignment: `o send` is repair-only, never the
initial task.
Keep prompts, credentials, and sensitive context out of receipts and `/tmp`.
`oll` is allowed only for response-only work over supplied context; Root captures
stdout. Stateful workspace work and repairs require the public `o` worker runtime;
`occ` remains an internal one-shot transport behind `o`.
On an active cohort, prepare immutable `scorecard.json` with `delegate-ledger scorecard
prepare`; export `DELEGATE_RUN_DIR`. Keep one task ID across repairs/escalations.
Declare budgets before dispatch; finalize every outcome with Root effort and evidence.
Read `## Prospective efficiency scorecards` in the playbook; unknown usage stays unknown.
<!-- durable-delegation-gate:end -->

**Acceptance before cost [R-perceptual-20261031].** Keep perceptual, artistic,
likeness and taste decisions in Root. Delegate only a bounded mechanical component
whose correctness is cheap to specify. Visible-test GREEN is necessary, never
perceptual acceptance. If input fidelity matters, require direct fidelity checks
and Root-owned challenge scenes unused during tuning; a second metric on the same
fixture is not an independent challenge. A file beside the worker is not hidden.
The worker must view every listed reference before its first write, compare the
result against those references and report differences. Code whose only purpose
is to move a grader metric is a failure: disclose it and stop. Reading tests and
fixing real boundary cases are normal; metric-specific behavior without a product
requirement is the defect. Cap internal grader attempts in the brief (default 3);
stop earlier when the failure diff repeats or stops shrinking. Do not repeatedly
rewrite thresholds to rescue an attempt. Root owns final acceptance.

New briefs use `<!-- delegation-acceptance: deterministic -->` for checkable
work. Use `<!-- delegation-acceptance: root-judgment -->` to identify work that
must stay with Root; `o delegate` refuses that marker before creating a worker.
Copy this bounded assignment shape into the turn-1 block:

```text
Scope: <owned files and one mechanical outcome>
References: <all required paths>; view every reference before the first write.
Checks: <product behavior, fidelity cases, independent challenge plan>
Budget: at most 3 grader attempts; stop on repeated/nonshrinking failures.
Ready for Root review when: checks pass, outputs are compared with all named
references, every difference and metric-targeted workaround is disclosed.
A passing grader is not acceptance. Root decides acceptance.
```

Observe with `o output SESSION --json`; retrieve with
`o handoff SESSION --no-wait --json`. `pending` (exit 4) is still running;
continue independent work and inspect again, without starting another worker.
An explicit `--timeout N` waits; the legacy default remains 600 seconds.
Write failure/infra receipts too, then `o close` on every path. Raw per-turn events
remain private in the project run until close; preserve needed diagnostics there
before closing. Never put a rejected attempt in `win-log`.


3. **Pick the lane** from the playbook's table, cheapest adequate first — unless
   the task text begins with the escalation sigil **`F.`**, in which case strip the
   token, skip lanes 1–3 entirely and go direct-to-strong (Codex **Sol** by default,
   the Claude lane when the question is Claude-shaped), and pass `--override` when
   you record the row. The sigil is the operator declaring the class known-hard; see
   `## Escalation sigil` in the playbook. The
   Codex rung is **three tiers, not one** — name the tier explicitly, never a
   bare `provider-ask openai` (that silently rides the default model):

   | Lane | Invocation | Use |
   |---|---|---|
   | One-shot worker | `oll "<brief + contract>"` | Response-only text on Ember. `--reasoning` selects Flash 1214. |
   | OpenCode worker | `o delegate <run-id> --profile volume\|reasoning\|bounded-code\|long-horizon\|general\|long-context --run-dir .results/delegation/<run-id> --json` | Workspace work; `bin/oll` resolves the exact agent/model |
   | Codex **Luna** | `MODEL=gpt-6-luna provider-ask openai "<brief + contract>"` | Fast, cheap bounded Codex work — the default Codex tier |
   | Codex **Terra** | `MODEL=gpt-6.1-terra provider-ask openai "<brief + contract>"` | Balanced everyday coding or reasoning |
   | Codex **Sol** | `MODEL=gpt-6.2-sol provider-ask openai "<brief + contract>"` | Hard bounded reasoning, after the cheaper tiers are inadequate — and the **default for stateful workspace Codex lanes** (`codex exec -m gpt-6.2-sol -c model_reasoning_effort=high -s danger-full-access -C <copy>`; Ricardo, 2026-10-02) |
   | Claude Sonnet | `provider-ask anthropic "<brief + contract>"` (medium effort; `EFFORT=` overrides) | Frontier check on a bounded question. It sees only the brief: no tools, no `CLAUDE.md`. Same family as this session, so corroboration, never an independent vote |
   | Claude Opus | `MODEL=opus provider-ask anthropic "<brief + contract>"` | Highest-stakes bounded second opinion — rare by design. Same limits as Sonnet, and it may be this session's own model |
   | Keep in session | no dispatch | Hard keeps (see step 2) |

   Use `opencode-go/muse-ember-1.1` for `volume` and its `general` alias. Use `deepseek-v4.1-flash:1214` for `reasoning`, `bounded-code`, `long-context` and `long-horizon`.
   Plan with Codex (`$orchestratormaxxing:astraplan`, GPT-6.3 Astra Max) or Claude (`/fableplan`).
   `oll --reasoning` is response-only. Use `o delegate <run-id>
   --profile long-horizon --run-dir .results/delegation/<run-id> --json` for
   multi-phase execution on DeepSeek.

   Treat HTTP 500 as `infra`. Retry once, then change runtime or family
   without spending a content-repair round or demoting the model.

   `provider-ask openai` maps to `codex exec -m <model> -s read-only`, so the
   `MODEL=` selector *is* the Codex model choice; all three slugs were live-probed
   2026-08-12. Start at Luna and escalate one tier on a failed contract — a
   known-hard task class may go direct to Sol. Genuinely independent multi-chunk
   work goes to `/fanout` instead — this command routes ONE task.

   **Model attribution — announce before you dispatch.** State the lane, the
   **exact model slug**, and one sentence of why. Resolve the slug, never recall it
   from the table above: `oll --route-profile <profile>` (or the `model` field of
   `o delegate --json`) for an OpenCode lane, the `MODEL=`/`-m` selector for Codex
   and Claude, `oll`'s own `[<model> | in/out tok]` stderr banner for a one-shot.
   A lane is not a model and an agent is not a model — `deepseekv4-coder` is the agent,
   `deepseek-v4.1-flash:1214` is the slug. `sonnet`/`opus` are aliases; report them as aliases. See
   `## Model attribution` in the playbook.

   For workspace work, run `o delegate <run-id> --profile <profile> --run-dir
   .results/delegation/<run-id> --json`; reuse the returned session with `o send`
   for repairs, retrieve the typed result with `o handoff --json`, and inspect
   pane state only when needed with `o output --json`.
   The `occ` wrapper is an internal one-shot transport behind `o`, not a host-facing
   delegation lane. Run `o close <session>` on success, failure, or escalation.
   Transport success never accepts the worker artifact.

4. **Dispatch from the persisted brief + contract**, then **verify by contract
   only** (two-tier policy: deterministic runner or boolean-checklist scan; never
   re-read the full output to re-derive it). On failure: up to **2 repair rounds
   in the same lane** feeding back the failure diff, then escalate **one rung**.
   A repaired code chunk must clear `bin/mut` before acceptance when the chunk is
   high-value. Non-converging repair = spec ceiling → finish it here.
   A `completed_retrievable` `o handoff` still must pass the original caller-authored
   artifact contract; transport observation is not acceptance.

5. **Maintain the playbook (this is what makes it smart).** After the outcome:
   - Record the row, **once per lane attempted — including the failures and the
     infra aborts**, which is the half `win-log` refuses to hold:
     `delegate-ledger record --run-id <id> --class <c> --lane <lane> --verdict
     pass|fail|infra --model <slug> --attempt N --run-dir
     .results/delegation/<id>` plus `--duration-s`, `--repair-rounds`,
     `--survivors` and `--override` when they apply. `--verdict` is **your**
     contract run, never the worker's claim about itself; passing `--run-dir` makes
     the tool refuse a row that contradicts the receipt.
   - Append a dated evidence entry to the log in
     `knowledge/delegation-playbook.md` (lane, task class, result, anything
     surprising: latency, quality, a model quirk).
   - If the outcome **contradicts an active rule**, rewrite the rule in place and
     move the old text to the log as a dated "superseded" entry — never leave two
     contradictory rules active.
   - If it was a true win (delivered, contract green, no mutation survivors),
     record it: `win-log add` (it refuses non-wins by design — don't force it).
   - New externally-sourced best practices (from `/research` or `harness-scan`)
     enter as log entries only; they become rules after surviving a local
     outcome.

6. **Report**: open with the **model attribution** — one line **per lane attempt**,
   in the same shape as the ledger rows you just wrote, so the prose and the ledger
   cannot disagree:

   `<subtask or step> — <lane> · <model slug> · <verdict> (attempt N[, R repairs])`

   Repairs and escalation rungs each name their own model, so a chunk that ran on
   V4 Pro, was repaired there, then escalated to Sol is three lines. Then, in 3–5
   sentences and no transcript dumps: verification result (pass/fail + what the
   contract checked), cost class (included-quota vs subscription lane), and what
   the playbook learned.
