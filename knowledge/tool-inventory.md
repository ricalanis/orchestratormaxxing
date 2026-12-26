# Tool inventory — the doc-inventory policy (lq-1f8b2552)

Policy, decided 2026-08-14: **CLAUDE.md's "Tools in this repo" and README's table
are explicitly curated, not exhaustive.** They carry the tools an orchestrator
session must know about to route work. This file is the exhaustive complement:
every `bin/` executable *deliberately left out* of the curated surfaces gets one
line here, so nothing ships undocumented.

`bin/harness-verify` enforces the pair deterministically:
- a `bin/` executable absent from **both** CLAUDE.md and this manifest is
  undocumented drift → **error**;
- a line here naming a tool that no longer ships is manifest rot → **error**;
- a tool present in both graduated into CLAUDE.md without leaving this file →
  **warn** (delete its line here).

Entry format is load-bearing (the verifier parses it): one bullet per tool,
`` - `name` — description ``.

Uncurated tools (support/glue — invoked by hooks, launchers, or other tools,
not routed directly by an orchestrator session):

- `postmortem-mine` — deterministic miner of repeated fixes: ranked clusters (three or more occurrences on two or more days) from git history, the flaw queue, the delegation ledger and any session directory passed with `--transcripts`; `holdout --cutoff <date>` tests the ranking against later history. Standard library only, no model or network call; output carries signatures, counts and references, never message text. Contract `tests/postmortem-miner/run.sh`, which also starts `tests/contract-registration` and `tests/installer-sources`.
- `sprint-topics` — manage dashboard sprint topics from the command line.
- `agent-tab-status` — sets the Warp-visible tmux window title for Claude/Codex/OpenCode lifecycle state; called by hooks (and the OpenCode orchestratormaxxing-notify plugin) with the current `TMUX_PANE`.
- `browser-mcp-contract` — one-command deterministic verify of the browser MCP stack (install checks + live CDP phase).
- `context-tax` - deterministic context-surface inventory and budgets; tokens are an estimate (chars/4), not tokenizer output.
- `tool-use-eval` - sourced tool-name and argument-key regression eval, with live inventory, preregistration and an offline grader selftest.
- `chrome-debug` — ONE entry point for the account-integrated CDP Chrome (port 18800); shared human+agent profile.
- `codex-session-start` — bounds Codex's governed-memory, harness-health, changelog, and WIP startup context to 16 KiB while keeping the watcher non-blocking.
- `codex-stop-hook` — fail-open Codex Stop hook emitting exactly one JSON object on stdout.
- `opencode-browser-mcp` — MCP stdio server exposing Chrome CDP actions (navigate/click/type/extract/screenshot/eval) to OpenCode agents.
- `opencode-compat` — version-aware OpenCode launcher for occ/o; preserves v1 arguments and validates v2 completion against the standalone session export before emitting the lifecycle finish event.
- `orchestration-practice` — deterministic matcher and preflight receipt generator for the shared Orchestra-of-One practice catalog.
- `slop-check` — checks changed Python lines against pinned rules for the no-slop skill.
- `tlc-check` — runs the pinned TLC model checker for the model-check skill.
- `tmux-guard` — PATH shim that forwards normal tmux commands and refuses server-wide `kill-server` so one diagnostic cannot terminate every shared agent session.
- `warp-agent-event` — emits one privacy-minimal Warp CLI-agent lifecycle event through tmux.
- `attention-budget` — opt-in interruption policy behind `agent-done-notify`: a pure decide() sends now, holds for a digest, or drops a duplicate; off unless `ORCHESTRATORMAXXING_ATTENTION_POLICY` names a private policy file.
- `capacity` — reads the fleet's live session/agent capacity signals for the dashboard and hooks; fleet identity arrives via fleet.env (ORCHESTRATORMAXXING_SERVER_SSH), standalone machines degrade to local-only.
- `memory-bridge-hermes.sh` — SessionStart glue that loads the shared governed memory brief into Hermes-launched sessions; a thin wrapper over memoryctl.
- `model-catalog` — reads the usage class, real context window and modalities the provider publishes for every live Ollama Cloud model into `knowledge/model-catalog.json`, so selection stops running on prose. An unknown fact stays UNKNOWN — the family-prefix guess it replaced had 13 of 20 windows wrong, including the default worker at a fifth of its real size.
- `model-priors` — compares every model id the harness PINS (skills, commands, agents, tools, `bin/oll` roster) with the providers' own cached live lists (Ollama catalog, Codex model cache) and prints `retired`/`superseded` rows with the replacement; zero LLM tokens, zero network on `check`, `refresh --if-stale` re-fetches only when the cache is older than 7 days. Unreadable or stale sources exit 2, never 0. Driven by `/model-refresh`; `harness-verify` warns on drift.
- `coding-mini-bench` compares coding models on historical bug fixes in disposable checkouts. Its `selftest` checks diff parsing offline. The full benchmark needs the original commits.
- `model-bench` — compares candidate workers on stability, intelligence and speed with `reasoning_effort` pinned, because an unpinned run measures the token cap rather than the model. Reports decode SPREAD beside the median (a model varying 7x is not 'fast on median', it is unschedulable) and records a budget-exhausted empty answer as its own outcome, distinct from a wrong one.
- `model-eval` — pre-registered, paired model-routing eval: the spec is hashed before the first call and there is no exclusion flag, hand-written golden answers must clear the frozen contracts or the run aborts before spending a call, N *distinct* instances replace N reps, and Clopper-Pearson CIs plus exact McNemar decide the verdict — with overlapping CIs returning KEEP INCUMBENT, because a larger point estimate is not a win.

