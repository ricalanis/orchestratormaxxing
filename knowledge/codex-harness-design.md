# Codex harness adapter — design and rollout

Date: 2026-07-14

## Decision

Make Codex a first-class host over the existing orchestratormaxxing core. Do not fork the harness into "Claude logic" and "Codex logic." The durable queues, Ollama bridges, session persistence, memory auditor, mutation runner, verifier, and scheduler remain shared. Only host integration lives in adapters.

```
                    primary frontier host
                 Claude Code       Codex
                      │               │
          .claude commands/agents   plugin skills/hooks
                      │             .codex agents/config
                      └───────┬───────┘
                              │
         contracts + bin/ tools + knowledge/ + queues
                              │
             Ollama / cross-provider workers
                              │
        deterministic tests · mut · harness-verify
```

This preserves the actual doctrine: the frontier host decides what to delegate, authors the contract, reads deterministic results, and owns the merge. The worker provider is an implementation detail.

## Practices to carry into Codex

### 1. Keep one root decision-maker

Default single-agent. Fan out only independent, acceptance-gated chunks. Codex native subagents are valuable for read-heavy exploration, parallel tests, and roles that benefit from visible agent threads. They are not the default wrapper around `oll`: spending a Codex subagent just to launch an Ollama process defeats the quota-saving design.

Codex routes nontrivial unplanned work through `$orchestratormaxxing:astraplan` first. Root Codex reviews the Astra Max plan and acceptance contract, then invokes `$orchestratormaxxing:fanout` only when the accepted execution shape contains genuinely independent implementation chunks. File count alone never justifies fanout; trivial, already-approved, and tightly coupled execution stays in root Codex.

The `$orchestratormaxxing:fanout` skill therefore operates after required planning and prefers bounded parallel `oll` calls. The optional `ollama-worker` custom agent exists for manual delegation and visible per-agent inspection.

### 2. Spec before dispatch

The root Codex thread writes the acceptance contract before any worker call. Code uses deterministic assertions/tests; analysis uses a boolean evidence checklist. A chunk without a cheap contract is kept in Codex. Repair gets at most two rounds with only the failure diff returned to the same worker; repaired code must pass mutation testing.

### 3. Preserve critic independence

When Codex is the orchestrator, `provider-ask openai` is not an independent critic—it is another Codex-family process. Prefer Ollama, xAI, or Claude/Fable depending on the artifact. Cross-family agreement is corroboration, never a replacement for deterministic gates.

The Codex `$orchestratormaxxing:self-improve` contract resolves an ambiguity in the Claude command: it requires exactly two different-family critics for surviving changes.

### 4. Use native Codex customization surfaces

- `AGENTS.md`: durable repo doctrine. This repo keeps `AGENTS.md → CLAUDE.md` for shared history and raises `project_doc_max_bytes` to 64 KiB so the global + project chain is not truncated.
- `.codex/config.toml`: repo-local multi-agent bounds and hook feature enablement; it deliberately does not pin model/provider/auth.
- `.codex/agents/*.toml` contains `ollama-worker`, `astra-planner` and `product-manager`. The planner uses `gpt-6.3-astra` with `max` reasoning in a read-only sandbox.
- `plugins/orchestratormaxxing/skills/*` contains the namespaced workflows, including `$orchestratormaxxing:astraplan` and `$orchestratormaxxing:wrap-up`.
- `plugins/orchestratormaxxing/hooks/hooks.json` handles the queue watcher, guard, recovery and lifecycle notifications.
- `.agents/plugins/marketplace.json`: version-controlled local distribution. `install.sh` registers and installs it without replacing unrelated Codex config or auth.

Official Codex behavior informing these choices: [custom agents](https://learn.chatgpt.com/docs/agent-configuration/subagents), [skills](https://learn.chatgpt.com/docs/build-skills), [hooks](https://learn.chatgpt.com/docs/hooks), and [AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md).

Non-managed plugin hooks require one-time review in `/hooks`. The trusted `g` launcher and explicit
autonomous runner use Codex's automation-only `--dangerously-bypass-hook-trust` flag; a direct
Codex CLI/app thread stays on the normal review boundary.

### 5. Keep autonomous Codex opt-in until observed

`harness-agent-run` makes the scheduled runner host-neutral, but the default remains Claude. Set `HARNESS_HOST=codex` only after manual `$orchestratormaxxing:self-improve` rounds have produced a green evidence trail. Codex receives an external wall-clock bound; the skill itself bounds provider calls and stops load-bearing changes at `PROPOSED`.

Rollout sequence:

1. Manual `$orchestratormaxxing:fanout`, `$orchestratormaxxing:ideas`, `$orchestratormaxxing:wrap-up`.
2. Manual `$orchestratormaxxing:self-improve` against a synthetic or low-risk queue item.
3. Hook review/trust and SessionStart/Stop observation.
4. `LOOP_DRY=1 HARNESS_HOST=codex`.
5. `LOOP_SYNC=0 HARNESS_HOST=codex` for one local round.
6. Only then allow the existing cross-machine claim/sync wrapper to run Codex.

Never arm separate Claude and Codex timers against the same queue. One scheduler selects one host.

### 6. Code as memory

Reconstruct context from source, tests, configuration, Git history and brief
project instructions. Do not create or load session notes automatically.
Provider memories remain independent. Optional CLI handoffs use external storage.

### 7. Make tmux semantics exact

`g` mirrors the lifecycle of `c` with Codex-native commands:

- `g [name]` creates a fresh auto-numbered `codex-*` interactive TUI.
- `g [name] -A|--attach` attaches the exact base session.
- `g --prompt` runs `codex exec --json` without tmux.
- `g [name] --headless --prompt` writes JSONL under `/tmp`.
- `g ls` lists/attaches; no `gs` alias because Ghostscript owns it.
- Unknown Codex flags retain argument boundaries. `-a` remains Codex approval policy, not attach.
- Only `PATH` and an explicit `CODEX_HOME` cross into new tmux sessions; credentials are not bulk-copied.

`tmux-send` uses exact session targets and literal text insertion, then checks Claude/Codex execution markers.

## Deterministic acceptance contract

The port is ready when:

1. `bin/harness-verify` is green and checks both host adapters.
2. Every Codex agent TOML parses and contains `name`, `description`, `developer_instructions`.
3. The plugin validator and each skill validator are green.
4. The Codex plugin appears installed and its hooks are available for review/trust.
5. `g` sources under bash (and zsh where installed), creates exact auto-numbered sessions, forwards native flags, and refuses headless mode without a prompt.
6. `tmux-send` test fixtures recognize both Claude and Codex working/idle states.
7. `install.sh` is idempotent and preserves existing `~/.codex/config.toml` and auth.
8. `bootstrap.sh` never removes Codex and installs gstack's Codex host.
9. `harness-agent-run` defaults to Claude, rejects unknown hosts, and exposes Codex only through explicit `HARNESS_HOST=codex`.
10. The user-owned dirty state that predated this port remains untouched.

## Deferred deliberately

- Cross-machine synchronization of personal notes is outside the harness.
- Dashboard transcript ingestion/revive for Codex sessions. Named `codex-*` panes are tmux-accessible now; first-class dashboard history is a separate cross-layer change.
- Changing the current frontier model. User-level Codex configuration remains authoritative.
- Rewriting the entire Claude-oriented doctrine into a new neutral file. The adapter section provides correct precedence with much less migration risk; a later documentation-only pass can rename the historical host cleanly.
