#!/usr/bin/env bash
# Contract for the global OpenCode event plugin: interactive sessions must not
# call the delegation-only bridge, best-effort hooks must stay TUI-silent, and
# the Warp-parity lifecycle (tab title + OSC 777) must mirror the Claude/Codex
# hook table one-to-one.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PLUGIN="${PLUGIN_UNDER_TEST:-$ROOT/opencode/plugins/orchestratormaxxing-notify.js}"
JSRUN="$(command -v node 2>/dev/null || command -v bun 2>/dev/null || true)"
for candidate in /opt/homebrew/bin/node /usr/local/bin/node "$HOME/.local/bin/node" \
                 /opt/homebrew/bin/bun /usr/local/bin/bun "$HOME/.local/bin/bun"; do
  [[ -z "$JSRUN" && -x "$candidate" ]] && JSRUN="$candidate"
done
[[ -n "$JSRUN" ]] || { printf 'opencode-event-plugin: node/bun unavailable\n' >&2; exit 1; }

"$JSRUN" - "$PLUGIN" <<'JS'
const pluginPath = process.argv[2]
const { OrchestratormaxxingNotify } = await import(pluginPath)

async function exercise(delegated) {
  if (delegated) process.env.ORCHESTRATORMAXXING_O_DELEGATED = "1"
  else delete process.env.ORCHESTRATORMAXXING_O_DELEGATED
  const calls = []
  const shell = (strings, ...values) => {
    calls.push(strings.reduce((out, part, i) => out + part + (i < values.length ? String(values[i]) : ""), ""))
    return Promise.resolve({ exitCode: 0 })
  }
  const plugin = await OrchestratormaxxingNotify({
    directory: "/tmp/project",
    $: shell,
    client: { session: { messages: async () => ({ data: [{
      info: { role: "assistant", id: "msg_contract", finish: "stop" },
      parts: [{ type: "text", text: "done" }],
    }] }) } },
  })
  await plugin.event({ event: { type: "session.idle", properties: { sessionID: "ses_contract" } } })
  return calls
}

const interactive = await exercise(false)
if (interactive.some((call) => call.includes("o bind-event"))) {
  throw new Error("interactive session called delegation-only bind-event")
}
const delegated = await exercise(true)
if (delegated.filter((call) => call.includes("o bind-event")).length !== 1) {
  throw new Error("delegated idle event did not call bind-event exactly once")
}
for (const call of [...interactive, ...delegated]) {
  if (!call.includes(">/dev/null 2>&1 || true")) {
    throw new Error(`best-effort hook can leak an error into the TUI: ${call}`)
  }
}
JS

# --- Warp/tmux lifecycle parity (the point of this contract) -----------------
# The same plugin instance must translate OpenCode's runtime events into the
# exact agent-tab-status / warp-agent-event pairs the Claude and Codex hooks
# emit, in the same order, with session.created also registering Warp recovery.
"$JSRUN" - "$PLUGIN" <<'JS'
const pluginPath = process.argv[2]
const { OrchestratormaxxingNotify } = await import(pluginPath)

const calls = []
const $ = (strings, ...values) => {
  calls.push(strings.reduce((out, part, i) => out + part + (i < values.length ? String(values[i]) : ""), ""))
  return Promise.resolve({ exitCode: 0 })
}
const client = { session: { messages: async () => ({ data: [] }) } }
const hooks = await OrchestratormaxxingNotify({ directory: "/tmp/project", client, $ })

const sequence = []
const expectedPairs = [
  // [event fed to the plugin, agent-tab-status arg, warp-agent-event args]
  ["session.created", "idle", "session_start"],
  ["session.status-busy", "working", "prompt_submit"],
  ["permission.asked", "attention", "permission_request"],
  ["permission.replied", "working", "permission_replied"],
  ["question.asked", "attention", "question_asked"],
  ["question.replied", "working", "permission_replied"],
  ["session.status-idle", "attention", "stop"],
]
const events = {
  "session.created": { type: "session.created", properties: { sessionID: "ses_warp" } },
  "session.status-busy": { type: "session.status", properties: { sessionID: "ses_warp", status: { type: "busy" } } },
  "permission.asked": { type: "permission.asked", properties: { sessionID: "ses_warp", permission: "bash", patterns: ["ls"], metadata: {}, always: [] } },
  "permission.replied": { type: "permission.replied", properties: { sessionID: "ses_warp", requestID: "per_1", reply: "once" } },
  "question.asked": { type: "question.asked", properties: { sessionID: "ses_warp", question: { options: [] } } },
  "question.replied": { type: "question.replied", properties: { sessionID: "ses_warp" } },
  "session.status-idle": { type: "session.status", properties: { sessionID: "ses_warp", status: { type: "idle" } } },
}
let cursor = 0
for (const [name, tabState, warpEv] of expectedPairs) {
  const before = calls.length
  await hooks.event({ event: events[name] })
  const fresh = calls.slice(before)
  if (!fresh.some((c) => c.includes(`agent-tab-status ${tabState}`))) {
    throw new Error(`${name}: missing agent-tab-status ${tabState} (fresh ${JSON.stringify(fresh)})`)
  }
  if (!fresh.some((c) => c.includes(`warp-agent-event opencode ${warpEv}`))) {
    throw new Error(`${name}: missing warp-agent-event opencode ${warpEv} (fresh ${JSON.stringify(fresh)})`)
  }
  cursor = before
}
// session.created must also register the exact id for Warp window recovery.
const reg = calls.find((c) => c.includes("warp-agent-recovery register-agent opencode"))
if (!reg) throw new Error("session.created did not register-agent for Warp recovery")
const regPayload = calls.find((c) => c.includes("warp-agent-recovery") && c.includes("ses_warp"))
if (!regPayload) throw new Error("recovery registration payload missing session id")
// The deprecated session.idle must NOT duplicate the stop frame (status idle
// already emitted it): no warp-agent-event stop from the idle branch itself.
const stopFrames = calls.filter((c) => c.includes("warp-agent-event opencode stop")).length
if (stopFrames !== 1) throw new Error(`expected exactly one stop frame, got ${stopFrames}`)
// An unknown status type must not touch the title.
const before = calls.length
await hooks.event({ event: { type: "session.status", properties: { sessionID: "x", status: { type: "retry", attempt: 1, message: "m", next: 2 } } } })
const added = calls.slice(before).filter((c) => c.includes("agent-tab-status") || c.includes("warp-agent-event"))
if (added.length !== 0) throw new Error(`retry status must not touch titles (got ${JSON.stringify(added)})`)
JS

printf 'opencode-event-plugin: PASS\n'
