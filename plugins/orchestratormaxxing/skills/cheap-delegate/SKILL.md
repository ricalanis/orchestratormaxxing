---
name: cheap-delegate
description: Route one bounded task to the cheapest adequate lane, verify it by a prewritten contract, and update the shared playbook. Use for “cheap delegate” or explicit cheap offloading.
---

Route one bounded execution task. Root verifies the result.

1. Read `knowledge/delegation-playbook.md` (`## Codex lanes`), then run
   `win-log match --class <c>` and `delegate-ledger stats --class <c> --json`.
   Read `authority` first: `sufficient` outranks a rule, `advisory` never does.
   Supersede a contradicted rule in place.

2. Write the contract and self-contained brief. Keep in root when correctness is
   expensive to specify. Never delegate final sign-off, merges, doctrine/`install.sh`,
   credentials, architecture, or risky edits.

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

**Acceptance before cost [R-perceptual-20261031].** Keep perceptual likeness
with Root; delegate checkable mechanical pieces. Require input fidelity,
Root-owned challenge scenes unused during tuning, and every listed reference
viewed before writing. Code whose only purpose is moving grader metrics is a
failure: disclose and stop. Cap grader attempts (default 3); stop on nonshrinking
failures. GREEN is necessary, never acceptance. Mark subjective briefs
`<!-- delegation-acceptance: root-judgment -->` for runtime refusal. The playbook
has the brief template. Retrieve with `o handoff SESSION --no-wait --json`;
write pass, fail or infra receipts before close.

3. **Model attribution:** before dispatch, announce the lane, **exact model slug**
   and why. Resolve it:
   `oll --route-profile <profile>` or `o delegate --json`'s `model` for OpenCode,
   the `-m`/`MODEL=` selector for Codex and Claude, `oll`'s stderr banner for a
   one-shot. Agents differ from models; `sonnet`/`opus` are aliases. Sigil **`F.`** — strip it, skip lanes 1–3,
   go direct-to-strong (Sol), record `--override` (`## Escalation sigil`).

   `oll` is response-only; workspace work uses `o delegate --profile <profile>`.
   Codex read-only tiers: `codex exec --ephemeral --skip-git-repo-check -s read-only
   -m gpt-6-luna` (low) → `gpt-6.1-terra` (medium) → `gpt-6.2-sol` (high).
   Workspace Codex defaults to Sol. Claude uses `provider-ask anthropic`.

   Plan in Codex (`astraplan`, Astra Max) or Claude (`/fableplan`).
   `oll`, `volume` and `general` use `opencode-go/muse-ember-1.1`.
   `oll --reasoning`, `reasoning`, `bounded-code`, `long-context` and
   `--profile long-horizon` use `deepseek-v4.1-flash:1214`.
   HTTP 500 is `infra`. Retry once, then change runtime/family without content repair.

   `o handoff <session> --no-wait --json` returns the typed result; `o output`
   is diagnostic observation only. Repair with same-session `o send`; always `o close <session>`.

4. Dispatch the brief and contract; verify pass/fail plus failure diffs. Run
   the caller-authored contract only after `o handoff` returns
   `completed_retrievable` — transport is not acceptance.

5. Two same-lane repairs max, carrying only `check_id`, `expected`, `observed`
   and a bounded excerpt; stop when the diff stops shrinking, then escalate or
   root. A repaired high-value code chunk clears `bin/mut --src <file> --test
   "<contract runner>" --scope changed` first.

6. `delegate-ledger record --run-id <id> --class <c> --lane <lane> --verdict
   pass|fail|infra --model <slug> --attempt N --run-dir .results/delegation/<id>`
   — once per lane attempted, failures and infra included. `--verdict` is root's
   contract run, never the worker's self-report.

7. Maintain `knowledge/delegation-playbook.md`; never fork it. Add the dated lane,
   class, outcome, contract, cost and quirks under `## Codex lanes`; rewrite
   contradicted rules, marking old claims `superseded`. `win-log add` only for a
   green delivered win with no mutation survivors.

8. Open the report with one attribution line **per lane attempt** — `<subtask> —
   <lane> · <model slug> · <verdict> (attempt N)`, repairs and escalation rungs
   each naming their own model — then contract result, cost class, escalation, and
   the playbook change in 3–5 sentences. Root Codex signs off.
