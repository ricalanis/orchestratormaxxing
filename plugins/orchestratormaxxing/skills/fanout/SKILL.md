---
name: fanout
description: Execute genuinely independent, acceptance-gated chunks with OpenCode Go or Ollama Cloud models in parallel, then verify and merge. Use only after planning is complete or clearly unnecessary. For nontrivial unplanned Codex work, prioritize $orchestratormaxxing:astraplan first; do not use fanout for coupled work or when correctness cannot be cheaply specified.
---

Before managed dispatch on an active cohort, prepare a Root-owned scorecard and
export `DELEGATE_RUN_DIR`; finalize every outcome. Repairs/escalations retain one
task ID across production planning and build; isolated planning requests are internal. Follow the playbook’s
`Prospective efficiency scorecards` procedure.

You are the primary Codex orchestrator. Keep requirements, contracts, verification, and final merge in the root thread; delegate only bounded work.

1. Confirm the work is already planned or clearly needs no design. If it is nontrivial and unplanned, stop decomposition and invoke `$orchestratormaxxing:astraplan` in the root thread; resume fanout only if the reviewed plan identifies genuinely independent implementation chunks.
2. Decompose the accepted execution plan only when it has at least two chunks that share no mutable state and need no mid-flight handoff. Fanout runs after planning; default to one agent when the split is artificial.
3. Before dispatch, author an acceptance contract **and a self-contained context brief** for every chunk. Contract: deterministic tests/assertions for code, a boolean evidence checklist for non-testable output. Brief (BMAD story-file rule): the exact file excerpts, interface shapes, constraints, and decisions already made, baked into the dispatch so the worker never re-derives context. If you cannot state the contract or write the brief cheaply, refine the task once or keep it in the root Codex thread — a chunk whose brief is expensive depends on shared context and must not be dispatched.
4. Use `opencode-go/muse-ember-1.1` for `volume` and its `general` alias. Use `deepseek-v4.1-flash:1214` for `reasoning`, `bounded-code`, `long-context` and `long-horizon`. Response-only chunks use direct parallel `oll` processes. Workspace reads/edits, commands/tests, or persistent artifacts use one independent `o delegate <run-id> --profile volume|reasoning|bounded-code|long-horizon|long-context|general --run-dir .results/delegation/<run-id> --json` session per chunk (`o-ubuntu delegate` remotely); run `o close <session>` on success, failure, or escalation. Never select legacy generations.
5. For code prompts, ask the worker for a minimal self-test, but never treat worker-authored tests as authoritative.
6. Verify without redoing the work:
   - Tier 1a: run the root-authored contract and read pass/fail plus failure diffs.
   - Tier 1b: for risky/high-value/new-worker chunks run `bin/mut --src <file> --test "<contract>" --scope changed`; accept only when residual survivors are equivalent or the contract is tightened to kill real holes.
   - Tier 2: scan against the prewritten checklist, or use a different-family critic framed as external work to refute.
7. On a deterministic failure, return only the failure diff to the same worker for at most two repairs. Any repaired code chunk must pass Tier 1b. Escalate early if the diff is not shrinking.
8. Reconcile only verified outputs and make the final decision in the root thread.

Report the models used, which contracts ran, pass/fail, and any mutation score. Agreement between LLMs is corroboration, never proof.


Acceptance before cost [R-perceptual-20261031]: artistic/perceptual likeness and
subjective acceptance stay with Root. Delegate only contract-checkable mechanical
pieces. Require input-fidelity checks, Root-owned challenge scenes unused during
tuning, every named reference viewed before writing, and an explicit comparison
with remaining differences. A visible-test GREEN is necessary, never acceptance.
Code introduced only to move a grader metric is a failure; disclose it and stop.
Briefs cap internal grader attempts at 3 and stop on nonshrinking failures.
Use `o handoff SESSION --no-wait --json` to observe pending work without blocking.
Write pass/fail/infra receipts before close; rejected runs never enter win-log.
