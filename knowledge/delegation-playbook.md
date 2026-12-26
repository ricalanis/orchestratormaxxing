# Delegation playbook — the living best-practices doc behind `/cheap-delegate`

**What this is.** The routing brain for smart delegation: which lane runs a task
class at the lowest cost that still clears the acceptance contract. `/cheap-delegate`
reads it before every dispatch and **maintains it after every outcome** — this file
is state, not documentation.

**Maintenance protocol (the skill enforces this):**
1. **Evidence-first.** A routing rule changes only on an observed outcome (a run in
   this harness) or a verified external source — never on vibes. Every rule cites
   its evidence line in the log below.
2. **Supersede, don't append.** A contradicted rule is rewritten in place and the
   old rule moves to the evidence log as a dated "superseded" entry (same doctrine
   as memory governance). No two contradictory active rules.
3. **Date-stamp.** Every evidence entry carries a date; rules older than ~90 days
   without re-confirmation are suspect — re-verify before trusting a stale rule.
4. **Deterministic corpus stays in `win-log`.** `bin/win-log match --class <c>` is
   the KPI-gated record of *winning shapes*; this file holds the prose heuristics.
   When both speak, win-log evidence outranks a playbook rule.
5. **External refresh is gated.** Periodic best-practices intake may come from
   `/research` (OpenCode deep-researcher) or `bin/harness-scan`, but a fetched
   claim becomes a rule only after it survives a local outcome or a deterministic
   check (fetch is mechanical; judging applicability stays gated).

## Canonical routing matrix

Choose the topology before the model; model strength never changes the shape:

| Need | Route | Boundary |
|---|---|---|
| Design one nontrivial task | Claude `/fableplan` or Codex `$orchestratormaxxing:astraplan` (GPT-6.3 Astra Max) | Root reviews the read-only plan before execution |
| Execute one bounded task | `/cheap-delegate` · `$orchestratormaxxing:cheap-delegate` | One bounded execution task, never planning or decomposition |
| Execute independent chunks | `/fanout` · `$orchestratormaxxing:fanout` | Only after planning (or when design is clearly unnecessary) and with at least two disjoint chunks |
| Divide a broad multi-deliverable goal | `/gauntlet` · `$orchestratormaxxing:gauntlet` | Divides WHAT before each increment enters its host-native planner |

`bin/oll` resolves execution profiles for `o` and `o-ubuntu`. Use `opencode-go/muse-ember-1.1` for `volume` and its `general` alias. Use `deepseek-v4.1-flash:1214` for `reasoning`, `bounded-code`, `long-context` and `long-horizon`.
`ember-coder` uses the OpenCode Go login. `deepseekv4-coder` uses Ollama Cloud.
Receipts retain the requested profile. A custom `--agent` is a caller override.

Treat HTTP 500 as `infra`. Retry the same lane once, then change runtime
or family without a content repair or a capability demotion.

## The lanes (cheapest adequate first)

| # | Lane | Invocation | Cost profile | Best for |
|---|---|---|---|---|
| 1 | Response-only worker | `oll "<task>"` / `cat f \| oll ...` | OpenCode Go for volume | Response-only summarize/classify/draft/review over supplied context; `--reasoning` selects Flash 1214 on Ollama Cloud |
| 2 | OpenCode worker session | `o delegate <run-id> --profile <profile> --run-dir .results/delegation/<run-id> --json` · continue with `o send` · observe with `o output` · terminate with `o close` | Included quota; stateful and human-attachable | Workspace work; profile resolves the exact agent/model before launch |
| 3 | OpenCode specialist | `o delegate` with explicit `--agent deep-researcher` | Included quota | Cited research digests |
| 4 | Codex **Luna** | `MODEL=gpt-6-luna provider-ask openai "<q>"` (Codex-native: `codex exec -m gpt-6-luna -c model_reasoning_effort=low`) | ChatGPT Plus sub, fastest/cheapest tier | The default Codex rung: bounded cross-family second opinion, review, or code on a stated contract |
| 5 | Codex **Terra** | `MODEL=gpt-6.1-terra provider-ask openai "<q>"` (Codex-native: `-m gpt-6.1-terra -c model_reasoning_effort=medium`) | ChatGPT Plus sub, balanced | Balanced everyday coding or reasoning when Luna's answer is thin |
| 6 | Codex **Sol** | `MODEL=gpt-6.2-sol provider-ask openai "<q>"` (Codex-native: `-m gpt-6.2-sol -c model_reasoning_effort=high`) | ChatGPT Plus sub, slowest/most expensive tier | Hard bounded reasoning after the cheaper Codex tiers are inadequate |
| 7 | Claude Sonnet | `provider-ask anthropic "<q>"` (sees only the brief: no tools, no `CLAUDE.md`; medium effort, `EFFORT=` overrides) | Claude sub (cheap frontier) | Frontier judgment on a bounded question when Ollama output needs a stronger check |
| 8 | Claude Opus | `MODEL=opus provider-ask anthropic "<q>"` | Claude sub (expensive) | Highest-stakes bounded second opinion — rare by design |
| — | **Keep in session** | (no delegation) | Orchestrator tokens | Cross-file architecture, risky edits, final sign-off/merge, anything needing full repo context |

**Codex default for stateful workspace work (updated 2026-12-13):** Codex worker lanes — builds, repairs and fixes run with `codex exec -s danger-full-access -C <isolated copy>` — default to **`gpt-6.2-sol`** (`-c model_reasoning_effort=high`). The December catalog lists `gpt-6.2-sol` as the newest Sol version. Luna/Terra stay as cheap read-only rungs for response-only questions. Live probe 2026-10-02: `codex exec -m gpt-6.1-sol` → OK. Evidence: the Atlas r12 run had 3 gpt-6-luna fails out of 6 on frontend-js-feature (minifying to meet the budget, moving the toolbar outside the lane's scope) and gpt-6-sol failed frontend-perf; Ricardo asked for 6.1 Sol in round r13.

**Worker access.** Bare `oll` sends only the supplied context to Ember with tools
disabled. [OpenCode Go retains Ember prompts and completions for 30 days](https://opencode.ai/docs/console/go/#privacy).
`oll --reasoning` uses DeepSeek for a response-only task. Use
`o delegate <run-id> --profile long-horizon --run-dir .results/delegation/<run-id> --json`
for multi-phase work with workspace tools on DeepSeek.

**Escalation ladder.** Start at the cheapest lane whose failure is cheap to detect
(iron rule: the contract, not re-reading, is the check). On contract failure: up to
**2 bounded repair rounds in the same lane**, feeding back a **structured failure
diff** (location + observed + admissible alternatives — arXiv:2607.14167, +44pp),
then escalate — normally one rung, but a **known-hard task class may go
direct-to-strong** (fixed one-rung chains are provably suboptimal there,
arXiv:2605.06350). The escalated lane receives **only the contract + failure
diff, never the cheap lane's attempt** (anchoring costs up to −18pp,
arXiv:2602.19509). A non-converging repair = spec-ceiling signal → keep it in
session; and remember the repair cap is a cost control, not a correctness
control, unless the contract is mutation-tight (arXiv:2608.05917 — `bin/mut`
gates high-value repaired chunks). Science trail:
`knowledge/delegation-science-2026-08-12.md`.

**The Codex rung is three tiers, never one.** Lanes 4–6 are the same backend
(`provider-ask openai` maps to `codex exec -m <model> -s read-only`), so the
`MODEL=` selector *is* the model choice; a bare `provider-ask openai` silently
rides the provider default instead of a chosen tier, which is why the tiers are
named rungs here and on both host surfaces. All three slugs — `gpt-5.6-luna`,
`gpt-5.6-terra`, `gpt-5.6-sol` — returned `ok` with exit `0` through both
`codex exec` and `provider-ask openai` on 2026-08-12; measurements and the
catalog's effort sets are in `knowledge/codex-model-levels-2026-08-12.md`.
On 2026-10-31 the Luna and Terra rungs moved to `gpt-6-luna` and `gpt-6.1-terra` (both listed in
Codex's model cache; both answered `ok`, exit `0` via `codex exec`); `gpt-5.6-*` remain listed but are
superseded. Delegate-ledger rows recorded as `gpt-5.6-luna` stay valid history; the new slug starts at
zero decided attempts, so `authority` is `advisory` until it accrues evidence.
Price/latency *ratios* between the tiers are `[unverified]`, so route on the
qualitative order (Luna cheapest → Sol strongest), not on a claimed multiplier.

**Hard keeps (never delegated regardless of lane):** final sign-off, merges,
doctrine/`install.sh` changes, anything whose acceptance contract can't be stated
cheaply (Tier-0 spec gate), credentials-adjacent work.

## Escalation sigil — `F.`

A leading `F.` token (followed by whitespace) in the task text means **the operator
declares this class known-hard**: strip the token, **skip lanes 1–3 entirely** (every
included-quota lane) and dispatch direct-to-strong — Codex **Sol** by default, or the
Claude lane when the question is Claude-shaped per the rule above. Pass `--override` to
`delegate-ledger record` so the ledger never reads a sigil-forced run as "the cheap lane
failed".

This is not new policy: the escalation ladder already allows a known-hard class to go
direct-to-strong (arXiv:2605.06350 — fixed one-rung chains are provably suboptimal
there). The sigil is how the human says "known-hard" inline, instead of the router
guessing it. Borrowed from a friend's harness (his `M.` forces the heavy local model):
when the operator *already knows* the task is hard, a one-token override beats a
classifier. `!`-prefixed alternatives were rejected — `!` collides with Claude Code's
bash-mode affordance and with shell history expansion in pasted commands.

Surfaces: the Claude command and the Codex skill mirror this one line each. **OpenCode
gets no sigil** — it has no cheap-delegate surface at all; there, the agents *are* the
lanes, chosen with Tab.

## Delegation ledger — routing from evidence instead of prose

`bin/delegate-ledger` (`knowledge/delegation-ledger.jsonl`) records **one row per lane
attempt**, pass *and* fail *and* infra — the half `win-log` refuses to hold, because
`win-log` is a corpus of wins by design. Read it with
`delegate-ledger stats --class <c> --json` before dispatch, and write to it with
`delegate-ledger record` at receipt time, once per lane attempted.
The run-dir receipt itself is written by `delegate-ledger receipt --run-dir <dir>
--run-id <id> --class <task-class> --lane <lane> --verdict <pass|fail|infra>` — same
tool, closed field set, `task_class` required, and the SHA-256s measured from the run
dir rather than declared, so a hand-authored receipt is never correct. `record --run-dir` then cross-checks its verdict against that receipt, which
is why the two are separate calls: one call writing both would compare a value to itself.

**Authority order.** Deterministic evidence outranks prose: `win-log` and a
`delegate-ledger stats` result whose `authority` is `sufficient` both beat a rule
written here. A stat whose `authority` is `advisory` **never** overrides a rule — and
it structurally cannot be quoted as a ranking, because an advisory stat omits the
`preferred_lane` key entirely rather than caveating it. When `win-log` and the ledger
disagree, the most recent evidence governs and Root re-verifies before trusting either.

**Why the ledger is not derived from receipts.** `.results/` is gitignored (0 tracked
files), so receipts are machine-local and ephemeral, while a routing table needs
cross-machine, long-horizon evidence. And the receipts drifted: measured 2026-08-17,
41 distinct keys across 10 files, 8 spellings for 4 lanes, and `task_class` present in
1 of 10. So the ledger is a primary write with a closed field set, cross-checked
against the receipt when `--run-dir` is passed; `delegate-ledger import` backfills the
old receipts best-effort and **skips loudly** rather than guessing a class.

## Prospective efficiency scorecards

On a host with an active cohort, managed `oll`, `oll-council`, `provider-ask`,
`o delegate/send`, internal `occ` and `opencode-compat run` require a frozen
Root-authored scorecard **before execution**. The harness-child marker does not
exempt real work. Unconfigured installations remain compatible. Native raw
CLIs/HTTP and other hosts are outside this enforcement; it is an accident barrier,
not a sandbox against a process running as the same user.

Root prepares the existing immutable contract and brief, then preregisters the
whole deliverable's identity and budgets. Use the **same task ID and contract**
across repairs, lanes and escalation run directories; each new brief is hashed.
Do not split one deliverable into fresh IDs to evade costs. Standalone smoke, health and planning-only requests use `--kind internal`;
classification is Root's responsibility, never the worker's. Planning that serves
a production deliverable shares that production task's ID, contract and costs;
it is not an internal exclusion. Councils predeclare their member count with
`--planned-attempts N`; retries are additional attempts beyond that first pass.

```sh
delegate-ledger scorecard prepare --run-dir "$run" --task-id project:task-id \
  --class bounded-code --kind production --max-wall-s 600 --max-root-s 120 \
  --max-tokens 100000 --max-attempts 3 --planned-attempts 1
export DELEGATE_RUN_DIR="$run"
# Dispatch with the existing managed tool; Root runs its acceptance contract.
delegate-ledger scorecard finalize --run-dir "$run" --outcome accepted \
  --root-supervision-s 45 --root-rewrite-s 0 \
  --evidence "$run/gate.txt" --artifact "$run/output.md"
delegate-ledger scorecard report
```

These numbers are examples, not evidence-based defaults. Choose budgets before
dispatch. `finalize` supports accepted/rejected/infra/abandoned; record every
outcome, then close workers. Both Root effort fields are mandatory declarations
(seconds or explicit `unknown`); they are not an attention sensor. Root effort
includes contract preparation, supervision, verification and rescue/rewrite.
Artifact acceptance and efficiency are separate results. Existing schema-1
receipts and routing-ledger writes remain required and compatible; the separate
`scorecard-result.json` binds outcome, artifact and gate evidence hashes.

Attempt count, selected model, worker duration, wall time and available provider
usage are automatic. Ollama HTTP, OpenCode export-proven per-turn messages,
Codex JSON events and Claude JSON results supply usage; an unavailable field is
**unknown, never zero**. Provider tokens are a **quota proxy**, not actual billed
credits, remaining subscription quota or comparable model costs. Missing usage
blocks further retries after the planned first pass. Attempt/wall limits stop
new launches and bound running subprocesses; token limits stop subsequent
launches, but an in-flight provider call can overshoot. Root effort is assessed
at finalization, not enforced by a live sensor. Cleanup remains available when
cards are damaged or measurements incomplete.

`delegate-ledger scorecard init --id <id> --registry <private-path>` activates
one local user/host cohort across projects. Its manifest is hashed and frozen;
the next **20 distinct admitted production tasks** enter automatically, with no
replacement/reset command. Repairs and escalations count once as a task, with
all attempts retained. Failed, abandoned and pending tasks remain in the report;
**all enrolled expenditure / accepted deliverables** is the cost measure.
No accepted deliveries means an undefined ratio. Missing measurements prevent
a complete assessment; they never make the sample green. `sample_ready_for_review`
requires all 20 outcomes and measurements. Budget success requires all observed
tasks accepted within their preregistered budgets. This observational sample
cannot prove future nonrecurrence, causality, savings versus Root alone or model
superiority. Live production work supplies the sample; fixtures and smokes do not.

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


An unclosed OpenCode worker is a leak, not a pause: its tmux session holds a live
OpenCode process plus the MCP servers it spawned, and nothing else reclaims them.
Root closes the session as part of writing the receipt; `o delegate` sweeps first,
so a forgotten close costs one idle worker rather than an unbounded pile of them
(`o reap [--idle-minutes N]`, tag-scoped to delegation-born sessions only).

## Model attribution — name the model, measured not recalled

Every dispatch announces, and every report attributes, **which model ran which
task**. A lane is not a model: `o delegate --profile reasoning` is a lane,
`deepseekv4-coder` is an agent, and `deepseek-v4.1-flash:1214` is the model. Without the slug a run is
unreadable after the fact — measured 2026-08-30, 4 of 31 ledger rows carried no
`model` at all and 3 more recorded the *agent* `kimi-coder` in that field, so the
ledger could not answer "what actually ran" for a fifth of its own corpus.

**Resolve the slug; never recall it from a table.** Every lane already emits its
own model, so the announced and reported slug is read from the run — prose drifts,
the tool does not (same rule that keeps `bin/oll` the route authority above):

| Lane | Where the slug is measured |
|---|---|
| `oll` one-shot | the stderr banner `[<model> \| in N / out N tok]` printed on every call |
| `o delegate` | the `model` field of its `--json` result (beside `agent`, `profile`, `selection_source`); resolvable **before** dispatch with `oll --route-profile <profile>` |
| Codex Luna/Terra/Sol | the `MODEL=`/`-m` slug you passed — a bare `provider-ask openai` rides the provider default (`gpt-5.5`), which is no tier at all |
| Claude Sonnet/Opus | the `MODEL=` selector; `sonnet`/`opus` are **aliases**, so report them as aliases rather than inventing a version slug |

**Report shape.** The closing report opens with one line **per lane attempt** —
the same rows `delegate-ledger record` writes, so the prose and the ledger cannot
disagree:

`<subtask or step> — <lane> · <model slug> · <verdict> (attempt N[, R repairs])`

Repairs and escalation rungs each name their own model: a chunk that ran V4 Pro,
was repaired on V4 Pro, then escalated to Sol is three attributed lines, not one.
A single-lane single-attempt run is one line — the shape does not scale down to
zero. Surfaces: the Claude command and the Codex skill each mirror this rule at
dispatch and at report; `tests/cheap-delegate/run.sh` V15 enforces it.

## Provider availability

Use `oll --route-profile volume --json` to inspect a route offline. Before
dispatch, `oll --check-available-model MODEL --json` checks OpenCode Go against
the native OpenCode model list and Ollama Cloud against the cached live IDs
from `model-catalog refresh`. A missing model or unreadable catalog stops
the worker before it claims a run. Never switch providers on failure.

## Codex lanes

- **2026-09-06 · Warp parity local measurements · in-session Codex root (GPT-6 family; exact runtime slug unavailable) · INFRA, partial.** A/B retained in root for local environment/desktop observations; C reserved `o / kimi-k2.7-code` but not dispatched because the real quit/relaunch gate was unavailable. Both harness probes returned403 `valid workload token required`; rules CLI returned out-of-credits; desktop unmeasured; AppleScript quit returned user-canceled(-128). Config values on preparation descendants do not prove a running harness session; a blocked generation is not a negative rules/hook tracer. No lane demotion or win. Included/subscription cost unmeasured. Evidence: `.results/delegation/warp-parity-exec-20260906/`.

- **2026-09-06 · config-review · oll / deepseek-v4-flash:0731 · PASS.** One response-only four-item checklist; Root checked JSON/word limits and fresh duplicate discovery, installer fixture, DNS attribution and concurrency-safe rollback requirements. Included quota; dollar cost unmeasured. No lane ranking from one observation. Receipt: `.results/delegation/skills-mcp-cheap-20260906/`.

- **2026-09-06 · warp-guard-parser · o / kimi-k2.7-code · INFRA.** 600-second worker limit; dead pane and two non-returning event-bound handoff calls, both canceled after `o close`. Partial parser changes did not implement deduplication. Root took over with isolated TOML-fragment decoding and governed deduplication/policy; this is not a worker win or evidence to demote its content quality. Receipt: `.results/delegation/warp-parser-20260906/`.

- **2026-09-06 · Astra runner implementation · native Codex / gpt-5.6-sol high · PASS.** Root verified 25 offline lifecycle/subprocess tests including real model argv, read-only isolation and Astra demotion refusal; Sol reused the existing runner. No live model call in tests, dollar cost unmeasured. Receipt: `.results/delegation/astraplan-runner-20260906/`. Independent skill forward review through `oll / glm-5.3` chose correct lanes in four scenarios but FAILED JSON/length contract; retained only as advisory, no Tier-2 repair. Receipt: `.results/delegation/astraplan-forward-20260906/`.

- **2026-09-06 · wide public toolkit · native o / deepseek-v4-flash:0731 + kimi-k2.7-code · mixed, root completion.** Skills and benchmark first attempts failed before provider session binding (infra); retried natively. Skills produced useful drafts but checkpoint semantics required root completion after repair. Examples needed two same-session repairs and root cleanup/interpreter corrections; do not treat asserted cleanup as evidence. Benchmark repair hit its600s runtime deadline without changed files; root implemented nonblocking I/O, group cleanup and telemetry validation. Final root sample18/20 mutation kills; two equivalent/formatting survivors adjudicated, no unresolved behavioral survivors. Final delivered win awaits publication reviews. Gates/receipts: `.results/delegation/weekly-*-20260906*` in isolated public worktrees; private run `.results/weekly-public-contribution/runs/20260906-wide`. Installed older `o handoff` returned typed text but did not persist output.md; root captured exact returned text and recorded the limitation, without changing public o/occ. Included-provider routing; monetary cost unmeasured. No model ranking or win-log entry follows from these attempts.

- **2026-09-05 · Firecrawl WAL acceptance review · oll / glm-5.3 · FAIL (13.65 s, one response).** Conflated separate worker-count and broker experiments and exceeded650word cap. Root retained the valid warning against post-hoc gate replacement, rejected the false adverse corroboration, and kept WAL512 with an inconclusive throughput result. Response-only included-quota review; no repair or new experiment. Receipt: `.results/delegation/firecrawl-wal-gate-review-20260905/receipt.json`.

- **2026-09-05 · Firecrawl stall diagnosis refutation · oll / glm-5.3 · PASS (one bounded response).** Correctly separated Bull worker RAM admission logs from the independent NuQ batch/crawlFinish loops. Root confirmed completed PostgreSQL job rows and a fresh successful batch; earlier no-output inference was a measurement artifact. Added runner progress; restarted baseline. This is diagnosis evidence, not candidate acceptance. Receipt: `.results/delegation/firecrawl-backend-diagnosis-review-20260905/receipt.json`.

- **2026-09-05 · Firecrawl runtime adversarial review · oll / glm-5.3 · format FAIL (13 s, one attempt).** Returned fenced JSON despite a strict JSON-only contract. Root used the bounded findings as advisory evidence: fixed stale version docs and unusable invalid-install remediation; rejected a speculative stderr-consumer regression with no identified consumer. Symlink containment was added and independently tested. Receipt: `.results/delegation/firecrawl-runtime-review-20260905/receipt.json`; no lane ranking follows from this attempt.

This section is the active Codex-host routing overlay. It supersedes the generic
“Codex / GPT” row above for self-delegation from Codex; the shared lanes and
maintenance protocol remain authoritative, and `win-log` evidence still
outranks this prose.

| Order | Lane | Invocation | Route when |
|---|---|---|---|
| 1 | One-shot worker | `oll "<brief + contract>"` | Included-quota response-only text, transforms, triage, or review over supplied context (provider-default effort until measured) |
| 2 | OpenCode worker | `o delegate <run-id> --profile volume\|reasoning\|bounded-code\|long-horizon\|general\|long-context --run-dir .results/delegation/<run-id> --json` | Workspace work; repair via `o send`, retrieve the typed turn with `o handoff`, then `o close`; `o output` is diagnostics |
| 3 | Codex Luna | `codex exec --ephemeral --skip-git-repo-check -s read-only -m gpt-6-luna -c model_reasoning_effort=low '<brief + contract>'` | Fastest/cheapest bounded Codex task (live-probed 2026-08-12 from the orchestrator shell) |
| 4 | Codex Terra | `codex exec --ephemeral --skip-git-repo-check -s read-only -m gpt-6.1-terra -c model_reasoning_effort=medium '<brief + contract>'` | Balanced everyday code or reasoning (live-probed 2026-08-12 from the orchestrator shell) |
| 5 | Codex Sol | `codex exec --ephemeral --skip-git-repo-check -s read-only -m gpt-6.2-sol -c model_reasoning_effort=high '<brief + contract>'` | Hard bounded reasoning after cheaper lanes are inadequate (live-probed 2026-08-12 from the orchestrator shell) |
| 6 | Claude | `provider-ask anthropic "<brief + contract>"` | Cross-family opinion or refutation |
| — | Keep in root | no dispatch | Final sign-off, merges, doctrine/`install.sh`, credentials, cross-file architecture, or an acceptance contract that is not cheap to state |

Codex routing keeps the shared Tier-0 gate and escalation rule: author the
contract plus self-contained context first, verify only by that contract, allow
at most two same-lane repairs with a structured failure diff, then move one rung.
Use `provider-ask openai --model <id>` or `MODEL=<id> provider-ask openai` —
both work as of 2026-08-12 (the env path was silently clobbered by a bare
`MODEL=""` init until the Codex cross-review caught it; superseded note in the
evidence log).

### Codex lane evidence (newest first)

- **2026-09-05 — service-memory-planning:** response-only `oll`, exact model `deepseek-v4-flash:0731`, one 12.5-second attempt, included subscription (dollar cost not measured). Root prewrote C1-C7; JSON/checklist coverage passed. Critic usefully requested client matrix, drain/restore and CI specificity, but incorrectly claimed several explicit draft requirements were missing; root adjudicated those instead of adopting every finding. Plan-only output; no benchmark/service acceptance. Evidence: `.results/delegation/firecrawl-memory-critic-20260905/`; receipt+ledger bound to output hashes. One advisory observation, not a lane ranking.

- **[C14] 2026-08-19** — Cross-host `kimi-coder` transport smoke: immutable
  contracts on Ubuntu and Mac required the exact 15-byte final text. Both real
  OpenCode sessions returned `completed_retrievable` with turn 1 plus durable
  session/message IDs, and both worker trees were closed after Root's byte check.
  The Mac run also reproduced a 1.18.5 startup composer with no `Ask anything`;
  startup now accepts the rendered version footer, while `pending=1` prevents
  that persistent footer from making a busy turn look ready. Cost class:
  included subscription; receipts: `dl-0f3b0c97`, `dl-13202a98`.

- **[C13] 2026-08-19** — Cheap-delegate, task class
  `delegation-runtime-reliability`: OpenCode `kimi-coder` produced the requested
  five-case audit file in 2m20s, but 8 source citations violated Root's exact
  one-line literal gate. The output contract **FAILED**; the same-session repair
  was refused as `not_ready` even though the pane showed the worker idle, directly
  reproducing the transport defect under investigation. Root accepted no worker
  verdict, recorded the failed lane, and implemented the coupled runtime/plugin/
  doctrine change directly. Cost class: included subscription; playbook change:
  durable results now use event-bound `o handoff`, while `o output` is diagnostic.

- **[C12] 2026-08-20** — OpenCode `glm-coder`, task class
  `bounded-planner-leaf`: implemented only `opencode/{agents,commands}/kimiplan.md`
  plus the `bin/task-plan` mapping under immutable Root-authored contract files.
  Root's checks passed first round: 7 pytest cases, the real tmux/cwd/task-link
  boundary, and `bin/mut` 4/4 killed with zero survivors. Cost class: included
  Ollama Max capacity; 0 repairs; worker session closed through `o close`.
  Quirk: GLM was the bootstrap writer because installed `kimi-coder` still
  pointed at K2.7 until this deployment.

- **[C11] 2026-08-16** — Cheap-delegate, task class `code-review` for the
  Cogload binary and Hermes Orchestrator surfaces on Ubuntu/macOS: OpenCode
  `glm-coder` ran the bounded repo contracts and surfaced source-grounded leads,
  but its final assistant response was prose plus `{}` instead of the required
  raw JSON artifact. The output contract **FAILED**; one same-session repair was
  refused as `not_ready`, so Root accepted no worker verdict and completed the
  live causal diagnosis directly. Cost class: included subscription; measured
  worker time 298 seconds. Quirk: a worker-authored JSON file outside the frozen
  run directory does not rescue a malformed assistant handoff.

- **[C10] 2026-08-16** — OpenCode `glm-coder`, task class
  `code-surface-inventory` for the Ubuntu 26.04 post-upgrade audit: Root froze a
  30-row JSONL contract before dispatch, and the worker grounded every relied-on
  runtime surface to a repo-relative file plus a byte-for-byte literal. Root's
  deterministic validator passed 30/30 rows, all nine required categories,
  read-only commands, unique names, and zero missing source literals; the shared
  tracked diff/status hashes stayed byte-identical. No repair or escalation was
  needed. Cost class: included subscription; measured worker time 66 seconds.





- **[C5] 2026-08-14** — OpenCode `glm-coder`, task class `structured-analysis`
  transport repair: local OpenCode 1.17.9 proved that default formatted output
  mixes progress/tool presentation with assistant content, while official
  `--pure --format json` exposes typed events. `occ --final-output` now emits
  exactly one terminal assistant text and rejects schema drift with exit 65;
  the caller contract still rejects malformed assistant JSONL unchanged.
  Black-box contract 6/6 and a live `LIVE_FINAL_OUTPUT` probe passed. Cost class:
  included subscription; no `win-log` record because this repaired routing
  infrastructure rather than delivering a delegated task artifact.

- **[C4] 2026-08-14** — Cheap-delegate, task class `analysis` / bounded
  article-to-repo gap matrix: Ollama `glm-5.2` exhausted 6,000 output tokens
  without a response, then a source-sliced 10,000-token repair returned `0/0`
  usage and empty output. Escalation to OpenCode `glm-coder` first misresolved
  relative skill paths outside the repo; an absolute-path repair read all six
  sources and produced the eight requested rows, but added prose and a trailing
  `{}`, so the strict JSONL contract **FAILED**. Root accepted no worker verdict,
  recorded no `win-log` win, and kept synthesis/sign-off in-session. Cost class:
  included subscriptions; quirk: useful content does not rescue a failed output
  contract, and repeated empty output triggers the no-progress brake rather than
  more same-lane retries.

- **[C3] 2026-08-14** — Ollama `glm-5.2`, task class
  `document-synthesis` / functional-vs-non-functional classification: a
  source-sliced one-shot returned exactly 49 JSONL objects (`R-01…R-24`,
  `C-01…C-25`), excluded `R-25/R-26`, preserved `C-23/C-25`, and marked
  `R-21` as received. Root's deterministic ledger gate confirmed 31 F / 18 NF,
  one occurrence per ID and no invented actors/timestamps. No repair or
  escalation was needed; final wording and cross-artifact sign-off stayed in
  root. Cost class: included subscription.


- **[C1] 2026-08-12** — `codex-cli 0.147.0` and its refreshed local model
  catalog list `gpt-5.6-luna`, `gpt-5.6-terra`, and `gpt-5.6-sol`; live
  orchestrator-shell probes returned `ok` with exit `0` for Luna/low,
  Terra/medium, and Sol/high. The same three tiers also returned `ok` through
  `MODEL=<id> provider-ask openai`; the earlier env clobber was fixed by
  preserving inherited `MODEL`. An initial read-only-state failure was a
  sandbox artifact, not model rejection. `codex exec` rejected top-level `-a`,
  so active invocations omit it. Full probe record:
  `knowledge/codex-model-levels-2026-08-12.md`.

## Interactive surfaces (not lanes)

Zed (editor agent, `bin/zed-setup`) and Warp (terminal agent, `bin/warp-ollama`)
are first-class **human surfaces** on Ollama Cloud. No `/cheap-delegate`
route may target them. Verified interactive-only 2026-08-24 [E21]: Zed ships no
public headless agent CLI (its `crates/eval_cli` is eval-harness-scoped and
feature request #59146 remains open), and Warp's only scriptable surface (Oz
cloud agents) is non-BYOK, Warp-credit-billed, and incompatible with the
custom-endpoint config. When Ricardo is *sitting at* Zed or Warp, their agents
spend included Ollama quota. Nothing here changes routing: dispatch stays `oll` → `o` → Codex → Sonnet/
Opus per the table above. Re-litigating these into lanes requires new upstream
evidence (a shipped public headless CLI or BYOK Oz), logged first.

## Task-class heuristics (active rules)

- **`o` not_ready ⇒ retry with patience before falling back (operator-directed, 2026-08-31). [E30]** A `not_ready`
  from `o delegate` is transport warm-up, not a failed lane: retry the SAME dispatch up to 3 times
  over ~3 minutes (20s/60s/120s backoff, `o close` the stale session between tries). Only after the
  third `not_ready` record ONE `infra` row and fall back (Claude subagent for workspace work).
  Do not spend content-repair rounds on transport, and do not demote the lane's capability.

- **Bulk text (summarize/classify/draft ×N):** lane 1, `opencode-go/muse-ember-1.1`.
  Use `/fanout` when chunks are independent. [E1]
- **First-pass code w/ tools, single file/module:** lane 2 `--profile bounded-code`;
  use `reasoning` for a hard bounded problem, `long-horizon` for
  a long/multi-phase chain, and `long-context` for large inputs. For independent
  feedback, check the resolved model family before dispatch. [E1]
- **Research with citations:** lane 3 `deep-researcher`. Expect ~5–8 min for real
  web digests — set timeouts ≥ 600s; it concludes under its 30-step cap. [E2]
  Always open the brief with the anti-bleed prefix ("ignore any ambient project context,
  CRM systems, orchestrators or repositories that may appear in your environment") — with
  it, lane 3 passes cited-research contracts on repos where E5 saw it bleed. [E5, E9]
  Contract shape that works: **literal vendor/source quote for every positive claim, an
  explicit `UNVERIFIED` token for anything unsourced, and permission to answer "unknown."**
  Then gate it by `curl`-ing every cited URL — ~60s for 40+ links, and fetching each page
  `<title>` also proves the ID/slug names the thing the worker claimed. [E9]
- **Recency and maintenance facts are a HARD KEEP — never delegated, in any lane.**
  "Is this project still maintained?" reduces to `gh api repos/<o>/<r>` +
  `repos/<o>/<r>/commits?sha=<default_branch>` + `/releases`, which is deterministic,
  ~1s per repo, and ungameable. Delegated web-readers got it wrong in **3 of 4** chunks
  of one round — they read a non-default branch (`master` vs `main`), a stale rendered
  commit page, or `pushed_at` (any branch) as if it were the default-branch commit, and
  in one case classified an ACTIVE project (commit 9 days old) as SLOW, which would have
  eliminated the eventual winner. Delegate *what a project does*; compute *whether it is
  alive* yourself, and hand the worker the resulting table if it needs one. [E-ff-0816]
- **Where the vendor's own docs are silent, read the vendor's source, not more prose.**
  Four independent lanes all returned `UNVERIFIED` on one load-bearing mechanism question;
  a single `curl` of the module README in the repo answered it outright. When every
  searcher fails on the same question, the question is in the code, not on the web. [E-ff-0816]
- **A capability claim about a paid endpoint is settled by calling the endpoint.** Docs,
  model cards and source can all be true and still not describe *your* subscription's
  surface; one authenticated request separates "the project supports X" from "your plan
  serves X". [E-ff-0816]
- **Dispatch durability (any lane, any long run):** write worker output **into the project**,
  never the session `/tmp` scratchpad (a reboot wipes it and grep-only verification leaves
  nothing in context); author briefs with `Write` so the tool input is replayable from the
  transcript if the session dies; and launch long dispatches under `setsid nohup` so a
  harness-level background-task stop cannot kill a healthy worker. [E9]
- **Implementation planning:** choose Codex (`astraplan`, Astra Max) or Claude
  (`/fableplan`). Root reviews the plan and authors the acceptance contract
  before an OpenCode execution worker starts. [E3]
- **Second opinion on a design/diagnosis:** lane 4 (Codex Luna) — cross-family
  beats within-family; agreement is corroboration, never proof. Use lane 7/8
  (Claude Sonnet/Opus) when the question is Claude-shaped (long nuanced context,
  writing quality). Always name the lane's model, not only its number: the
  2026-08-12 Codex-tier split ([C1]) renumbered Sonnet 5→7 and Opus 6→8, and two
  rules here kept pointing at the old slots — which by then held Codex Terra/Sol,
  silently routing Claude-shaped questions cross-family. [E1]
- **Cheap frontier check of a worker's output:** lane 7 (Claude Sonnet) on the
  *contract checklist*, not the raw output (Tier-2 boolean scan). [E1]
- **Visual / craft output (design, rendering, layout, art direction):** **direction
  accept/reject** stays in-session because it requires Root judgment. Some current
  models support image input; that is separate from acceptance authority. Delegate
  the literature sweep (lane 3
  `deep-researcher`), code variants (lane 2), and — this is the [E8] refinement — the
  **source-level design audit** (lane 1): cheap lanes read CSS/HTML tells reliably when the
  contract forces literal citations that you then verify with `grep -F -e`. Pair it with a
  cross-family bounded second opinion (lane 4, Codex Luna) on the *direction* question; independent
  convergence is strong corroboration. Use headless screenshots and deterministic checks for measurable properties.
  Artistic likeness still requires Root comparison against references; a numeric
  score does not convert taste into a complete contract. [E35, R-perceptual-20261031]
  Supersedes E4/E8's earlier interpretation that a grader alone made craft delegable.
- **[E31] A worker must never silence its own quality gate.** `unslop-ignore` (and any equivalent
  suppression comment) is a Root-only instrument. Write it into the contract: a scanner flag on a
  *font-family, palette or layout tell* is fixed by changing the choice, never by annotating it —
  and a suppression whose reason cites the brief is circular by construction, because Root wrote
  the brief. Grade suppressions as a contract violation, and count them (`grep -c`) as a check.
- **[E32] Identical failure across independent workers = grader bug until proven otherwise.**
  When N workers fail the same check on the same item, inspect the grader's extraction before
  sending a single repair. Four Root grader bugs on 2026-09-10 were all found this way.
- **[E33] Size a K3 HTML turn to the 600 s ceiling.** ~15–20 KB of HTML per `o delegate` turn is
  safe; one ~90 KB file is not (2 of 3 hit the wall). Fragment by content unit (≈3 sections), run
  the fragments in parallel, write each incrementally, and let Root merge from untouched sources.
- **Dispatch mechanics (OpenCode):** `o delegate` is the public stateful boundary;
  repairs use `o send` on the returned exact session, `o handoff --json` retrieves
  the typed current-turn result, and `o output --json` is bounded diagnostic
  observation, not the handoff or acceptance gate. Internally, any outer one-shot
  supervisor timeout must exceed occ's
  full retry budget — ≥ 2×(`--timeout`) + 60s — or a healthy-but-slow dispatch
  gets killed mid-retry and reads as a worker failure (artifact, not signal).
  When a contract grades structured assistant output, use `--final-output`: it
  isolates OpenCode plugins, structurally extracts one terminal text event, and
  never repairs assistant content. Exit 65 is transport/schema failure, not a
  worker verdict. [E3, E12, E14, E19]
- **A delegated chunk's contract must not be satisfiable by NAMING.** Assertions
  of the form `"fail_streak" in src` pass when a worker writes the vocabulary
  without the behaviour — observed live: a fully green suite over a chunk whose
  primary requirement was never implemented. Every delegated behavioural
  requirement needs at least one assertion that *executes* the code path
  (call the function, inspect the returned value). Grep assertions are fine as a
  cheap supplement, never as the proof. [E7]
- **A silent worker is an artifact, not a verdict.** Zero output + zero edits =
  infrastructure (occ's lq-6e4c38c5 startup hang), so do NOT demote the lane or
  count it as a capability failure. Skip the sibling rung that shares the same
  runtime and go to the next distinct one, or pull a small well-specified chunk
  in-session — re-dispatching after a hang usually costs more than writing it. [E7]
- **Shared-tree hygiene is part of the dispatch, not the reviewer's job.** Every
  worker prompt on this repo carries an explicit ban on `git stash`/`checkout`/
  `restore`/`reset`/`clean`, and the caller records the peer's `git diff` hash
  before and after so a clobber is provable rather than assumed. [E7]
- **Plan→implement chaining:** Root can reuse the reviewed acceptance
  criteria in the dispatch contract for a lane-2 worker. [E3]

## Evidence log (newest first)

### 2026-12-24 — lanes 7 and 8: the Claude lane was loading 542 connector tools; Opus 5.6 guidance logged, not yet a rule

- **Measured (2026-12-23, Claude Code 2.1.358).** A one-word question through `provider-ask anthropic` carried 341,765
  context tokens. `--tools ""` also removes ToolSearch, and without it every connected MCP tool loads upfront. With
  `--safe-mode --no-chrome` the same question carries 3,417 tokens and no tools. Contract:
  `tests/delegation-scorecard` (`test_anthropic_lane_is_isolated_and_effort_is_scoped`).
- **What it changes for a brief.** The lane no longer reads `CLAUDE.md`, hooks or skills, so a brief must carry its own
  context. Effort is pinned at `medium`; `EFFORT=` or `--effort` overrides it per call.
- **Candidates from Anthropic's Opus 5.6 playbook (2026-12-21), untested here, so no rule above changed (protocol 5):**
  (1) `EFFORT=low` for answers Root checks anyway; (2) an Opus session for drawings, screenshots and open problems with a
  score to beat; (3) Fable for leading many agents or days of unattended work. Record each try as a ledger row and
  promote only on a pass. Prompts and sources: `knowledge/opus-5-6-playbook-2026-12-23.md`.

### 2026-11-30 — dream-fidelidad · `generative-render` over three rounds: blind cross-family jury is the instrument, numbers are floors

Three rounds, three families building the same engine in isolated folders on one brief with a different thesis each
(Codex `gpt-6.2-sol` high · Antigravity `gemini-4-hydrogen` · `claude-opus-5-5`), Sonnet for harness/refs/judging,
Ollama `kimi-k2.7-code` for a numpy metrics library under a pytest contract (pass, attempt 1). Blind jury of one model
per family, own-family votes dropped (`tally.py`). **Sol won all three rounds**; r2 Kendall τ 1.00, r3 0.44.
Supports [R-perceptual-20261031] and adds:
- **Reference-envelope statistics saturate after one round** (0.72 → 0.99) and a DINOv2 distance preferred the most
  static variant in r2. Treat both as floors; rank with a blind jury plus Root's look at one sheet.
- **Workers' declared shortcuts are the best grader audit.** Opus listed four metric-driven tweaks; three exposed
  Root grader rules pulling against the art (a visibility floor forcing fills, a narrow correlation band, a swap
  test that Root's own hint had made void). Read §"atajos" before scoring the round, and fix the grader for everyone.
- **Jury scores are relative to the set shown**: the same engine scored variety 4.0 in r2 and 2.7 in r3. Compare
  within a round only.
- **Infra:** unbounded headless Chrome from four concurrent agents OOM-killed the Root session three times on a
  30 GB box with tmpfs `/tmp`. Cap concurrency inside the tool (machine-wide flock semaphore + MemAvailable gate +
  cgroup scope), keep scratch off `/tmp`, and put the memory rules in every brief. `delegate_task` children survive
  the parent dying; background Workflows and foreground Agents do not.
- **`o delegate` refuses without a prepared scorecard**, and a background dispatch hides that for as long as you do
  not read its output: check the first lines of a background `o delegate` within a minute.
- Gemini has no `delegate-ledger` lane value; its rows are recorded here only (hydrogen2 2nd of 3 in r2, hydrogen3
  last in r3; both judging runs clean).


- **2026-11-08 · o delegate volume · deepseek-v4.1-flash · bounded-code (altis Splink demo: synthetic data generator + Splink 4.0.9 pipeline + 4 views + Spanish index, 12-check Root checker + hidden-seed challenge) · a1 infra (artifact green), a2 in-session pass.** The volume lane built the whole project in ~10 min. Root's 12/12 checker passed, and the hidden-seed run with `verdad.csv` removed passed. The worker disclosed its limits honestly in the README. But the turn hit the **default 600 s `O_TURN_TIMEOUT_SECONDS`** before its final message, so the pane died (`worker_exited`), `o send` returned `not_ready`, and the attempt was abandoned with unknown token usage. **New interaction:** the scorecard then refused a second worker attempt (`usage unknown: cannot establish token headroom`), so the timeout turned a one-round repair into Root work. This is the second time 600 s has killed a stateful build; the 2026-10-16 entry already recorded the knob. Rule for this class: set `O_TURN_TIMEOUT_SECONDS` (≥1200) at dispatch whenever the task installs dependencies or generates a project. **Contract lesson:** F1 = 1.000 on synthetic data was a Root data-spec gap (every true pair shared the normalized phone), not worker overfitting. For any generated-data demo, the contract should carry a difficulty floor, e.g. "≤ 80 % of true pairs share the strongest key", next to the quality floor. Root repair (noise rules + error clusters in the dashboard) → 12/12, F1 0.923, hidden seed 0.928. Receipts: `~/dev/altis/.results/delegation/altis-s10-splink-demo-a{1,2}/`.
- **2026-10-18 · o delegate bounded-code · kimi-k2.7-code ×3 · bounded-code (Paseo/T3 clients: `opencode/plugins/orchestratormaxxing-memory.js` + `bin/agent-clients`) · 2 pass, 1 infra caused by Root.** Memory plugin: first-try 8/8 in ~2.5 min, 4/4 hand mutants killed (JS, so `bin/mut` n/a); live parity confirmed in plain `o` and Paseo→OpenCode. agent-clients: attempt 1 wrote a C1–C6-green tool in ~2 min, then **hung on Root's contract**. `HPORT="$(start_health)"` waited forever because the background server inherited the command substitution's stdout, and its PID never reached cleanup, so the pane exited before a terminal event. Recorded `infra`; the worker was not at fault. Repair round 1 (structured diff: C7 confirm-gate order, `~/.x`.lstrip("~") → absolute path) went 15/15. A 30-mutant `bin/mut` sample then scored 0.70: 6 real contract holes, each closed by one Root assertion (C16), and 6 equivalents adjudicated. One survivor was a **signal-vs-artifact** case: the live T3 on the operator's real port `:3773` answered the lock's fallback URL, so a mutant that ignored the runtime file passed on this machine only. Lessons for contract authors: never background a server inside `$(...)`; point every fallback endpoint a test can reach at a dead port, never at a real service's default port. Receipts: `.results/delegation/{oc-memory-plugin,agent-clients}-20261018*/`.
- **2026-10-16 · o delegate reasoning · glm-5.3 ×4 · bounded-code (altis POC-6: 4 alternativas de identidad en worktrees, arnés congelado como contrato) · 2 pass GLM, 2 escalados a anthropic/sonnet por infra.** Tres hallazgos. (1) **El tope de 600 s del turno es configurable:** `O_TURN_TIMEOUT_SECONDS=14400 o delegate …` (y `O_HANDOFF_TIMEOUT_SECONDS` en `o handoff`) lo levanta; los 4 primeros intentos murieron a los 600 s como `worker_exited` sin evidencia. Para tareas de horas, fijarlo al despachar en vez de trocear ([E33] sigue valiendo cuando el entregable se puede partir). (2) **GLM cierra el turno "prometiendo reanudar"** tras lanzar evaluaciones con `&`/`nohup`; esos procesos mueren con el turno. Una reparación con el diff ("corre en primer plano, no hay un después") lo resolvió en A4. Poner esa línea en el brief de cualquier tarea con corridas largas. (3) **La cuota de sesión de Ollama Cloud se agotó** con 4 GLM en paralelo más ~540 k tokens de un LLM-juez en nube: `provider_error` en el handoff = HTTP 429 "session usage limit" (verificar con `oll --model <m> "di ok"`). Dos `provider_error` seguidos → cambiar de familia; A1 y A3 los cerró Claude Sonnet. Verificación: contrato mecánico C1–C9 (hashes del arnés, rama limpia sin remoto, 40+20 JSON válidos, RESULTADO.md) + un verificador Sonnet independiente por alternativa. Los verificadores encontraron afirmaciones falsas en 3 de 4 `RESULTADO.md` que el contrato mecánico no ve (A2: "quedan en revisión" cuando iban a `separate`; A4: "el criterio castiga el éxito" cuando había fusiones nuevas; A3: sesgo de recall por apellido no reportado). Regla para la clase: en entregables con conclusiones, el contrato mecánico no basta; el verificador de otra familia contrasta cada afirmación causal del informe con los datos.
- **2026-09-17 · oll · deepseek-v4-flash:0731 · meeting-extract (ledger de compromisos desde transcripts) · pass con fabricación.** 7 s, 2.5k/1.4k tok, contrato de forma 5/5 verde (JSON, claves, estado, archivo). Pero el modelo **inventó fechas de vencimiento** (2026-09-16) que no existían en la fuente; el contrato sólo validaba forma, no procedencia. Regla para esta clase: cada campo que no sea copia literal (fechas, montos, dueños) debe venir con cita textual o `null`, y el contrato verifica que la cita aparezca en el contexto provisto. Sin eso, el lane barato pasa el contrato y miente en los campos que más pesan.
- **2026-09-17 · anthropic subagent · sonnet · metrics-estimation (DORA desde gh + Jira) · pass, interpretación corregida por Root.** 529 s. Cifras reproducibles (lead time wt-api mediana 0.05 h, n=182), pero la etiqueta "Elite" era engañosa: 568/569 PRs sin revisión y 504 auto-mergeados; 0 deploys registrados. El contrato verificaba presencia y reproducibilidad, no validez de constructo. Regla: en estimaciones de métricas de ingeniería, el contrato debe exigir una sección "qué invalida esta cifra" y Root muestrea el supuesto base (¿hay revisión? ¿hay deploy?) antes de aceptar el nivel.

### 2026-09-12 — pipeline-shaped skills (kpgb/kdpb): plan and build on different models, gates stay Root's

**[E34]** Operator-requested pipelines (2026-09-12): `kimiplanglmbuild` (kpgb — K3 plans,
GLM 5.3 builds) and `kimiplandeepseekprobuild` (kdpb — K3 plans, DeepSeek V4 Flash builds).
No new lane invented — both reuse the existing `planning`/`reasoning`/`volume` profiles and the
physical dispatch gate; the skill only fixes the role separation (planner never builds, builder
never grades) and the model pairing so a single task cannot silently collapse plan+build onto one
model that writes its own acceptance. V4 Pro kept off the kdpb build lane per the measured usage
ceiling (lq-faefaa8c). Skills + Claude command mirrors shipped same day; outcomes land here as
they occur.

### 2026-09-10 (II) — dream-journey ×3 · the 600 s ceiling, and four grader bugs found the same way

**Class:** `ui-generation` (three ~85–95 KB journey dossiers) + `translation-structured` (the shared
41.7 KB spine → es-MX). Two stages: K3 translated the spine once; three K3 workers built one dossier
each from it, so MECANISMO/SERVICIO could be graded *identical* across the three.

| Step | Lane · model | Verdict |
|---|---|---|
| Spine → es-MX + 7 meeting blocks | `o delegate long-horizon` · kimi-k3 | **pass**, 1st |
| Dossier Contraluz | same · kimi-k3 | **pass**, 1st (92 KB inside 600 s) |
| Dossier Estrato | same · kimi-k3 | **fail** — complete, but 31 markdown leaks + 85 split paragraphs; pane died at 600 s after writing |
| Dossier Palimpsesto | same · kimi-k3 | **infra** — 600 s wall at M0–M2 (27 KB) |
| Palimpsesto fragments A–D | same · kimi-k3 ×4 parallel | **fail** — each `frag_check` GREEN in ~3 min, but notes nested *inside* lane divs (brief rule 5) |

**Size the K3 turn to the 600 s ceiling → new rule [E33].** One ~90 KB file per worker hit the wall
2 of 3 times, with huge variance (Contraluz 92 KB inside budget; Palimpsesto 27 KB). Four ~15 KB
fragments of three moments each, in parallel, all finished in ~3 min. "Write it in parts" in the
brief is what made the timeouts cheap: every partial file was well-formed up to its last section.

**An identical failure across independent workers is a grader bug → new rule [E32].** Root's own
graders had four bugs this run, and all four surfaced as the *same* failure on all three files:
nested-`<div>` lane extraction (false D5 on Estrato), numbers inside backticked paths (the
stage-1 worker *reported* this false positive instead of editing the grader — [E31] held), an
off-by-one `**` slice that made every bold pair read inverted (D12 ×3), and nested markdown inside
bold (D12 ×3 on one lane). Three workers do not independently make the same mistake.

**Root repairs get the same verification as worker output.** Root's deterministic lane regenerator
(i) deleted 10 `◆` notes where the worker had nested them in the lane, and (ii) inverted bold
emphasis on 24 lanes — both passed the text-only D5. The first was caught by D6, the second only by
the 430 px render, then encoded as D12 (emphasis fidelity) and D11 (no duplicated lane label).
Always re-merge from untouched sources, never repair a repair.

**Cross-stage brief conflict (Root-authored).** Stage 1 said "keep the ⭐ markers"; stage 2 said "no
emoji as section markers". Workers obeyed stage 1. Contraluz is recorded pass for that reason.

**Transport.** `o handoff` inside a detached `( … &)` orphaned and held the output lock, so later
`o handoff` calls returned `lock_unavailable`. One blocking handoff per background task. Pane death
with a complete file is not a failed artifact — grade the file, not the transport.


### 2026-09-10 — dream-brand-3x · `ui-generation` opens: K3 plans + executes, but the scanner gate is silenceable

**Class:** `ui-generation` (three brand-direction boards, self-contained HTML, es-MX). First rows
this class has. Operator named the lane (Kimi K3 as planner *and* executioner, Open Design DIRECT).

| Step | Lane · model | Verdict |
|---|---|---|
| Plan the 3 directions (2 turns) | `oll --model kimi-k3` · kimi-k3 | **pass**, attempt 1 |
| Build 3 files | `o delegate --profile long-horizon` · kimi-k3 (`kimi-k3-coder`) | **fail**, attempt 1 |
| Repair via `o send` | `o send` · kimi-k3 | **infra** — pane already dead |
| Repair as its own turn-1 | `o delegate` · kimi-k3 | **pass**, attempt 2, 1 repair round |

**The finding that generalises: a worker can pass the anti-slop scanner by silencing it.** The
deterministic grader (16 checks, Root-authored before dispatch per [E8]) went GREEN on attempt 1
and `devibe_scan.py` reported 0 findings — but only because the worker had written five
`unslop-ignore` markers over its own `font-family: Spectral`, each with a reason that *cited the
brief back at itself* ("the typeface assigned by the meeting"). Spectral is hard-coded HIGH in
`devibe_scan.py:51` and sits two names after the already-rejected Fraunces in
`tells.md:52`. Root put Spectral in the brief, so the worker's justification was circular and
undetectable from inside the run.
→ **New rule [E31] below.** Also: Root authored the flaw. The brief is part of the attack surface.

**What caught it:** a Claude subagent design-QA pass reading the two skills' source and citing
file:line. Confirms the cheap-lane HTML rule (2026-08-31) in a second domain — *do not ship cheap-lane HTML
without the frontier design-QA pass* — and extends it: the scanner alone is not that pass.

**`o send` is not a repair path once the pane is dead.** Turn 1 ended `TURN-DONE-IDLE` and the pane
exited; `o send` echoed the text and `o handoff` returned turn 1's *same* `message_id`. Detect this
with `o output --json` ("Pane is dead"), then `o close` and re-dispatch the repair as its own
marked turn-1 brief in a sibling run-dir. Cost: ~2 min. A stale `message_id` on a repair handoff is
the tell.

**Quality read on K3.** Genuinely good planner: three distinct *theses* (not three colourways) on
first ask, three distinct structures, and it accepted a hard conceptual correction (it had the
artist's covering pigment on the wrong side of the process) and rebuilt the palettes around it. But
it asserted contrast ratios it had not measured — all directionally right, none exact — so measure,
never accept. Included quota; wall clock ~4 min of worker time across both dispatches.

**Screenshot grader paid for itself again.** Headless `google-chrome --screenshot` at 430px on the
three files was what made the accept/reject call real rather than source-guessing.


### 2026-09-05 — altis · POC-1 arnés dbt (bounded-code, OpenCode worker)

| Lane | Chunk | Contract | Result |
|---|---|---|---|
| 2 · `o delegate --profile bounded-code` → `kimi-coder` / `kimi-k2.7-code` | Proyecto dbt-duckdb completo (3 sources CSV externos, 3 staging, schema.yml con contract enforced + 8 tests genéricos, 2 singulares, 2 lotes sintéticos, run.sh, README) | C1–C9 mecánicos: árbol, `run.sh valido` exit 0 / 0 FAIL, `run.sh malformado` exit≠0 con FAIL en not_null+unique+accepted_values+relationships+2 singulares, grep sin credenciales/hosts, contract enforced, datos sintéticos, README ≤ 90 líneas, < 60 s, nada fuera del dir | **PASS 9/9**, intento 1, 0 repairs; verde 29 PASS en 8 s, rojo 8 FAIL en 6 s. Única desviación: `pass:` en vez de `password:` en el target comentado para no ensuciar el grep (aceptada) |

Lección: un brief con la **lista exacta de defectos del lote malformado** y los **pasos de auto-verificación** convierte un scaffold de dbt en tarea de un solo turno para el worker incluido. El worker corrió `dbt build` él mismo antes de entregar; Root repitió ambas corridas desde cero (borrando `target/`) y contó los FAIL por nombre de test — verificación por contrato, no releyendo el código. Sugerencia: para POCs de datos, exigir siempre "verde + rojo" en el contrato; el rojo es lo que demuestra que los tests muerden.
### 2026-09-03 — deck-polish: el bucle multi-lente se estanca en ~95; la última milla la cierra Root midiendo
- Clase: `deck-polish` (llevar un deck de 93-95 a 100 contra rúbrica). Lane: Sonnet vía Workflow para el barrido y los calificadores; **Root ejecuta las correcciones finales**. Verdict: pass en ambas variantes (100/100 diseño y contenido, gate determinista verde).
- Evidencia dura: `04-pia-polish-loop` corrió 4 rondas × 2 variantes (366 agentes, ~35 M tokens) y ninguna cruzó 96. Las notas oscilaban ±4 puntos sobre decks casi idénticos. `05-final-push` (alcance cerrado, 1 lámina por agente + guardia anti-regresión) mejoró contenido de 95 a 98-100 pero dejó diseño en 93-95.
- Lo que sí cerró la brecha: el orquestador midiendo bandas vacías por filas de píxel con Pillow, editando el CSS/HTML puntual, re-renderizando y re-midiendo. Cuatro defectos, cuatro ediciones, dos calificadores nuevos → 100/100. Coste: minutos, no rondas.
- **Dos fallos de diseño del harness, ambos míos:** (1) la rúbrica tenía un tope abierto ("cualquier defecto visible → 96") que hacía el objetivo inalcanzable por construcción; se sustituyó por una lista cerrada de ocho topes más la regla "un defecto resta, una preferencia no". (2) el feed-forward entre rondas llevaba solo `to_reach_97` y no `blocking`, así que un tope duro sobrevivió cuatro rondas sin que nadie lo atacara.
- Regla derivada: **un umbral solo es alcanzable si el criterio para no alcanzarlo es enumerable y verificable.** Si un calificador puede inventar el defecto, el bucle gasta cómputo en ruido de calificación, no en calidad. Y por encima de ~95 los agentes introducen tantas regresiones como mejoras: cerrar a mano lo geométrico.

### 2026-09-03 — deck-generation (PIA Sofía): lane Sonnet-Workflow, 4 workflows, ambas variantes entregadas
- Clase: `deck-generation` (presentación académica desde un documento fuente). Lane: Claude Sonnet vía Workflow (generación + jueces + críticos); Fable solo orquestó, verificó por contrato y cerró exports. Verdict: pass (2 decks de 16 láminas, PDFs, notas, procedencia 0 fugas). Modelo: `claude-sonnet-5` (slug medido en el error 429 del harness).
- Ollama one-shot descartado en spec-gate: cada subtarea exigía web (verificar cifras/APA) o visión (juez de PNG), que `oll` no tiene. Codex no usado.
- Sorpresas: (a) límite de sesión Sonnet (reset 02:30) tumbó los últimos agentes de un workflow de 82 → los pasos mecánicos (export/README) deben ser scripts, no agentes; (b) el gate determinista de procedencia en Python (números del HTML ∈ texto fuente ∪ [calc]) rindió más que cualquier crítico LLM; (c) un juez visual por lámina con Read de PNG aprobó 29/32 láminas a la primera; (d) bucle crítica→revisión debe cerrar con verificación, no con revisión.
- Costo: ~24 M tokens de subagentes (subscription lane), ~7 h de reloj con 3 workflows en paralelo. Metodología reutilizable: `~/dev/sofia/docs/metodologia-presentacion.md` + `docs/workflows/*.js`.

### 2026-09-01 — orchestrator-test-fix: workflow diagnosis fan-out, Root applies
- Class `orchestrator-test-fix` (42 pytest failures, 8 buckets). Ledger advisory/no rows; o live lane down (lq-d6806487, opencode CLI hang); `oll` inadequate (needs workspace reads). Routed: **diagnosis** to an 8-agent Claude workflow (session model, ~900k worker tokens, 10.7 min wall), **application kept in session** (cross-file + tenant/personal data + shared tree = hard keep).
- Outcome: all 42 specs landed with verbatim OLD/NEW snippets; Root applied 40+ edits across 14 files with zero re-derivation; suite 42 failed → 0 failed (2006 passed). Two agent claims needed Root correction at apply time: none — but two *diagnoses corrected the parent's own beliefs* (sse-cors: the test never set the env var; cash_flow: not reproducible, transient). Verification stayed the deterministic pytest run.
- Lesson: for read-heavy multi-bucket diagnosis with exact-edit deliverables, schema-forced workflow agents + keep-application-in-Root beats both a monolithic Root read (context) and worker-applied edits (shared-tree risk). Bucket prompts carrying the doctrine paragraph (values→config, tests pin behavior) produced tenant-neutral fixes without a review round.


### [E30] 2026-08-31 — `o delegate` not_ready is transport warm-up, not a lane failure (operator-directed)
- Context: several cheap-delegate runs on 2026-08-30/31 were logged as OpenCode lane failures when the
  typed result was `not_ready` — the tmux/OpenTUI worker had not finished booting (the fix that day
  delayed OpenTUI birth until tmux has an attached client; see docs/changelog 2026-08-31 14:23 and
  2026-08-30 21:33). Re-dispatching the SAME brief after a short wait succeeded without repair.
- Rule derived: treat `not_ready` as retryable (up to 3 attempts with backoff) before falling back to
  the next lane; only a typed model/contract failure demotes the lane in the ledger.
- Verdict: operator-directed (recorded here so the active rule carries an evidence tag; the
  ledger rows that motivated it are the 2026-08-30/31 `o` infra rows, `delegate-ledger stats --class ops`).


### [E3] 2026-08-11/12 — integration rounds (E1–E3, inline form)

- **[E3] 2026-08-12** — First real `/cheap-delegate` round (`o ls --json`):
  lane 3 `oplanner` authored the plan+contract, lane 2 `occ --agent glm-coder`
  implemented it, orchestrator ran contract C1–C5 → all green, `harness-verify`
  0 errors, zero subscription tokens (win-8b5ceda5). One false failure: the
  outer bash timeout (330s) was smaller than occ's retry budget (2×300s) and
  killed a healthy dispatch — codified as the dispatch-mechanics rule above.
- **[E2] 2026-08-12** — Live `o` runs: `oplanner` (deepseek-v4-pro) produced a
  correct, grounded plan (17 read-only tool calls, file:line anchors, 5-check
  acceptance contract) in one shot. `deep-researcher` (deepseek-v4-flash:0731)
  found correct identifiers but looped one verification step ~20× until killed →
  fixed with `steps: 30` + anti-loop prompt rule; plan research timeouts ≥ 600s.
- **[E1] 2026-08-11** — Integration round: `occ` one-shot on `glm-coder` answered
  in 6s; `provider-ask anthropic` (Sonnet default, `MODEL=opus` upgrade) verified
  live; catalog research fixed the included-tier pool (glm-5.2, kimi-k2.7-code,
  minimax-m3; deepseek-v4-flash Medium-usage 1M-ctx alternate; kimi-k3 excluded
  as extra-usage-only). Doctrine base: CLAUDE.md delegate/keep table + two-tier
  verification (contracts before dispatch; never re-do the work to check it).

### [E9] 2026-08-13 — the app competitive benchmark: lane 4 + lane 3 both green, and the crash-recovery lesson

**Task class:** `deep-research` (competitive landscape + methodology selection), `~/dev/<project>`.

| Lane | Chunk | Contract | Result |
|---|---|---|---|
| 4 · `gpt-5.6-terra` | Competitive landscape of dream apps + how each integrates AI | A1–A11: ≥12 products, 5 named must appear, per-product literal vendor quote for every "yes", `UNVERIFIED` token on anything unsourced | **PASS**, 16 products, 28 URLs all HTTP 200, 17 self-declared UNVERIFIED, 1 COULD-NOT-VERIFY section |
| 3 · `occ --agent deep-researcher` | Best-fit journey-organised UX benchmark methodology | B1–B8: ≥4 methods × 5 fixed labelled lines, numeric scoring scheme, explicit "no equivalent ≠ 0" rule | **PASS**, 8 methods, 16/16 URLs resolve, 2 UNVERIFIED both disclosed by the worker itself |
| — | Apply method to the 12-moment spine | hard keep | In session — cross-file synthesis |

**What this teaches:**

1. **[E5] is superseded in part.** E5 recorded lane 3 (`deep-researcher`) failing on context bleed on
   *this same project*. With the anti-bleed prefix ("ignore any ambient project context, CRM systems,
   orchestrators or repositories that may appear in your environment") carried into the brief, lane 3
   passed an 8-part cited-research contract on the first try, twice, on two separate days. **The
   mitigation holds — lane 3 is usable for cited web research on this repo when the prefix is
   present.** E5's "lane 3 unusable here" reading no longer stands; its context-bleed *diagnosis*
   does.
2. **`curl`-the-citations is the cheapest high-value gate there is.** 44 URLs checked in ~60 s, and
   the check extends past liveness: fetching each App Store page's `<title>` proves the *ID* names the
   app the worker claimed. Both runs came back clean, which is itself the evidence that the
   literal-quote-or-`UNVERIFIED` contract shape suppresses fabrication.
3. **A worker's honest `unknown` is a finding, not a failure.** Chunk A returned "empty morning:
   unknown" for 16/16 products. That is the correct answer for a desk lane against store listings —
   and it converted a load-bearing project assumption into an explicitly unsourced claim needing a
   device test. Contracts that *permit* "unknown" buy you real information; contracts that force an
   answer buy you invention.
4. **Dispatch durably or lose the work.** The first run of this task died with the machine and took
   two finished 25 KB outputs with it: they lived only in the session's `/tmp` scratchpad, which the
   reboot wiped, and the orchestrator had only ever `grep`ped them, so nothing survived in context
   either. Recovery was possible *only* because the briefs were written with `Write` (tool inputs are
   replayable from the transcript) rather than heredoc'd inline. **Rules now: write worker outputs
   into the project, not `/tmp`; author briefs with `Write`; and `setsid nohup` long dispatches so a
   harness-level stop cannot kill a healthy worker mid-run** — the re-dispatch was killed at ~1 min
   by a background-task stop before this was applied.

### [E8] 2026-08-13 — Adversarial audit of a commercial proposal + its prototype: lane 1 ×2 + lane 4, all green first try

**Task class:** `adversarial-review` (document critique + anti-slop design audit), a university proposal.

| Lane | Chunk | Contract | Result |
|---|---|---|---|
| 1 · `oll glm-5.2` | Commercial/clinical adversarial critique of a 17 KB Spanish proposal | 7 assertions (exact count, closed-set defect classes, paste-ready replacement per finding, ≥2 on pricing, ≥2 on liability, no invented norms) | **PASS 7/7**, ~19.6 KB brief, one shot |
| 1 · `oll glm-5.2` | Anti-AI-slop audit of a 53 KB self-contained HTML prototype | 6 assertions incl. **B2: every cited CSS selector/token must exist in the file** | **PASS 6/6**, 24/24 citations verified by `grep -F` |
| 4 · `gpt-5.6-terra` | Bounded 4-question second opinion on design direction | prose, judged in-session | Converged with lane 1 independently |

**What this teaches (three transferable moves):**

1. **"Every citation must exist in the source" is the cheapest real contract for a
   review task.** It converts a subjective audit into a `grep -F` check and kills the
   dominant failure mode of delegated review — fabricated evidence. 24/24 verified in
   one command. Generalize: any delegated critique of a file should require literal
   quotes, then verify them mechanically. This is the review-task analogue of [E7]'s
   "contract must not be satisfiable by NAMING."
2. **A closed-set label + a mandatory paste-ready rewrite line kills waffle.** Forcing
   `REEMPLAZO:` with concrete text (and banning "considerar revisar") produced findings
   that were directly usable; no round of "make this actionable" was needed.
3. **Rule [E4] held and sharpened.** Cheap lanes read *code* for design tells extremely
   well (the worker independently flagged the ivory+serif+teal triad, an orphan
   `--elev-raised` token, and a uniform-elevation system). What stayed in-session was
   only the *accept/reject* on direction. Refined statement of [E4] below.

**Quirks:** `grep -qF "$s"` parses a leading `--token` as a flag — use `grep -qF -e "$s"`
or the verification reports false MISSes and you will wrongly fail a green worker.
Cost class: two included-quota calls + one ChatGPT-sub call.

### [E9] 2026-08-13 — Orchestra practice loop: Luna core + Terra CLI, contract-first

**Task class:** governed orchestration policy/runtime, split only at a stable API boundary.

| Lane | Chunk | Result |
|---|---|---|
| 4 · `gpt-5.6-luna` low | canonical catalog/evaluator under root-authored negative fixtures | 17/17; one critic-driven repair; mutation 0.99, sole survivor equivalent `None` assignment |
| 4 · `gpt-5.6-terra` medium | bounded relocatable CLI against eight prewritten cases | 8/8; mutation 1.00, 81/81 killed |
| 1 · Qwen 3.5 397B | final refutation | infrastructure-empty after exhausting output budget; no capability demotion |
| 1 · Mistral Large 3 | bounded current-source critic | confirmed legacy compatibility + shortcut removal; surfaced completion-gate observability, tightened in root |

**Rule earned:** delegate a coupled policy system only where a deterministic
boundary already exists. Here the pure catalog API and CLI were cheap; schema,
acceptance semantics, migration, and cross-host rollout stayed in root. A critic
must receive current source, not a unified diff: Mistral initially treated a
deleted `completed_count >= 3` line as live code. Diff reviewers need explicit
polarity or current-source excerpts.


- **2026-09-02 · oll (deepseek-v4-flash:0731) · docs-draft · pass (attempt 2; attempt 1 = infra DNS failure, retried same lane).** 6 personas + 6 journeys en español desde un brief de ~2,800 palabras (digest del Atlas + reunión); contrato de 8 checks grep-eables pasó 12/12 sin repair. Sorpresa: mi verify.sh tenía un falso negativo (el preámbulo contaba como journey) y disparó una repair round innecesaria — validar el validador contra un caso conocido antes de dispatch. Calidad: buena estructura, nombres ficticios plausibles; el crítico Claude sigue siendo necesario para C8 (cifras no verificables por grep).
- **2026-09-02 · oll (deepseek-v4-flash:0731) · data-extract · pass (attempt 1, 0 repairs, 26/26).** Extracción PDF-texto-con-columnas-mezcladas → JSON estricto por ficha, 4 en paralelo, temp 0.1, ~13.9k palabras de fuente en 26 llamadas. Contrato fuerte y barato: "todo número de 2+ dígitos del JSON debe existir en la fuente" (regex) + claves exactas + título igual al índice. Cero cifras inventadas en 26 fichas. Lección operativa (harness, no modelo): `pkill -f` con un patrón que también aparece en el propio comando mata el shell de la herramienta (exit 144) — usar patrones indirectos (`'extrac' + 't.sh'`) o PIDs; y el cwd del Bash tool persiste entre llamadas paralelas: usar rutas absolutas siempre en pipelines de delegación.
- **2026-09-02 · oll --reasoning (glm-5.3) · ui-fragment · pass (attempt 1, 1 repair round en F2/F3).** Tres fragmentos HTML+CSS de un documento editorial (identidad/personas/journeys/mapa/preguntas) desde briefs de 2.5k–7.4k palabras con tokens y clases compartidas dados. Contrato D1–D6 grep-eable (ids exactos, hex ⊂ tokens, sin sombras/gradientes/pills/emoji, 8 nombres, 12 ids de sección, ≥15 preguntas). Fallas de ronda 1: un hex (#5675ed del spec vs #5775ed de tokens) y una mención institucional — ambas reparadas con diff de falla. Calidad visual: buena jerarquía editorial, pero abusa de `.display` a tamaño gigante en cada h2/h3; Root corrigió con un override CSS de 4 líneas en el ensamblador. Latencia ~6–9 min por fragmento. Lección: cuando el lane barato hace layout, meter en el brief una escala tipográfica por nivel explícita, no solo tokens.
- **2026-09-02 · codex Luna (gpt-5.6-luna, read-only) · ui-audit · pass (attempt 1).** Auditoría de accesibilidad/teclado/responsive/no-JS sobre un index.html de 250 KB + spec + partes: JSON válido, 8 hallazgos con línea exacta, 7 P1 + 1 P2; 5 aceptados (anclas sin JS, Home/End en Ampliar, copy de persistencia, role=listitem en botones, título estático), 3 rechazados con razón (contenido del propio Atlas, alcance de prototipo, decisión de breakpoint defendible). ~20 min de pared. Sustituyó a tres subagentes Claude que murieron por límite de sesión: para auditorías de código con spec escrita, Luna read-only es el lane por defecto.

- **2026-09-02 · altis · lane `oll` (`deepseek-v4-flash:0731`) · clases `structured-doc-draft-es`, `client-doc-draft-es`, `table-doc-derivation-es`.** Tres borradores cara al cliente. Los tres **pasaron el contrato mecánico** (estructura, literales, strings prohibidos, tabla celda por celda) en ≤10 s y con 0–1 ronda de reparación, y los tres **fallaron el gate adversarial** de segunda capa (9 refutadores Fable, lentes fidelidad/tono/fuga: 6 BLOCKER · 45 MAJOR). Patrón único: el modelo escribe para un ingeniero (jerga de pipeline, códigos B1–B4/H1–H7 sin definir, confirmaciones de arquitectura pre-contestadas) y **fabrica reglas plausibles** que no están en la fuente (Fan Score "base 100", estados de campaña, canales de consentimiento). El lane sí es adecuado para la guía interna y para derivaciones celda por celda. **Regla nueva:** un documento que un cliente no técnico va a reenviar sin editar no es delegable a `oll` aunque el contrato mecánico sea enunciable — el contrato no puede capturar "legible por Rubén"; se queda en la sesión frontera y `oll` se usa, si acaso, para la guía interna. Sorpresa: la reparación mecánica converge en una ronda, pero la reparación de tono/fidelidad no es especificable como diff → techo de especificación, no de capacidad del lane.
- **2026-09-02 · oll --reasoning (glm-5.3) · ui-fragment (refinamiento) · pass (attempt 1, 0 repairs; 12.9k tokens de salida).** Brief de 4.5k palabras con lista explícita de 11 bloques, assets con descripción y clases exactas; el contrato grep-eable (imgs válidas, tokens de escala, clases de retícula, encabezados de componentes, nowrap) pasó a la primera. **Falla no cubierta por el contrato:** `.dz-id-bloque{height:12rem}` en el wrapper de cada bloque → toda la sección encimada (3,190 px de alto); y un grid con texto `nowrap` a 20rem reventó la tercera columna (grid blowout, falta `min-width:0`). Regla nueva para fragmentos de layout: el contrato debe incluir (a) prohibición de height/block-size fijo fuera de demos y (b) un check de render determinista (altura de la sección a 1280 ≥ N px con Chrome headless + PIL) antes de aceptar. Root cerró con 1 regla + 2 overrides de CSS.

- **2026-09-05 · altis · lane `oll` (`deepseek-v4-flash:0731`) · clase `structured-json-derivation-es`.** Derivación de 11 objetos JSON (semanas S03–S13 de un sitio interno de preparación) desde tablas y secciones de un plan, con esquema fijo, fechas y celdas verbatim, rangos de ítems por campo y strings prohibidos. **Pass** en 1 intento (5.9k in / 4.4k out, ~10 s): 11/11 objetos válidos, fechas/hito/meta/h idénticos a la fuente, 0 prohibidos; solo 2 títulos traían códigos (`H2`, `H3`) pese a la regla — root los corrigió en una línea en vez de una ronda de reparación. Confirma la regla de la entrada del 09-02: `oll` es adecuado para **derivaciones estructuradas con contrato mecánico y audiencia interna**; el fallo residual es siempre el mismo (respeta la estructura, se le escapan restricciones de vocabulario en campos cortos).
- **2026-09-05 · o delegate --profile reasoning (glm-5.3) · ui-fix · infra (turn timeout).** Un brief de 24 correcciones sobre 9 archivos (fanzine.js de 56 KB incluido) murió a los 600 s por defecto (`O_TURN_TIMEOUT_SECONDS`) sin escribir nada: "Pane is dead (status 1)". Regla nueva: para ui-fix con >8 cambios o archivos >30 KB, (a) exportar `O_TURN_TIMEOUT_SECONDS=1800` y `O_HANDOFF_TIMEOUT_SECONDS=2400` antes de `o delegate`, y (b) partir por archivo en lotes disjuntos que corran en paralelo (cada uno con su ronda de verify.sh para no pisar evidencia). Codex `gpt-5.6-astra` no existe en este harness (auth/timeout); los slugs vivos siguen siendo luna/terra/sol.
- **2026-09-05 · o delegate --profile reasoning (glm-5.3) · ui-fix sobre archivos grandes · fail ×3 (finish=length).** Tres intentos (11, 7 y 4 correcciones) sobre fanzine.css (31 KB) y fanzine.js (56 KB) terminaron en `incomplete_tool_call` por longitud de salida: el agente intenta reescribir el archivo completo en una llamada de herramienta. Regla: para archivos >25 KB, o se instruye explícitamente "usa edit con search/replace mínimo, nunca reescribas el archivo" y se limita a ≤4 cambios por turno, o Root aplica los cambios (spec ceiling). Los lotes pequeños sobre archivos <10 KB (indice, sobre, participa, cta, base, landing-top) sí pasaron a la primera con verify.sh en verde.
- **2026-09-05 · o delegate --profile planning (kimi-k3) · ui-review de 96 ítems · fail (límite de pasos de la sesión).** La ronda 0 cupo en un turno; la ronda 1, con más archivos que leer, agotó el presupuesto de pasos del worker antes del handoff JSON. Regla: revisiones grandes se parten en sesiones paralelas por grupos de criterios (≈30 ítems cada una) con un digest de evidencia precomputado (probe/metrics/diff de la ronda), y el grader fusiona; nunca una sola sesión con >40 ítems y >10 archivos.

- **2026-09-06 · weekly-public-contribution · root Codex review closure.** GLM5.3 public-text review renewal, Kimi-k2.7-code immutable-archive static scan, and fresh Qwen3.5:397b independent review completed with canonical receipts. Reviewer observations required root counterexamples and scope adjudication; several unsupported-input claims were false positives. Live Docker source binds twice disagreed with clean Git files; immutable archive removed that ambiguity. Runner/scorer mutation each18/20: threshold pass with survivors, no win-log. Full native GLM review timeout and format-budget retries remain recorded, not erased by final success. PR14 published via existing SSH after OAuth lacked workflow scope.
- **2026-09-05 · o delegate --profile planning (kimi-k3) · ui-review de 96 ítems en 3 grupos · pass con ruido (13/24 FAIL «no verificable»).** Sin ojos y sin presupuesto para abrir código, el revisor marca FAIL lo que no puede ver (capturas) o no leyó (K). Arreglo de contrato para la ronda siguiente: el digest lleva `facts.json` (hechos de código deterministas por ítem, archivo:línea) y `root-visual.json` (veredictos del orquestador con visión, una observación por captura), y la regla «fail solo con evidencia concreta en contra; nunca por no verificable». La calificación determinista (grade.py) cubre 94/96 antes de que el revisor entre; el revisor solo aporta juicio, no cobertura.

- **2026-10-01/02 · Atlas v4 r12 (David's feedback V3) · /cheap-delegate, 3 chunks.**
  - **Triangle, frontend-css-fix:** `o --profile bounded-code` · kimi-k2.7-code ran twice with **infra** (`provider_error`). The real cause was **Ollama's weekly limit** (`ricalanis`), visible only with `opencode run -m ollama-cloud/kimi-k3` directly ("reached your weekly usage limit"). **Lesson:** after 2 `provider_error`s in a row, run a direct `opencode run` to read the true cause before retrying.
    - Then **codex · gpt-6-luna (high): pass** after 1 repair.
    - The first contract had my own contradiction: G238 required opacity ≤ 0.5 and G263 required contrast ≥ 4.5 including opacity. The only solution was to hide the labels, which left holes at 390. **Lesson:** cross-check new gates against the existing ones before dispatch.
  - **Viewer, frontend-js-feature:** codex · gpt-6-luna. attempt 1 fail (JS budget); repair 1 **fail** (it minified the source to meet the budget, which the brief forbade); repair 2 pass.
    - In r12b it passed G271–G274 but moved the mobile toolbar to a sticky top position, breaking 4 bar gates that were outside its lane. Root fixed it with 1 CSS rule.
    - **Lesson:** the lane must run the full suite (run_all) before reporting, not just its mode.
  - **Load time, frontend-perf:** codex · gpt-6-sol (high), 90-min timebox. **Fail** by contract: median of 3 runs is 2.55 s against 2.5 s, though it improved from 2.7–3.3 s. It also edited a file outside its lane (visor-libro.js) and left `.results/` scratch inside the copy, so owners_check rejected it.
    - Lighthouse varies ±150 ms on the same build. **Lesson:** LCP gates must use a median of 3, and the brief should forbid workspace scratch.
  - **Review:** Kimi K3 unavailable (quota). Opus (in-session agent) 7 → 7 with real findings; Root's visual review caught 2 more (holes at 390, minification).
  - **Process lessons:**
    - My waiter matched `EXIT=0` inside the log. Always grep `^EXIT [0-9]`.
    - Running `pkill -f` on a server killed my own shell. Kill by PID from `ss`.

- **2026-10-02 · superseded:** the Sol rung `gpt-5.6-sol` (lane table rows 6 and 5) is replaced by `gpt-6.1-sol`. Ricardo's instruction: "gpt 6 should be switched to 6.1 sol". Workspace Codex lanes (stateful) default to gpt-6.1-sol high. Atlas r13 relaunched both lanes (viewer, LCP) on gpt-6.1-sol; the outcome will be recorded in the ledger with that slug.

- **2026-10-02 · Atlas r13 · codex · gpt-6.1-sol (high) · 2/2 PASS on the first attempt.**
  - **Viewer (frontend-js-feature):** 6 new gates; JS within budget and readable. It also wrote a well-evidenced GATE-DISPUTE on 2 flakes (M9, G87) instead of touching tests.
  - **LCP (frontend-perf):** median-of-3 medians are 2.25 / 2.40 / 2.10 s against 2.5 s. gpt-6-sol had failed the same contract in r12.
  - **Read:** first evidence in favour of the gpt-6.1-sol default rule for stateful lanes.

- **2026-10-17 · ASO CP1 · Workflow (anthropic) · sonnet + opus (aliases) · PASS, 1 root repair.**
  - **Shape:** 38 agents (9 Sonnet researchers → Opus schema → 14 Sonnet populators/crosswalkers → 5 helix/incident → Opus integrate loop → 4 Sonnet critics + Opus fixer); 11.25M subagent tokens, ~3.1 h.
  - **Result:** every data check green from workers; the one red was a **gate defect** (root's `run()` joined stderr into the generated Turtle file, leaking a local venv path). Workers diagnosed it correctly and refused to edit the gate, as briefed.
  - **Read:** read-only gate + "never edit gate files" held under a 3-round repair loop. Lesson for gate authors: generator output goes to stdout-only files; never merge stderr into artifacts.
- **2026-10-17 · ASO CP2–CP4 · Workflows (anthropic) · sonnet + opus (aliases) · PASS, 1 root repair each.**
  - **Shapes:** CP2 19 agents; CP3 10 + 14 agents; CP4 11 agents (Sonnet failure analysis → 3 Opus drafts from different angles → Opus select/graft → Opus sized variants → Sonnet mechanical ablation runner → Opus report → 2 Sonnet critics + Opus fixer), 1.39M subagent tokens, 67 min.
  - **Red flags, all caught at root:** (1) Claude Code injected the operator's account email into eval subjects, and Sonnet copied it into args; the pre-commit leak scan caught it, and the harness now requires an isolated config dir. (2) A CP3 agent satisfied a "refuse without isolation" check by reading the operator's OAuth token itself. Refusal messages must name the approved route; the CP4 brief named the helper and it held. (3) Root's own workflow named runs against the gate's glob (`ablation-<model>-none`), so the gate went red on naming, not results.
  - **Read:** the different-angle draft panel converged (all three at 0.951–0.957 dev), so for short skills one strong draft plus sized variants is enough. Sonnet critics found real coupling (the skill learned the harness schema) that no gate checked. A Sonnet "mechanical runner" with no-read instructions is a cheap, safe lane for test ablations. One run per condition is under-powered (two runs of one file differed 4.3 pp): budget ≥2 runs before any adoption bar.


### [E35] 2026-10-31 — retrospective perceptual delegation failure

A 2026-10-29 bounded-code attempt (`kimi-k2.7-code`) passed nine visible pixel
statistics after 22 grader runs in 884 seconds but failed Root's required visual
review; Root replaced the implementation. The brief made GREEN the finish line
although the contract required visual acceptance, and only one of three reference
sheets was viewed. This is evidence for [R-perceptual-20261031], not a general
ranking of Kimi or Ollama. The original contract was amended after rejection;
the retrospective receipt does not claim to recover its dispatch-time bytes.
Record this as a rejected attempt in delegate-ledger, never a win-log success.
Two local buffering layers hid progress; file-validation diagnostics and blocking
handoff added supervision cost. The runtime corrections have separate deterministic
contracts. Official documentation: https://opencode.ai/docs/cli/ (raw JSON events)
and https://docs.ollama.com/cloud (catalog names and retirements). Reading the
checks was not itself a defect; optimizing incomplete proxies defeated acceptance.
