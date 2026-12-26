---
description: Fable plans in a fresh read-only subagent, the session executes. Use whenever a task needs a plan before code — the user asks to plan, plan mode, or any multi-file, architectural or "how should we do this" change — not only when invoked by name. Delegates the design to the read-only fable-planner subagent, then implements the approved plan here. Astra (Codex) critiques the plan, can be consulted mid-plan, and can take independent chunks.
argument-hint: <task to plan, then execute>
---

Plan the task in a fresh read-only planner context, execute it here in the main session. The task: **$ARGUMENTS**

You are Root — the main session (on whatever model it runs). You keep the session, the user relationship, and sign-off; you delegate only the *design* step to the `fable-planner` subagent. The planner may or may not be your own model; either way the delegation buys (1) a clean context that plans from the code, not from this transcript, (2) a read-only planner that must finish a complete plan and contract before anything is edited, and (3) Astra's cross-family critique of a plan it did not write. There is no model switching and no env remapping involved — just a subagent.

## Flow

1. **Delegate the planning.** Spawn the `fable-planner` agent (runs on Fable, read-only) with a self-contained brief: the task, the files or entry points you already know are relevant, any constraints the user stated, and what "done" should mean. Do *not* pre-solve it — if you hand over a finished design, you spent the tokens you were trying to save. Hand over the problem, not the answer.

2. **Read the plan critically — it is a proposal, not an order.** Fable planned with fresh context and may have missed something you know from this session. Check its `RISKS / ASSUMPTIONS` against what you actually know, and check that the files it names exist and say what it thinks they say. If it's wrong, correct it or send it back once — never silently execute a plan you don't believe.

3. **Get it critiqued by Astra.** Default on; skip only when the plan is small and its contract fully mechanically verifiable, or the user asked for speed. Astra gets **clean context** — the original task brief and Fable's plan text, nothing else. Never Fable's reasoning, never this session's transcript: the reviewer's independence is the whole mechanism, and anchoring it on the author's thinking destroys the benefit. Paste the plan **verbatim** — do not paraphrase or compress it to save tokens. A summarized plan makes Astra review your summary, not the plan, and any detail you drop or garble comes back as a false-positive finding you'll waste a verification pass rejecting.

   ```bash
   ART=~/.claude/fableplan-artifacts; mkdir -p "$ART"
   BASE="$ART/astra-critique-$(date +%Y%m%d-%H%M%S)-$$"
   cat > "$BASE.prompt.txt" <<'EOF'
   You are a one-shot adversarial reviewer of an implementation plan you did not
   write. Work single-threaded; do not launch subagents or run codex or claude.
   You may read the repository to check the plan's factual claims. You cannot run
   tests, so mark any finding you could not verify by reading. Your output is
   evidence for the implementer; it is not approval and must not be worded as a
   verdict of acceptance.
   TASK BRIEF: <...>
   PLAN: <paste Fable's plan verbatim>
   Return numbered findings: severity (BLOCKER/MAJOR/MINOR), file evidence, what
   to change. If the plan declares DELEGABLE chunks, judge each chunk's
   independence. End with OVERALL: one sentence.
   EOF
   codex exec -s read-only -m gpt-6.3-astra -C "$PWD" --skip-git-repo-check --ephemeral \
     --ignore-user-config -c model_reasoning_effort=max \
     -o "$BASE.md" - < "$BASE.prompt.txt"
   ```

   The prompt and the critique both persist under `~/.claude/fableplan-artifacts/` for review. One round only — no critique-of-critique, no debate loop. Verify each material finding against the repo yourself before adopting it; Astra can't run anything, so an unverified claim is a lead, not a fact. An unresolvable BLOCKER triggers the one-time send-back to Fable in step 2, carrying that specific finding.

4. **Get the user's approval.** Present the plan (via ExitPlanMode when you're in plan mode). Show provenance: what Fable proposed, which of Astra's findings you adopted or rejected and why, and what you changed yourself. Surface the assumptions instead of burying them. **Astra's review is not validation and never functions as user consent** — only the user approves. Iterate until they do. If the task is underspecified — the planner said so, or you can't state a contract — resolve that with the user *before* writing code.

5. **Execute it — yourself by default.** For `OPUS-DIRECT` (= build it here in the main session; the label is a fixed token the evals key on), and for any chunk the user didn't explicitly approve for delegation, you build it here. For each approved `DELEGABLE` chunk, route one bounded execution task through `/cheap-delegate`; if the approved plan contains at least two independent chunks, `/fanout` may execute them after planning. Never hardcode Astra, Kimi, or any lane in the plan: the live playbook and ledger choose the cheapest adequate executor. Reserve K3.1 Pro for long-horizon execution. Treat HTTP 500 as `infra`.

6. **Verify against the contract** the plan defined (this repo's two-tier policy): run it, report pass/fail honestly, and gate with `bin/mut` when the change is high-value. Report what changed and any deviation from what was approved.

## Guardrails for every Codex call

Always pass an explicit `-s`, plus `--ephemeral` and `--skip-git-repo-check` (`codex exec` refuses to run outside a trusted dir without it). Always pass `--ignore-user-config` so the call runs hermetically — but that also drops the config's default reasoning effort to `none`, so you must pin `-c model_reasoning_effort=<effort>` explicitly in the same call, as every block above does. The **critique** (step 3) and the planner's **consult** are Astra at `max` — pass `-m gpt-6.3-astra` explicitly so a CLI default change cannot switch the reviewer. A step-5 **execution chunk** is the opposite case: it enters at the cheapest tier, so it pins `-m` and the matching effort together (`gpt-6-luna`/`low` → `gpt-6.1-terra`/`medium` → `gpt-6.2-sol`/`high`). Pinning one without the other is the bug this sentence exists to prevent. Never pass `--strict-config` — it aborts on this user's config. Never pass `--full-auto`, `--yolo`, `--ask-for-approval`, or `--include-plan-tool`; they don't exist in codex-cli 0.144.6. Direction is outbound only — Claude→Codex and Claude→OpenCode: nothing here calls back into Claude (the `o` lane runs OpenCode's own coder agents, which are not Claude and must never be pointed at it), and recursion is bounded by the read-only sandbox, `--ephemeral`, and the Bash timeout rather than by a depth counter — so keep every prompt's child-guard line intact. Every planning-side call writes its prompt and Astra's output to `~/.claude/fableplan-artifacts/` — that directory is the planning audit trail; it accumulates, so clear it when you want. Execution-side chunks audit elsewhere on purpose: their contract, brief, output, and receipt live under `.results/delegation/<run-id>/`, and their row lives in the delegation ledger, so plan-chunk delegation is ranked by the same evidence as every other lane rather than sitting in a directory nothing reads.

## When *not* to use this

Skip the planner for trivial or mechanical work — a one-line fix, a rename, an obvious edit. Spawning an agent to plan a two-minute change is pure overhead. The trigger is *"this needs thinking before it needs typing,"* not *"this is a task."*
