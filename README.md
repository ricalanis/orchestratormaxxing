# orchestratormaxxing

A verifier-gated orchestration harness for Claude Code, Codex, OpenCode, Zed and Warp. It is for developers who want a deterministic, self-improving setup that protects frontier-model tokens. The public project is a graduation of a private lab.

## Quick start — agent kickoff

Every step below has a deterministic check. An agent bootstrapping a new
machine should run the steps in order and **stop and report on any mismatch**
instead of improvising past it.

**0 — Prerequisites.** `git`, `python3` (3.12+), `node`, `tmux`, and at least
one host CLI (Claude Code, Codex, or OpenCode) on PATH.

**1 — Clone, keys, install.**

```bash
git clone https://github.com/ricalanis/orchestratormaxxing.git
cd orchestratormaxxing
export OLLAMA_API_KEY=…        # required for DeepSeek on Ollama Cloud
export XAI_API_KEY=…           # optional (xsearch)
./bootstrap.sh
./install.sh
```

Check: `install.sh` ends without errors and `~/.local/bin/oll` exists.

**2 — Self-verify.**

```bash
harness-verify
```

Expect **0 errors** on a standalone installation. The verifier reports
fleet-only checks as skipped.

**3 — Hermes dashboard.**

The dashboard extends an existing Hermes board with project and sprint
support. Before starting it, check that the database already has the
`tasks`, `projects`, `sprints` and `task_sprints` tables. A new Hermes
board alone lacks the project tables. The default path is
`~/.hermes/kanban.db`. To use another board, set `HERMES_KANBAN_DB`
to its absolute path.

```bash
cd orchestrator
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m dashboard.api &
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3000/api/stats
```

Expect HTTP `200`. On first boot the dashboard runs its migrations on
the selected board. For a managed deployment use the shipped
`orchestrator/Dockerfile` or arm the unit templates in `orchestrator/deploy/`.

**4 — Cross-project MCP.** Register the stdio server on each host. Use the
orchestrator venv interpreter from step 3 — bare `python3` lacks fastapi and
the server dies at import (the host then sees zero tools). It finds the DB
via `$HERMES_KANBAN_DB` else `~/.hermes/kanban.db`. Claude Code example:

```bash
claude mcp add hermes-orchestrator -- "$PWD/orchestrator/.venv/bin/python" "$PWD/orchestrator/mcp_server.py"
```

Check: the host lists the `hermes-orchestrator` tools (kanban, CRM, briefs,
sessions).

**5 — Tenant identity (optional).** A machine with no config is a
**standalone earth**: hooks exit silently, nothing touches the network. To
join a fleet or personalize, copy `deploy/fleet.env.example` to
`~/.config/orchestratormaxxing/fleet.env` and fill only the keys you use; personal
seeds (OKR catalog, dashboard env) live under `~/.hermes/` and the service
environment — see `SETUP.md`. No key ever lands in the repo.

## What gets installed

| Host surface | What is installed |
|---|---|
| orchestratormaxxing bridges | `~/.local/bin` |
| Claude Code | hooks, agents, commands |
| Codex | plugin + agents |
| OpenCode | agents, commands, plugins, OpenCode Go and Ollama Cloud |
| Zed | `zed-setup` |
| Warp | `warp-model-pin`, rules paste source |
| tmux | `c`/`g`/`o`, `tmux.conf` |
| Optional external notes | `memoryctl` and `mem-audit` with `HARNESS_MEMORY_DIR` |
| Optional external handoff | `session-log` with `SESSION_LOG_DIR` |

## What it never touches

Nothing outside your home. No network calls from hooks without `fleet.env`. Keys are read only from OpenCode's auth store or env. Arming schedulers is opt-in.

## Topology: sun, earth, moons

- **sun** — the fleet server (a Linux box): hub of the fleet, runs the Hermes dashboard, the daily loop, fleet services. `ORCHESTRATORMAXXING_SERVER_*` in `fleet.env` names the sun.
- **earth** — the human's laptop client (macOS today): Warp, Zed, tmux `c`/`g`/`o` sessions, Claude Code, Codex, OpenCode. In fleet mode an earth reaches its sun over a private network; the public default is a **standalone earth** (no sun: no `fleet.env`, hooks silent, nothing reaches out).
- **moons** — containers orbiting the sun (Semantica, Open Design, Firecrawl…): fleet services, private half.

```
                         ┌─────────────────────────────┐
                         │   Claude Code (Opus)        │
                         │   orchestrate · verify ·    │
                         │   merge · sign off          │
                         └──────────┬──────────────────┘
              /fanout · /ideas · ollama-worker │ contracts authored BEFORE dispatch
                         ┌──────────┴──────────────────┐
                         │   Go and Ollama workers     │
                         │  deepseek-v4.1-flash:1214   │
                         │      Muse Ember 1.1         │
                         └──────────┬──────────────────┘
                  deterministic verification │ (never re-do the work to check it)
                         ┌──────────┴──────────────────┐
                         │  bin/mut · contract tests   │
                         │  bin/harness-verify · tests │
                         └─────────────────────────────┘
```

## Verification policy

Two tiers, applied so that Opus never re-derives a worker's output:

- **Tier 0 — spec-gate before dispatch.** If you can't state the acceptance contract for a chunk, it's underspecified (arXiv:2606.05920) → refine it or keep it in Opus.
- **Tier 1a — correctness.** Opus authors the tests (never the worker alone — a worker that writes its own tests can bake the same bug into both); a deterministic runner executes them; Opus reads pass/fail + diffs.
- **Tier 1b — contract adequacy (gated).** For high-value / risky / new-worker chunks, `bin/mut` checks whether the contract is *tight*: each surviving mutant is either a real hole (add one assertion, re-run) or an equivalent mutant (accept). Cost scales with the number of holes, not the size of the solution.
- **Tier 2 — non-testable work.** Boolean checklist scan with a token cap, or a second *different-model* critic framed as "another agent produced this — try to refute it."
- **On failure — bounded repair.** Feed the failure diff back to the same cheap worker for ≤2 rounds before escalating. A repaired chunk must clear Tier-1b before acceptance — the anti-gaming gate against workers overfitting a visible contract.

Workers earn trust over time from their mutation scores: a model that consistently leaves tight contracts with zero real survivors gets the light-check path.

## Code as memory

Start with the current code, tests, configuration and `git diff`. Use `git log -- <path>`
to reconstruct why something changed. Record important decisions in a test, a commit
message or short documentation near the code. `wrap-up` summarizes the handoff in chat.

Setup and session hooks no longer create or read `.agents/memory/`, `docs/WIP.md`,
`docs/changelog.md` or its archive. Existing notes in other projects are left alone.
To keep private notes on purpose, set `HARNESS_MEMORY_DIR` or `SESSION_LOG_DIR`
to an external directory for that project and invoke the corresponding CLI manually.
Start and stop hooks leave those notes alone too. Each host manages its own native memory.

## Self-improvement loop

`/self-improve` runs one governed round: **MINE** (internal: `harness-verify`; external: `harness-scan` over fresh arXiv/X) → attribute the flaw to an **ETCLOVG** layer (Execution / Tool / Context / Lifecycle / Observability / Verification / Governance, per HarnessFix arXiv:2606.06324) → **PROPOSE** 2–3 diverse candidate fixes via workers → **EVALUATE** with the deterministic verifier (a fix that reds `harness-verify` is not a fix) → **SELECT** via cross-model critics prompted to refute → **Opus sign-off** (human gate on doctrine) → **ARCHIVE** every round, accepted *and* rejected, to `knowledge/self-improve-log.md` (created by the loop's first round).

It's propose-evaluate-select (ADAS / Darwin-Gödel Machine), with the one substitution that makes it safe: selection is a verifier, never the harness's preference for its own rewrite.

## Research foundations

The doctrine isn't folklore — each rule traces to a verified paper (full notes in [`knowledge/`](knowledge/)):

| Finding | Source | What it changed here |
|---|---|---|
| Static multi-agent usually loses to one good agent; only dynamic decomposition wins | arXiv:2606.05670 | Default single-agent; `/fanout` only on truly independent chunks |
| Self-correction is driven by role labels, not reasoning (+23–93pp when errors look external) | arXiv:2606.05976 | Critics are always different models, framed as external reviewers |
| Harness flaws decompose into ETCLOVG layers; fixing them beats blaming the model | arXiv:2606.06324 | Failure attribution + `harness-verify` lint |
| Big tool menus reduce reliability; minimal frontier ≈ 90% fewer tokens at equal success | arXiv:2606.06284 | Minimal tool/skill frontier per worker |
| Agents charge ahead on underspecified intent (best model 52% after 3 rounds) | arXiv:2606.05920 | Tier-0 spec-gate + bounded repair loop |
| Bitemporal typed-operator algebra for memory contradictions | arXiv:2606.06240 | Supersede protocol with named resolution operators |
| Agents over-surface sensitive memory +51–83% | arXiv:2606.06055 | Credentials never stored; PII least-disclosure |
| Self-referential harness optimization needs a non-self-preference guard | arXiv:2606.05922 | `harness-verify` as the deterministic selector |

## Fleet mode (private half)

These tools ship only from the private installer and are not part of this public projection: `folder-sync`, `gpu-agent`, `gpu-desktop`, `harness-remote`, `project-new`, `semantica`, `firecrawl`, `opendesign`, `drive`, `design-eval`, `worker-path-bench`, `transcription-fix`, and the proposal toolchain. The maintainer's graduation workflow (`/graduate`) is also private; `bin/core-export` itself ships so you can run your own projection.

## Graduation

This repo is produced by `bin/core-export` from a private source of truth. Direct edits are overwritten by the next graduation. Contributions go through PRs that the maintainer absorbs with `core-export --absorb-pr <n>`. See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). Licensed MIT.

## Tools

Tools are dependency-free (Python stdlib or plain bash), read-only where they audit, and installed globally as bare commands by `./install.sh`. The curated set below is what an orchestrator session routes work with; the exhaustive complement lives in `knowledge/tool-inventory.md`.

| Tool | What it does |
|---|---|
| `bin/oll` | One-shot worker. `oll` uses Muse Ember 1.1 on OpenCode Go. `oll --reasoning` uses DeepSeek Flash 1214 on Ollama Cloud. |
| `bin/oll-council` | Same prompt to several *diverse* frontier models in parallel (Zhipu / DeepSeek / Moonshot / Alibaba / MiniMax / Mistral) — for design decisions and getting unstuck. |
| `bin/oll-sync` | Sync OpenCode's `ollama-cloud` model list with the live catalog (adds new, prunes dead, preserves curated names). |
| `bin/ticket-route` | Proposal-only "Purrly-lite" router: rejects missing ACs, permits fan-out only for disjoint independent chunks, and activates review from explicit risk/domain signals. |
| `bin/mut` | **Tier-1b mutation gate** — "who tests the tests?". Deterministically mutates a source file's AST, runs your contract against each mutant, reports only the *survivors* (mutations the contract failed to catch). |
| `bin/mem-audit` | Check explicit external notes for stale entries and conflicting facts. |
| `bin/memoryctl` | Manage optional external notes with atomic writes. |
| `bin/harness-sync` | Safe Linux/macOS fetch + fast-forward setup. Refuses dirty, ahead, or diverged trees; never resets or auto-stashes. |
| `bin/harness-verify` | **The regression guard** for the self-improvement loop: every tool parses and is executable, every tool/command is wired into `install.sh` (deploy coverage), `CLAUDE.md` keeps its load-bearing doctrine sections, clean sessions and `mut` are tested. Exit 1 = regression. |
| `bin/harness-scan` | External-research intake for `/self-improve`: pulls last-N-day arXiv harness/agent-design papers (and `--x` for X/web), tagged by pillar. |
| `bin/warp-ollama` | Prints the paste-ready config to point **Warp's agent** at Ollama Cloud (Settings → "inference endpoint") — Base URL + key (read from the OpenCode auth store) + the same heavy models. |
| `bin/warp-agent-recovery` | Restores each Warp terminal's exact `c`/`g` tmux session after a full Warp quit/crash; if tmux died, resumes the exact Claude/Codex session ID through the same `c`/`g` launcher. |
| `bin/cogload` | **Silent cognitive-load / stress / performance collector.** Per-minute aggregates of key *classes* (backspace/enter/nav/…, never identity), inter-keystroke timing, app-class switching and concurrent agent sessions. |
| `bin/core-export` | **The graduation tool.** Allowlist projection of a *committed* tree per `deploy/graduation.manifest` (include/exclude/strip/block/remote): tenant blocks stripped, literal + gitleaks gate on the exact published bytes, atomic tree, mirror push to the sibling public project. |
| `bin/tmux-send` | Deterministic tmux sender with execution validation — resolved pane ids, C-m submit, retries; never bare `send-keys`. |
| `bin/xsearch` | xAI/Grok web + X search via the Agent Tools API. |

## Claude commands and Codex skills

| | |
|---|---|
| `/fanout <task>` | Decompose → spec-gate each chunk → one `ollama-worker` per chunk in parallel → verify (two-tier) + merge. |
| `/ideas <problem>` | Boot several *different* models on the same problem, then Opus synthesizes — consensus core, genuine alternatives, recommendation. |
| `/self-improve [focus]` | One governed round of harness self-improvement (see below). |
| `ollama-worker` (subagent) | A cheap dispatcher (Haiku) that hands a single well-scoped task to a worker model via `oll` and returns the output verbatim. |

Codex plans with `$orchestratormaxxing:astraplan` on GPT-6.3 Astra Max. Claude plans with `/fableplan`. OpenCode runs approved tasks. Codex also exposes `$orchestratormaxxing:fanout`, `$orchestratormaxxing:ideas`, `$orchestratormaxxing:self-improve` and `$orchestratormaxxing:wrap-up`.

### Worker models — heavy frontier only

Use `opencode-go/muse-ember-1.1` for `volume` and its `general` alias. Use `deepseek-v4.1-flash:1214` for `reasoning`, `bounded-code`, `long-context` and `long-horizon`. Sign in to OpenCode Go for volume work. [OpenCode documents 30 days of retention for Ember](https://opencode.ai/docs/console/go/#privacy). Inspect the resolved route with `oll --route-profile volume --json`. Role limits live in `bin/oll`.

## Install

**Port to a new machine:** follow [`SETUP.md`](SETUP.md). On an existing clean checkout, `bin/harness-sync setup` safely fast-forwards and installs the harness without connecting memory stores.

**Deploy the harness globally** (Claude Code, Codex, and OpenCode):

```bash
./install.sh
```

This copies bridges to `~/.local/bin`, Claude agents/commands to `~/.claude`, Codex agents to `~/.codex/agents`, registers the repo's Codex plugin marketplace, installs plugin skills/hooks, deploys exact Warp recovery plus the `c` and `g` tmux helpers, and merges compact global doctrine pointers without replacing auth or unrelated settings. The repo is the source of truth — re-run `./install.sh` after editing here.

Keys: the Ollama key lives in OpenCode's auth store (`~/.local/share/opencode/auth.json`) — no secret in any script; the xAI key lives in `.env` (gitignored).

## Repo layout

```
CLAUDE.md          # the doctrine — orchestrator pattern, verification policy, code as memory
SETUP.md           # port the harness to a new machine
bootstrap.sh       # scripted version of SETUP.md
install.sh         # deploy the harness globally (idempotent)
bin/               # workers · verification · memoryctl · harness-sync · core-export
.claude/
  agents/ollama-worker.md          # the cheap dispatcher subagent
  commands/{fanout,ideas,self-improve}.md
.codex/
  config.toml                      # repo-local limits; no model/auth pin
  agents/*.toml                    # Codex role adapters
plugins/orchestratormaxxing/             # Codex skills + lifecycle hooks
knowledge/         # research notes, protocol specs, self-improve log, transcripts
```

---

*The name is the method: take Claude Code, and max it out.*
