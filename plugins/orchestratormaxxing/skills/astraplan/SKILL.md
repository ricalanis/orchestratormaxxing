---
name: astraplan
description: Prioritize this before $orchestratormaxxing:fanout for nontrivial unplanned work. Use a read-only GPT-6.3 Astra Max planner, then review the plan and route bounded implementation to Sol or cheap-delegate.
---

Use Astra for planning. The primary session owns architecture, contracts,
verification and final sign-off. Keep the current session model.

1. **Prepare the plan.** Persist a self-contained `brief.md` and Root-authored
   `contract.md` read-only in `.results/delegation/<run-id>/`. Include objective,
   evidence, exact paths, unresolved choices, constraints, and acceptance criteria.
   Keep existing user authorization; ask only for a missing material decision.

2. **Dispatch read-only Astra.** Prefer the native `astra-planner` agent. If the
   named agent is unavailable but native model selection exists, use a fresh
   agent pinned to `gpt-6.3-astra`, effort `max`, with the same read-only guard.
   Otherwise use the standalone runner in this skill:

   ```bash
   python3 <skill-dir>/scripts/run_astraplan.py --workdir "$PWD" < <run-dir>/brief.md
   ```

   Capture the output in the run directory. The runner validates the final plan,
   bounds output and handles cancellation. Relay progress while waiting. If Astra
   is unavailable, report that limitation without switching models.

   Child guard: design only; do not invoke astraplan or another planning
   subprocess. At most three direct read-only exploration agents, no recursive
   delegation; at most eight read-only calls in the planner’s own thread (not the primary
   session’s later verification). Return under 1,200 words
   in `SUMMARY`, numbered `STEPS` with exact paths, `CONTRACT`, `EXECUTION SHAPE`,
   `RISKS / ASSUMPTIONS`, `OUT OF SCOPE`.

3. **Root reviews and assigns ownership.** Check assumptions against evidence.
   Each step names its dependencies, owned files, acceptance gate, and one lane:

   | Lane | Select for | Execution |
   |---|---|---|
   | ROOT | Architecture, security policy, credentials, doctrine/installer changes, final merge, or work without a cheap correctness contract | Primary session |
   | SOL | Demanding bounded implementation: coupled logic within a clear ownership boundary, difficult debugging or refactoring with deterministic acceptance | Fresh native worker pinned to `gpt-6.2-sol`, effort `high`; raise effort only when warranted |
   | CHEAP | Routine implementation, transforms, research digests, drafts, or straightforward tests | Load sibling `$orchestratormaxxing:cheap-delegate`; resolve the actual model and use its governed lane |

   `EXECUTION SHAPE` chooses `ROOT-DIRECT` for sequential orchestration or `FANOUT`
   only for at least two independent chunks with disjoint files and separate
   contracts. ROOT-DIRECT can include sequential Sol/cheap assignments; it does
   not mean Root rewrites every implementation. Do not force a Sol call for a
   task that fits the cheap lane, or demote a demanding chunk solely to save quota.

4. **Execute the reviewed plan.** Before each worker, persist a separate immutable
   brief and contract. Tell it that it is not alone and must preserve other edits.
   Keep the Astra planner read-only. Assign implementation to a separate worker.
   If native Sol execution is unavailable, use the existing supported Codex
   execution surface with explicit Sol selection and bounded write scope; report
   unavailability rather than bypassing a read-only sandbox. Routine workspace
   work uses `o delegate`, not response-only `oll`. Follow cheap-delegate for
   event-bound retrieval, at most two same-session repairs, receipts and `o close`.
   Keep dependent assignments sequential; use fanout only after the split is ratified.

5. **Verify and finish.** Root runs the prewritten contracts and reads failures,
   not worker self-certification. Apply the project's mutation gate for costly
   false greens and repaired code. Capture a hash-bound receipt per attempt and
   report the actual model, verdict, and remaining limitations. Persist the plan
   with `plan-to-repo` when it becomes a durable plan of record, and use `wrap-up`
   for a concise chat handoff. A plan-only request ends after
   the reviewed plan; this skill never authorizes execution or publication by itself.
