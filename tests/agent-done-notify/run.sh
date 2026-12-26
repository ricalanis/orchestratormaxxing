#!/usr/bin/env bash
# Contract for bin/agent-done-notify — the deterministic done/needs-input
# Telegram notifier (Chunk C of the Hermes↔c/g bridge). Authored before the
# tool (Tier-0). The tool's whole job: hook JSON on stdin → one bounded,
# sanitized message via `hermes send` — never breaking the session it serves.
# Fleet identity (target, relay, dashboard base, server hostname) comes from ONE
# user-owned fleet.env; the fixture below uses neutral values and every argv
# shape asserted here is relative to them. No fleet.env == standalone client.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TOOL="$ROOT/bin/agent-done-notify"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

fail() { printf 'agent-done-notify contract: %s\n' "$*" >&2; exit 1; }
[[ -x "$TOOL" ]] || fail 'tool missing or not executable'

# BSD wc left-pads redirected counts (for example, "       3"). Several
# assertions use the count as a fixture filename, so normalize numeric output
# without changing the production notifier.
wc() { command wc "$@" | tr -d '[:space:]'; }

mkdir -p "$TMP/bin" "$TMP/home/.config/orchestratormaxxing"
export HOME="$TMP/home"
# fleet.env fixture — exercises the parser's whole grammar (comment, bare
# KEY=VALUE, `export ` prefix, double quotes) with tenant-neutral values.
FLEET_ENV="$HOME/.config/orchestratormaxxing/fleet.env"
cat > "$FLEET_ENV" <<'ENV'
# orchestratormaxxing fleet identity (contract fixture)
ORCHESTRATORMAXXING_NOTIFY_TARGET=telegram:100:4242
export ORCHESTRATORMAXXING_NOTIFY_RELAY="user@fleet-server"
ORCHESTRATORMAXXING_DASHBOARD_URL=https://fleet-server.example:5555
ORCHESTRATORMAXXING_SERVER_HOSTNAME=fleet-server
ENV
# The real machine's fleet identity must never leak into the fixture.
unset ORCHESTRATORMAXXING_FLEET_ENV ORCHESTRATORMAXXING_NOTIFY_TARGET ORCHESTRATORMAXXING_NOTIFY_RELAY \
      ORCHESTRATORMAXXING_DASHBOARD_URL ORCHESTRATORMAXXING_SERVER_HOSTNAME 2>/dev/null || true
# The tool asks tmux for the session name only when $TMUX is set; keep the
# baseline cases tmux-free so the test is hermetic inside a real tmux session.
unset TMUX 2>/dev/null || true
# Link-building must resolve from the test's HOME/env, never the real machine's.
unset DASHBOARD_URL 2>/dev/null || true
CALLS="$TMP/calls"; : > "$CALLS"
MSGDIR="$TMP/msgs"; mkdir -p "$MSGDIR"

# hermes shim: records argv and captures the stdin message body.
cat > "$TMP/bin/hermes" <<'SH'
#!/bin/sh
printf '%s\n' "$*" >> "$CALLS"
n=$(awk 'END { print NR }' "$CALLS")
cat > "$MSGDIR/msg.$n"
SH
chmod +x "$TMP/bin/hermes"
export CALLS MSGDIR
ln -s "$(command -v python3)" "$TMP/bin/python3"
BASEPATH="$TMP/bin:/usr/bin:/bin"

# A realistic Claude transcript: earlier turns, then a final assistant text
# with ANSI noise and a credential-shaped token that must never reach Telegram.
TRANSCRIPT="$TMP/transcript.jsonl"
python3 - "$TRANSCRIPT" <<'PY'
import json, sys
lines = [
    {"type": "user", "message": {"content": "arregla el bug"}},
    {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Bash"}]}},
    {"type": "assistant", "message": {"content": [
        {"type": "text",
         "text": "Terminé el fix de sessions.py: [31mtests verdes[0m.\nToken usado: sk-AbCdEf1234567890XyZ9 (interno).\nSiguiente paso: deploy."}]}},  # gitleaks:allow
]
with open(sys.argv[1], "w") as f:
    for entry in lines:
        f.write(json.dumps(entry) + "\n")
PY

# --- 1. Claude Stop → extract of the final assistant message, sanitized ---
payload=$(python3 -c "import json;print(json.dumps({
  'hook_event_name':'Stop','session_id':'abc-123','cwd':'/tmp/miproyecto',
  'transcript_path':'$TRANSCRIPT'}))")
out="$(printf '%s' "$payload" | PATH="$BASEPATH" "$TOOL")" || fail 'Stop run failed'
[[ -z "$out" ]] || fail 'stdout must stay empty (hook safety)'
grep -q -- '--to telegram:100:4242' "$CALLS" || fail 'target must come from fleet.env ORCHESTRATORMAXXING_NOTIFY_TARGET'
msg="$(cat "$MSGDIR"/msg.1)"
printf '%s' "$msg" | grep 'miproyecto' >/dev/null || fail 'message must name the project'
printf '%s' "$msg" | grep 'Terminé el fix de sessions.py' >/dev/null || fail 'message must carry the summary extract'
printf '%s' "$msg" | grep 'sk-AbCdEf1234567890XyZ9' >/dev/null && fail 'credential-shaped token must be redacted'
printf '%s' "$msg" | grep $'\x1b' >/dev/null && fail 'ANSI escapes must be stripped'
[[ "$(printf '%s' "$msg" | wc -c)" -le 600 ]] || fail 'message must stay bounded'

# --- 2. notify-target file overrides the destination ---
printf 'telegram:100:9999\n' > "$HOME/.config/orchestratormaxxing/notify-target"
printf '%s' "$payload" | PATH="$BASEPATH" "$TOOL" || fail 'override run failed'
grep -q -- '--to telegram:100:9999' "$CALLS" || fail 'notify-target file must override the destination'
rm -f "$HOME/.config/orchestratormaxxing/notify-target"

# --- 3. Notification → needs-input message, then a cooldown swallows repeats ---
note=$(python3 -c "import json;print(json.dumps({
  'hook_event_name':'Notification','session_id':'abc-123','cwd':'/tmp/miproyecto',
  'message':'Claude needs your permission to use Bash'}))")
before=$(wc -l < "$CALLS")
printf '%s' "$note" | PATH="$BASEPATH" "$TOOL" || fail 'Notification run failed'
after=$(wc -l < "$CALLS")
[[ "$after" -eq $((before + 1)) ]] || fail 'needs-input notification not sent'
msg="$(cat "$MSGDIR"/msg.$after)"
printf '%s' "$msg" | grep -i 'necesita input' >/dev/null || fail 'needs-input message must say so'
printf '%s' "$msg" | grep 'permission to use Bash' >/dev/null || fail 'needs-input message must carry the reason'
printf '%s' "$note" | PATH="$BASEPATH" "$TOOL" || fail 'cooldown run failed'
[[ "$(wc -l < "$CALLS")" -eq "$after" ]] || fail 'repeated needs-input within cooldown must not re-send'

# --- 4. Missing transcript → generic done message still goes out ---
broken=$(python3 -c "import json;print(json.dumps({
  'hook_event_name':'Stop','session_id':'zzz','cwd':'/tmp/miproyecto',
  'transcript_path':'$TMP/no-such-file.jsonl'}))")
before=$(wc -l < "$CALLS")
printf '%s' "$broken" | PATH="$BASEPATH" "$TOOL" || fail 'degraded run failed'
after=$(wc -l < "$CALLS")
[[ "$after" -eq $((before + 1)) ]] || fail 'degraded run must still notify'
msg="$(cat "$MSGDIR"/msg.$after)"
printf '%s' "$msg" | grep 'terminó' >/dev/null || fail 'degraded message must still say done'
printf '%s' "$msg" | grep 'miproyecto' >/dev/null || fail 'degraded message must still name the project'

# --- 5. Codex Stop → summary from last_assistant_message ---
codex=$(python3 -c "import json;print(json.dumps({
  'hook_event_name':'Stop','session_id':'c1','cwd':'/tmp/otroproyecto',
  'last_assistant_message':'Refactor listo; corre pytest para confirmar.'}))")
before=$(wc -l < "$CALLS")
printf '%s' "$codex" | PATH="$BASEPATH" "$TOOL" --agent codex || fail 'codex run failed'
after=$(wc -l < "$CALLS")
[[ "$after" -eq $((before + 1)) ]] || fail 'codex stop must notify'
msg="$(cat "$MSGDIR"/msg.$after)"
printf '%s' "$msg" | grep 'Refactor listo' >/dev/null || fail 'codex message must carry last_assistant_message'
printf '%s' "$msg" | grep 'otroproyecto' >/dev/null || fail 'codex message must name the project'

# --- 5b. OpenCode stop (orchestratormaxxing-notify plugin payload) → notifies ---
# Same shape as Codex: the host hands the final text directly.
oc=$(python3 -c "import json;print(json.dumps({
  'hook_event_name':'Stop','session_id':'oc1','cwd':'/tmp/otroproyecto',
  'last_assistant_message':'Investigación terminada; digest en el hilo.'}))")
before=$(wc -l < "$CALLS")
printf '%s' "$oc" | PATH="$BASEPATH" "$TOOL" --agent opencode || fail 'opencode run failed'
after=$(wc -l < "$CALLS")
[[ "$after" -eq $((before + 1)) ]] || fail 'opencode stop must notify'
msg="$(cat "$MSGDIR"/msg.$after)"
printf '%s' "$msg" | grep 'Investigación terminada' >/dev/null || fail 'opencode message must carry last_assistant_message'
printf '%s' "$msg" | grep 'OpenCode' >/dev/null || fail 'opencode message must name the OpenCode host'

# --- 5c. omp stop (omp/hooks/orchestratormaxxing-notify.ts session_stop payload) → notifies ---
# Same direct-text shape as Codex/OpenCode; the hook already flattened omp's
# message object to text. Display name is the lowercase product name "omp".
omp=$(python3 -c "import json;print(json.dumps({
  'hook_event_name':'Stop','session_id':'omp1','cwd':'/tmp/otroproyecto',
  'last_assistant_message':'Migración a omp lista; hooks desplegados.'}))")
before=$(wc -l < "$CALLS")
printf '%s' "$omp" | PATH="$BASEPATH" "$TOOL" --agent omp || fail 'omp run failed'
after=$(wc -l < "$CALLS")
[[ "$after" -eq $((before + 1)) ]] || fail 'omp stop must notify'
msg="$(cat "$MSGDIR"/msg.$after)"
printf '%s' "$msg" | grep 'Migración a omp lista' >/dev/null || fail 'omp message must carry last_assistant_message'
printf '%s' "$msg" | grep 'otroproyecto' >/dev/null || fail 'omp message must name the project'
printf '%s' "$msg" | grep 'omp terminó' >/dev/null || fail 'omp message must name the omp host'
# omp needs-input (tool_approval_requested bridged as PermissionRequest) notifies too.
ompperm=$(python3 -c "import json;print(json.dumps({
  'hook_event_name':'PermissionRequest','session_id':'omp-perm1','cwd':'/tmp/otroproyecto',
  'message':'bash: rm -r build'}))")
before=$(wc -l < "$CALLS")
printf '%s' "$ompperm" | PATH="$BASEPATH" "$TOOL" --agent omp || fail 'omp permission run failed'
after=$(wc -l < "$CALLS")
[[ "$after" -eq $((before + 1)) ]] || fail 'omp permission request must notify'
printf '%s' "$(cat "$MSGDIR"/msg.$after)" | grep 'omp necesita input' >/dev/null || fail 'omp needs-input must name the omp host'
# an unknown --agent value is still refused (the allowlist grew by exactly one).
before=$(wc -l < "$CALLS")
printf '%s' "$omp" | PATH="$BASEPATH" "$TOOL" --agent notahost || fail 'unknown agent must still exit 0'
[[ "$(wc -l < "$CALLS")" -eq "$before" ]] || fail 'unknown --agent must not notify'

# --- 6. No hermes → relays over `tailscale ssh <ORCHESTRATORMAXXING_NOTIFY_RELAY>`; message intact ---
rm -f "$TMP/bin/hermes"
cat > "$TMP/bin/tailscale" <<'SH'
#!/bin/sh
printf 'tailscale %s\n' "$*" >> "$CALLS"
n=$(awk 'END { print NR }' "$CALLS")
cat > "$MSGDIR/msg.$n"
SH
chmod +x "$TMP/bin/tailscale"
before=$(wc -l < "$CALLS")
printf '%s' "$payload" | PATH="$BASEPATH" "$TOOL" || fail 'ssh fallback run failed'
after=$(wc -l < "$CALLS")
[[ "$after" -eq $((before + 1)) ]] || fail 'ssh fallback must still notify'
tail -1 "$CALLS" | grep 'ssh user@fleet-server' >/dev/null || fail 'fallback must relay via the fleet.env relay'
tail -1 "$CALLS" | grep 'hermes' >/dev/null || fail 'fallback must invoke hermes remotely'
msg="$(cat "$MSGDIR"/msg.$after)"
printf '%s' "$msg" | grep 'Terminé el fix de sessions.py' >/dev/null || fail 'relayed message must carry the extract'

# --- 6b. NOT configured (the standalone-client invariant): no fleet.env, no
# notify-target, hermes absent, a fake tailscale on PATH → the tool spawns NO
# transport: the tailscale log stays EMPTY, exit 0, stdout silent, under 1 s.
# Proven red against the pre-fleet.env tool, which relayed to a built-in
# tenant target through tailscale whenever hermes was missing.
mv "$FLEET_ENV" "$FLEET_ENV.off"
rm -f "$TMP/bin/hermes" "$HOME/.config/orchestratormaxxing/notify-target"
export TSLOG="$TMP/tailscale.log"; : > "$TSLOG"
cat > "$TMP/bin/tailscale" <<'SH'
#!/bin/sh
printf 'tailscale %s\n' "$*" >> "$TSLOG"
cat > /dev/null
SH
chmod +x "$TMP/bin/tailscale"
t0=$(python3 -c 'import time;print(int(time.time()*1000))')
out="$(printf '%s' "$payload" | PATH="$BASEPATH" "$TOOL")" || fail 'unconfigured run must exit 0'
t1=$(python3 -c 'import time;print(int(time.time()*1000))')
[[ -z "$out" ]] || fail 'unconfigured run must stay silent'
[[ ! -s "$TSLOG" ]] || fail "unconfigured machine must spawn no transport (tailscale got: $(head -1 "$TSLOG"))"
[[ $((t1 - t0)) -lt 1000 ]] || fail "unconfigured run must return in < 1 s (took $((t1 - t0)) ms)"
# control: the same run with ORCHESTRATORMAXXING_FLEET_ENV naming the moved file
# relays again — the empty log above came from the absent file, not a dead
# shim; and an unreadable fleet.env (a directory) degrades to not configured.
: > "$TSLOG"
printf '%s' "$payload" | ORCHESTRATORMAXXING_FLEET_ENV="$FLEET_ENV.off" PATH="$BASEPATH" "$TOOL" || fail 'env-path run failed'
grep -q 'ssh user@fleet-server' "$TSLOG" || fail 'ORCHESTRATORMAXXING_FLEET_ENV must select the fleet.env path'
: > "$TSLOG"
printf '%s' "$payload" | ORCHESTRATORMAXXING_FLEET_ENV="$TMP" PATH="$BASEPATH" "$TOOL" || fail 'unreadable fleet.env run failed'
[[ ! -s "$TSLOG" ]] || fail 'an unreadable fleet.env must degrade to not configured'
rm -f "$TMP/bin/tailscale"
mv "$FLEET_ENV.off" "$FLEET_ENV"

# --- 6c. omp on an UNCONFIGURED machine (the same standalone-client invariant
# for `--agent omp`): no fleet.env, hermes absent, a fake tailscale on PATH →
# exit 0, silent, no transport spawned, under 1 s.
mv "$FLEET_ENV" "$FLEET_ENV.off"
mv "$TMP/bin/hermes" "$TMP/bin/hermes.off" 2>/dev/null || true
rm -f "$HOME/.config/orchestratormaxxing/notify-target"
: > "$TSLOG"
cat > "$TMP/bin/tailscale" <<'SH'
#!/bin/sh
printf 'tailscale %s\n' "$*" >> "$TSLOG"
cat > /dev/null
SH
chmod +x "$TMP/bin/tailscale"
t0=$(python3 -c 'import time;print(int(time.time()*1000))')
out="$(printf '%s' "$omp" | PATH="$BASEPATH" "$TOOL" --agent omp)" || fail 'unconfigured omp run must exit 0'
t1=$(python3 -c 'import time;print(int(time.time()*1000))')
[[ -z "$out" ]] || fail 'unconfigured omp run must stay silent'
[[ ! -s "$TSLOG" ]] || fail "unconfigured omp must spawn no transport (tailscale got: $(head -1 "$TSLOG"))"
[[ $((t1 - t0)) -lt 1000 ]] || fail "unconfigured omp run must return in < 1 s (took $((t1 - t0)) ms)"
# control: with the fleet.env back, the same tailscale shim IS reached — the
# empty log above came from the absent config, not a dead shim.
: > "$TSLOG"
printf '%s' "$omp" | ORCHESTRATORMAXXING_FLEET_ENV="$FLEET_ENV.off" PATH="$BASEPATH" "$TOOL" --agent omp || fail 'omp env-path run failed'
grep -q 'ssh user@fleet-server' "$TSLOG" || fail 'omp must relay once fleet.env is configured'
rm -f "$TMP/bin/tailscale"
mv "$TMP/bin/hermes.off" "$TMP/bin/hermes" 2>/dev/null || true
mv "$FLEET_ENV.off" "$FLEET_ENV"

# --- 7. No transport at all → silent success (a hook must never fail) ---
rm -f "$TMP/bin/tailscale"
out="$(printf '%s' "$payload" | PATH="$BASEPATH" "$TOOL")" || fail 'no-transport run must exit 0'
[[ -z "$out" ]] || fail 'no-transport run must stay silent'

# --- 8. Garbage stdin → exit 0, silent ---
out="$(printf 'not json' | PATH="$BASEPATH" "$TOOL")" || fail 'garbage stdin must exit 0'
[[ -z "$out" ]] || fail 'garbage stdin must stay silent'

# --- 9. Inside tmux, the message names the session (fail-open without it) ---
cat > "$TMP/bin/hermes" <<'SH'
#!/bin/sh
printf '%s\n' "$*" >> "$CALLS"
n=$(awk 'END { print NR }' "$CALLS")
cat > "$MSGDIR/msg.$n"
SH
chmod +x "$TMP/bin/hermes"
# harness-precondition: tmux stubbed — a fake tmux, never the real binary (C9, tests/harness-skip-protocol)
cat > "$TMP/bin/tmux" <<'SH'
#!/bin/sh
printf 'claude-sesiontest\n'
SH
chmod +x "$TMP/bin/tmux"
before=$(wc -l < "$CALLS")
printf '%s' "$payload" | TMUX=dummy PATH="$BASEPATH" "$TOOL" || fail 'tmux-name run failed'
after=$(wc -l < "$CALLS")
[[ "$after" -eq $((before + 1)) ]] || fail 'tmux-name run must notify'
msg="$(cat "$MSGDIR"/msg.$after)"
printf '%s' "$msg" | grep 'claude-sesiontest' >/dev/null || fail 'message must name the tmux session'
rm -f "$TMP/bin/tmux"

# --- 10. Deep-link: the message ends with a tappable dashboard URL that
# opens THIS session's live modal (?tab=sessions&open=<host>/<session>) ---
BASE_URL='https://fleet-server.example:5555'
cat > "$TMP/bin/tmux" <<'SH'
#!/bin/sh
printf 'claude-sesiontest\n'
SH
chmod +x "$TMP/bin/tmux"
printf 'local\n' > "$HOME/.config/orchestratormaxxing/notify-host-key"
before=$(wc -l < "$CALLS")
printf '%s' "$payload" | TMUX=dummy PATH="$BASEPATH" "$TOOL" || fail 'link run failed'
after=$(wc -l < "$CALLS")
msg="$(cat "$MSGDIR"/msg.$after)"
[[ "$(printf '%s' "$msg" | tail -1)" == "$BASE_URL/?tab=sessions&open=local/claude-sesiontest" ]] || \
  fail "message must end with the session deep-link (got: $(printf '%s' "$msg" | tail -1))"
[[ "$(printf '%s' "$msg" | wc -c)" -le 600 ]] || fail 'message with link must stay within 600 bytes'

# needs-input also carries the link (fresh session_id to dodge the cooldown)
note2=$(python3 -c "import json;print(json.dumps({
  'hook_event_name':'Notification','session_id':'link-note-1','cwd':'/tmp/miproyecto',
  'message':'Claude needs your permission to use Bash'}))")
printf '%s' "$note2" | TMUX=dummy PATH="$BASEPATH" "$TOOL" || fail 'link note run failed'
after=$(wc -l < "$CALLS")
tail -1 "$MSGDIR/msg.$after" | grep "open=local/claude-sesiontest" >/dev/null || \
  fail 'needs-input message must carry the deep-link'

# host label: a session on the fleet server (ORCHESTRATORMAXXING_SERVER_HOSTNAME,
# env override > fleet.env) is labelled "local"; any other machine keeps its
# own short hostname; the notify-host-key file still wins over both.
rm -f "$HOME/.config/orchestratormaxxing/notify-host-key"
me="$(python3 -c 'import socket;print(socket.gethostname().lower().split(".",1)[0])')"
printf '%s' "$payload" | TMUX=dummy ORCHESTRATORMAXXING_SERVER_HOSTNAME="$me" PATH="$BASEPATH" "$TOOL" || \
  fail 'server-host run failed'
after=$(wc -l < "$CALLS")
tail -1 "$MSGDIR/msg.$after" | grep 'open=local/claude-sesiontest' >/dev/null || \
  fail "a session on the fleet server must be labelled local (got: $(tail -1 "$MSGDIR/msg.$after"))"
printf '%s' "$payload" | TMUX=dummy PATH="$BASEPATH" "$TOOL" || fail 'other-host run failed'
after=$(wc -l < "$CALLS")
me_q="$(python3 -c 'import sys,urllib.parse;print(urllib.parse.quote(sys.argv[1],safe=""))' "$me")"
tail -1 "$MSGDIR/msg.$after" | grep "open=$me_q/claude-sesiontest" >/dev/null || \
  fail "a machine that is not the fleet server keeps its hostname (got: $(tail -1 "$MSGDIR/msg.$after"))"
printf 'local\n' > "$HOME/.config/orchestratormaxxing/notify-host-key"

# a session name needing quoting is percent-encoded
cat > "$TMP/bin/tmux" <<'SH'
#!/bin/sh
printf 'claude-con espacio\n'
SH
printf '%s' "$payload" | TMUX=dummy PATH="$BASEPATH" "$TOOL" || fail 'quoted-name run failed'
after=$(wc -l < "$CALLS")
tail -1 "$MSGDIR/msg.$after" | grep 'open=local/claude-con%20espacio' >/dev/null || \
  fail 'session name must be percent-encoded in the link'
rm -f "$TMP/bin/tmux"

# no tmux → link still present, but without &open=
printf '%s' "$payload" | PATH="$BASEPATH" "$TOOL" || fail 'linkless-tmux run failed'
after=$(wc -l < "$CALLS")
last="$(tail -1 "$MSGDIR/msg.$after")"
[[ "$last" == "$BASE_URL/?tab=sessions" ]] || \
  fail "without tmux the link must point at the sessions tab (got: $last)"

# DASHBOARD_URL env overrides the base
printf '%s' "$payload" | DASHBOARD_URL='https://otra.base:9999' PATH="$BASEPATH" "$TOOL" || \
  fail 'env-override run failed'
after=$(wc -l < "$CALLS")
tail -1 "$MSGDIR/msg.$after" | grep '^https://otra.base:9999/?tab=sessions' >/dev/null || \
  fail 'DASHBOARD_URL env must override the link base'

# dashboard-url file set to off → no link at all
printf 'off\n' > "$HOME/.config/orchestratormaxxing/dashboard-url"
printf '%s' "$payload" | PATH="$BASEPATH" "$TOOL" || fail 'link-off run failed'
after=$(wc -l < "$CALLS")
grep -q 'https://' "$MSGDIR/msg.$after" && fail 'dashboard-url=off must suppress the link'
rm -f "$HOME/.config/orchestratormaxxing/dashboard-url" "$HOME/.config/orchestratormaxxing/notify-host-key"

# no built-in tenant default: with fleet.env absent and only the legacy
# notify-target file set, the message still goes out (the legacy override
# wins) but carries NO dashboard link — there is no default base to fall to.
mv "$FLEET_ENV" "$FLEET_ENV.off"
printf 'telegram:100:4242\n' > "$HOME/.config/orchestratormaxxing/notify-target"
before=$(wc -l < "$CALLS")
printf '%s' "$payload" | PATH="$BASEPATH" "$TOOL" || fail 'legacy-target run failed'
after=$(wc -l < "$CALLS")
[[ "$after" -eq $((before + 1)) ]] || fail 'legacy notify-target must still deliver without fleet.env'
grep -q 'https://' "$MSGDIR/msg.$after" && fail 'without fleet.env there must be no default dashboard link'
rm -f "$HOME/.config/orchestratormaxxing/notify-target"
mv "$FLEET_ENV.off" "$FLEET_ENV"

# --- 11. The legacy generic project hook is gone (dedupe: ONE notifier) ---
grep -q 'Session completed' "$ROOT/.claude/settings.json" && \
  fail 'repo settings still register the generic Session completed hook'

# --- 12. OpenCode plugin: permission.asked → needs-input via the REAL tool ---
# Executes the actual orchestratormaxxing-notify.js under node/bun (lq-3c820901):
# the plugin must bridge OpenCode's permission.asked EVENT (verified emitted at
# runtime; the 'permission.ask' plugin HOOK is dead code and must NOT be
# registered) into a PermissionRequest payload, which then flows through the
# real agent-done-notify — so cooldown parity comes from the tool, not a copy.
# Resolve a JS runtime beyond PATH: the loop-cron wrapper's PATH omits
# /opt/homebrew/bin, where the Mac's node lives. A missing runtime is a HARD
# fail, never a silent skip — a skipped plugin case would read as a green
# contract that verified nothing (silence ≠ blindness).
JSRUN="$(command -v node || command -v bun || true)"
for cand in /opt/homebrew/bin/node /usr/local/bin/node "$HOME/.local/bin/node" \
            /opt/homebrew/bin/bun /usr/local/bin/bun "$HOME/.local/bin/bun"; do
  [[ -z "$JSRUN" && -x "$cand" ]] && JSRUN="$cand"
done
[[ -n "$JSRUN" ]] || fail 'no node/bun runtime found — cannot verify the OpenCode plugin'
{
  PLUGIN="$ROOT/opencode/plugins/orchestratormaxxing-notify.js"
  [[ -f "$PLUGIN" ]] || fail 'orchestratormaxxing-notify.js plugin missing'
  cat > "$TMP/plugin-harness.mjs" <<'JS'
import { pathToFileURL } from "node:url"
import { writeFileSync } from "node:fs"

const [pluginPath, outFile] = process.argv.slice(2)
const calls = []
// Fake Bun-$ tagged template: record the command text + interpolated values.
const $ = (strings, ...values) => {
  calls.push({ text: strings.raw.join("__V__"), values: values.map(String) })
  return Promise.resolve()
}
const client = { session: { messages: async () => ({ data: [
  { info: { id: "msg_idle_1", role: "assistant", finish: "stop" },
    parts: [{ type: "text", text: "listo el análisis" }] },
] }) } }
const mod = await import(pathToFileURL(pluginPath).href)
const hooks = await mod.OrchestratormaxxingNotify({ directory: "/tmp/ocproyecto", client, $ })
if (Object.prototype.hasOwnProperty.call(hooks, "permission.ask")) {
  console.error("plugin registers the never-fired permission.ask hook (dead code)")
  process.exit(1)
}
await hooks.event({ event: { type: "permission.asked", properties: {
  id: "per_1", sessionID: "oc-perm-1", permission: "bash",
  patterns: ["rm -rf /tmp/x"], metadata: {}, always: [],
} } })
// The permission.asked event now also emits the Warp parity pair (agent-tab-
// status attention + warp-agent-event permission_request) BEFORE the notify
// call; count only notify calls for the cooldown assertions.
const permCalls = calls.filter((c) => c.text.includes("agent-done-notify")).length
await hooks.event({ event: { type: "session.idle", properties: { sessionID: "oc-idle-1" } } })
const interactiveBindCalls = calls.filter((c) => c.text.includes("o bind-event --json")).length
process.env.ORCHESTRATORMAXXING_O_DELEGATED = "1"
const delegatedHooks = await mod.OrchestratormaxxingNotify({ directory: "/tmp/ocproyecto", client, $ })
await delegatedHooks.event({ event: { type: "session.idle", properties: { sessionID: "oc-idle-1" } } })
// Malformed events must not crash the handler (best-effort contract): a
// permission.asked with no properties still alerts with the fallback reason.
await hooks.event({ event: { type: "permission.asked" } })
await hooks.event({ event: { type: "permission.asked", properties: {
  sessionID: "oc-perm-2", permission: "webfetch", patterns: "not-an-array",
} } })
writeFileSync(outFile, JSON.stringify({ permCalls, interactiveBindCalls, calls }))
JS
  "$JSRUN" "$TMP/plugin-harness.mjs" "$PLUGIN" "$TMP/plugin-calls.json" || \
    fail 'plugin harness run failed (dead permission.ask hook registered?)'
  python3 - "$TMP/plugin-calls.json" "$TMP/perm-payload.json" <<'PY' || fail 'plugin permission.asked branch wrong'
import json, sys
data = json.load(open(sys.argv[1]))
calls, perm_calls = data["calls"], data["permCalls"]
assert perm_calls == 1, f"permission.asked must emit exactly one notify call (got {perm_calls})"
assert data["interactiveBindCalls"] == 0, "interactive idle event reached delegation-only bind-event"
notify_calls = [c for c in calls if "agent-done-notify --agent opencode" in c["text"]]
assert notify_calls, "no agent-done-notify call captured"
assert "agent-done-notify --agent opencode" in notify_calls[0]["text"], "must pipe into agent-done-notify --agent opencode"
payload = json.loads(notify_calls[0]["values"][0])
assert payload["hook_event_name"] == "PermissionRequest", payload
assert payload["session_id"] == "oc-perm-1", payload
assert "bash" in payload["message"] and "rm -rf /tmp/x" in payload["message"], payload
notify_calls = [c for c in calls if "agent-done-notify --agent opencode" in c["text"]]
recovery_calls = [c for c in calls if "warp-agent-recovery register-agent opencode" in c["text"]]
bind_calls = [c for c in calls if "o bind-event --json" in c["text"]]
assert len(notify_calls) == 5, "interactive/delegated idle + both malformed permission events must all notify"
assert len(recovery_calls) == 2, "both idle events must bind the OpenCode recovery id"
assert len(bind_calls) == 1, "only delegated idle may bind one durable worker handoff"
assert all(">/dev/null 2>&1 || true" in c["text"] for c in calls), "best-effort plugin command can leak into TUI"
handoff = json.loads(bind_calls[0]["values"][0])
assert handoff == {
    "session_id": "oc-idle-1",
    "message_id": "msg_idle_1",
    "finish": "stop",
    "text": "listo el análisis",
    "error_code": "",
}, handoff
stop = json.loads(notify_calls[1]["values"][0])
assert stop["hook_event_name"] == "Stop" and stop["last_assistant_message"] == "listo el análisis", stop
delegated_stop = json.loads(notify_calls[2]["values"][0])
assert delegated_stop["hook_event_name"] == "Stop", delegated_stop
bare = json.loads(notify_calls[3]["values"][0])
assert bare["hook_event_name"] == "PermissionRequest", bare
assert bare["message"] == "permiso pendiente" and bare["session_id"] == "", bare
odd = json.loads(notify_calls[4]["values"][0])
assert odd["message"] == "webfetch" and odd["session_id"] == "oc-perm-2", odd
open(sys.argv[2], "w").write(notify_calls[0]["values"][0])
PY
  # The plugin's ACTUAL payload through the REAL tool: needs-input message
  # names OpenCode + the reason, and the tool's 120s cooldown swallows repeats.
  before=$(wc -l < "$CALLS")
  PATH="$BASEPATH" "$TOOL" --agent opencode < "$TMP/perm-payload.json" || fail 'plugin-payload run failed'
  after=$(wc -l < "$CALLS")
  [[ "$after" -eq $((before + 1)) ]] || fail 'plugin permission payload must notify'
  msg="$(cat "$MSGDIR/msg.$after")"
  printf '%s' "$msg" | grep 'OpenCode' >/dev/null || fail 'permission message must name OpenCode'
  printf '%s' "$msg" | grep -i 'necesita input' >/dev/null || fail 'permission message must say needs-input'
  printf '%s' "$msg" | grep 'rm -rf /tmp/x' >/dev/null || fail 'permission message must carry the pattern'
  PATH="$BASEPATH" "$TOOL" --agent opencode < "$TMP/perm-payload.json" || fail 'cooldown rerun failed'
  [[ "$(wc -l < "$CALLS")" -eq "$after" ]] || fail 'repeated permission within cooldown must not re-send'
}

# --- 12. Dashboard session-events: the needs-me queue gets a WRITER again ---
# pending_input() (orchestration.py) reads session_events rows of kind
# input_needed; the only writer, orchestrator/hooks/orch-notify.py, was retired
# by install.sh, so the queue had been inert since. The notifier already fires
# on every host for Notification/PermissionRequest/PreToolUse and Stop, so it
# also POSTs the event to the dashboard: bearer token from
# ~/.config/orchestratormaxxing/dashboard-token (HERMES_DASHBOARD_TOKEN env wins),
# a budget-clamped timeout (up to 5 s — see C13), fail-open, and NO request when
# the token or the dashboard base is absent. Proven red against the pre-writer
# tool (no POST at all).
rm -f "$TMP/bin/tmux"
printf 'local\n' > "$HOME/.config/orchestratormaxxing/notify-host-key"
REC="$TMP/http.log"; : > "$REC"
python3 - "$TMP/http.port" "$REC" <<'PY' &
import json, sys
from http.server import BaseHTTPRequestHandler
from socketserver import TCPServer
portfile, rec = sys.argv[1:]
class H(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode("utf-8", "replace")
        with open(rec, "a") as f:
            f.write(json.dumps({"path": self.path, "auth": self.headers.get("Authorization", ""), "body": body}) + "\n")
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(b'{"status":"ok"}')
    def log_message(self, *a): pass
# Bind once and publish the port after listen(). TCPServer avoids HTTPServer's
# reverse DNS lookup, which can block startup on an offline macOS runner.
with TCPServer(("127.0.0.1", 0), H) as server:
    with open(portfile, "w") as f:
        print(server.server_address[1], file=f)
    server.serve_forever()
PY
HTTPD=$!
trap 'kill $HTTPD 2>/dev/null || true; rm -rf "$TMP"' EXIT
for _ in {1..50}; do [[ -s "$TMP/http.port" ]] && break; sleep 0.1; done
[[ -s "$TMP/http.port" ]] || fail 'dashboard test server did not start'
PORT="$(cat "$TMP/http.port")"
export no_proxy=127.0.0.1
printf 'tok-123\n' > "$HOME/.config/orchestratormaxxing/dashboard-token"
note3=$(python3 -c "import json;print(json.dumps({
  'hook_event_name':'Notification','session_id':'dash-note-1','cwd':'/tmp/miproyecto',
  'message':'Claude needs your permission to use Bash','notification_type':'permission_prompt'}))")
before=$(wc -l < "$CALLS")
printf '%s' "$note3" | DASHBOARD_URL="http://127.0.0.1:$PORT" PATH="$BASEPATH" "$TOOL" || fail 'dashboard note run failed'
after=$(wc -l < "$CALLS")
[[ "$after" -eq $((before + 1)) ]] || fail 'needs-input must still reach Telegram when the dashboard is configured'
[[ "$(wc -l < "$REC")" -eq 1 ]] || fail "needs-input must POST exactly one session event (got $(wc -l < "$REC"))"
python3 - "$REC" <<'PY' || fail 'input_needed event shape'
import json, sys
r = json.loads(open(sys.argv[1]).read().splitlines()[-1])
assert r["path"] == "/api/session-events", r["path"]
assert r["auth"] == "Bearer tok-123", r["auth"]
b = json.loads(r["body"])
assert b["kind"] == "input_needed", b
assert b["host"] == "local", b
assert b["session_key"], b
p = b["payload"]
assert "permission to use Bash" in p["message"], p
assert p["notification_type"] == "permission_prompt", p
assert p["hook_event_name"] == "Notification" and p["agent"] == "claude" and p["project"] == "miproyecto", p
PY
# repeated ask within the cooldown: no second Telegram send, no second POST
printf '%s' "$note3" | DASHBOARD_URL="http://127.0.0.1:$PORT" PATH="$BASEPATH" "$TOOL" || fail 'cooldown dashboard run failed'
[[ "$(wc -l < "$REC")" -eq 1 ]] || fail 'a repeated ask inside the cooldown must not POST again'
# Stop → kind stop (the dashboard resolves that session's open asks on it)
printf '%s' "$payload" | DASHBOARD_URL="http://127.0.0.1:$PORT" PATH="$BASEPATH" "$TOOL" || fail 'dashboard stop run failed'
[[ "$(wc -l < "$REC")" -eq 2 ]] || fail 'Stop must POST one session event'
python3 - "$REC" <<'PY' || fail 'stop event shape'
import json, sys
b = json.loads(json.loads(open(sys.argv[1]).read().splitlines()[-1])["body"])
assert b["kind"] == "stop" and b["host"] == "local" and b["session_key"], b
PY
# env token wins over the file (fresh session_id: the cooldown is per session)
note3e=$(python3 -c "import json;print(json.dumps({
  'hook_event_name':'Notification','session_id':'dash-note-env','cwd':'/tmp/miproyecto','message':'Token por env'}))")
printf '%s' "$note3e" | DASHBOARD_URL="http://127.0.0.1:$PORT" HERMES_DASHBOARD_TOKEN=tok-env PATH="$BASEPATH" "$TOOL" --agent codex || fail 'env token run failed'
python3 -c "import json,sys; r=json.loads(open(sys.argv[1]).read().splitlines()[-1]); assert r['auth']=='Bearer tok-env', r['auth']" "$REC" || fail 'HERMES_DASHBOARD_TOKEN must override the token file'
# no token → no POST (never an unauthenticated write), Telegram unaffected
rm -f "$HOME/.config/orchestratormaxxing/dashboard-token"
n=$(wc -l < "$REC")
note4=$(python3 -c "import json;print(json.dumps({
  'hook_event_name':'Notification','session_id':'dash-note-2','cwd':'/tmp/miproyecto','message':'Sin token'}))")
before=$(wc -l < "$CALLS")
printf '%s' "$note4" | DASHBOARD_URL="http://127.0.0.1:$PORT" PATH="$BASEPATH" "$TOOL" || fail 'no-token run failed'
[[ "$(wc -l < "$REC")" -eq "$n" ]] || fail 'without a dashboard token there must be no POST'
[[ "$(wc -l < "$CALLS")" -eq $((before + 1)) ]] || fail 'without a dashboard token Telegram must still be notified'
# dashboard unreachable (connection REFUSED — fails instantly; C13 covers the
# far worse case, a port that accepts and never answers) → exit 0, silent, fast
printf 'tok-123\n' > "$HOME/.config/orchestratormaxxing/dashboard-token"
kill $HTTPD 2>/dev/null || true; wait $HTTPD 2>/dev/null || true
note5=$(python3 -c "import json;print(json.dumps({
  'hook_event_name':'Notification','session_id':'dash-note-3','cwd':'/tmp/miproyecto','message':'Sin dashboard'}))")
t0=$(python3 -c 'import time;print(int(time.time()*1000))')
out="$(printf '%s' "$note5" | DASHBOARD_URL="http://127.0.0.1:$PORT" PATH="$BASEPATH" "$TOOL")" || fail 'unreachable dashboard must exit 0'
t1=$(python3 -c 'import time;print(int(time.time()*1000))')
[[ -z "$out" ]] || fail 'unreachable dashboard must stay silent'
[[ $((t1 - t0)) -lt 4000 ]] || fail "unreachable dashboard must fail open quickly (took $((t1 - t0)) ms)"
rm -f "$HOME/.config/orchestratormaxxing/dashboard-token" "$HOME/.config/orchestratormaxxing/notify-host-key"

# --- 13. TOTAL wall clock stays inside the host's 15 s hook timeout (lq-5f90ad15) ---
# Each transport was bounded on its own — tmux 2 s, `hermes send` 10 s, the
# dashboard POST 5 s (+7 s for the macOS curl fallback) — and the SUM exceeded
# every host's 15 s hook budget, so two slow transports at once got the hook
# KILLED mid-dashboard-write: Telegram already sent, the session_events row (the
# Needs-you queue's only writer) silently lost. One process-wide deadline fixes
# that, and only a real-boundary run can prove it: this case makes BOTH
# transports genuinely slow — a `hermes` that sleeps far past any budget, and a
# socket that completes the TCP handshake and then never answers (a REFUSED port
# fails in microseconds and would prove nothing) — and asserts the whole process
# still returns inside the host's timeout.
# Proven red against the pre-deadline tool: 10 s send + 5 s urllib = >=15 s.
cat > "$TMP/bin/hermes" <<'SH'
#!/bin/sh
printf '%s\n' "$*" >> "$CALLS"
cat > /dev/null
exec sleep 30
SH
chmod +x "$TMP/bin/hermes"
# A blackhole: it ACCEPTS the connection and then never answers, so the client
# blocks until its own cap. It also RECORDS each accepted connection, which is
# what lets the assertions below distinguish "the POST was attempted and the
# deadline cut it" from "the POST was silently skipped" — the two outcomes both
# cross-family critics of this change pointed out an elapsed-time-only test
# cannot tell apart, and skipping is the production loss this case exists to
# catch. The port is chosen by the listener itself and published in a file: the
# bind-print-close idiom used above leaves a window in which another process can
# steal the port, which would turn this "slow" dashboard into an instantly
# REFUSED one and quietly gut the assertions.
BH_PORTFILE="$TMP/blackhole.port"; BH_HITS="$TMP/blackhole.hits"; : > "$BH_HITS"
python3 - "$BH_PORTFILE" "$BH_HITS" <<'BLACKHOLE' &
import socket, sys, time
portfile, hits = sys.argv[1], sys.argv[2]
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", 0))
s.listen(16)
with open(portfile, "w") as f:
    f.write("%d\n" % s.getsockname()[1])
held = []
deadline = time.time() + 120
while time.time() < deadline:
    s.settimeout(max(0.1, deadline - time.time()))
    try:
        conn, _ = s.accept()
    except OSError:
        continue
    held.append(conn)          # hold it open: no response, ever
    with open(hits, "a") as f:
        f.write("hit\n")
BLACKHOLE
BLACKHOLE_PID=$!
for _ in 1 2 3 4 5 6 7 8 9 10; do [[ -s "$BH_PORTFILE" ]] && break; sleep 0.2; done
[[ -s "$BH_PORTFILE" ]] || fail 'blackhole listener never published its port'
BLACKHOLE_PORT="$(tr -d '[:space:]' < "$BH_PORTFILE")"
printf 'tok-123\n' > "$HOME/.config/orchestratormaxxing/dashboard-token"
note6=$(python3 -c "import json;print(json.dumps({
  'hook_event_name':'Notification','session_id':'budget-1','cwd':'/tmp/miproyecto',
  'message':'ambos transportes lentos'}))")
before=$(wc -l < "$CALLS")
t0=$(python3 -c 'import time;print(int(time.time()*1000))')
out="$(printf '%s' "$note6" | DASHBOARD_URL="http://127.0.0.1:$BLACKHOLE_PORT" PATH="$BASEPATH" "$TOOL")" \
  || fail 'two slow transports must still exit 0'
t1=$(python3 -c 'import time;print(int(time.time()*1000))')
kill $BLACKHOLE_PID 2>/dev/null || true; wait $BLACKHOLE_PID 2>/dev/null || true
elapsed=$((t1 - t0))
[[ -z "$out" ]] || fail 'two slow transports must stay silent'
# The gate: under the host's hook timeout. 14 s, not 15, so a machine 1 s slower
# than this one fails the contract instead of failing in production. The margin
# over the 12 s budget is ~2 s, which critics of this case read as flake-prone —
# but the coupling is the point: the only way to consume it is for interpreter
# startup plus a 64 KiB read to cost seconds, and a machine where that is true is
# a machine where the real hook is also about to be killed. A failure here is a
# true positive about THAT machine, not noise; C15 covers the signal mechanics
# with no timing at all, so a timing failure is never the only signal.
[[ "$elapsed" -lt 14000 ]] || fail "total hook runtime must stay inside the host's 15 s timeout (took ${elapsed} ms)"
# ...and it must be the deadline doing it, not the transports being skipped:
# both were really attempted, so the run cannot have been quick.
[[ "$(wc -l < "$CALLS")" -eq $((before + 1)) ]] || fail 'the slow send must still have been attempted'
# The durable writer is the whole point: the row is what the Needs-you queue
# reads, so "bounded by skipping the POST" is the failure, not the fix. Assert
# the connection was really made, not just that the run took a while.
[[ "$(wc -l < "$BH_HITS")" -ge 1 ]] || fail 'the dashboard POST must still be ATTEMPTED inside the deadline, not skipped'
[[ "$elapsed" -ge 8000 ]] || fail "both transports must really be attempted, not skipped (took only ${elapsed} ms)"
rm -f "$HOME/.config/orchestratormaxxing/dashboard-token"

# --- 14. a DRIBBLING dashboard cannot outlive the deadline (lq-5f90ad15) ---
# The subtle half of the same flaw, and the one a per-call timeout cannot reach:
# `urllib`'s `timeout=` bounds each socket OPERATION, not the request. A server
# that completes the handshake and then sends one header byte every couple of
# seconds keeps every individual read comfortably under the limit and the POST
# alive forever — so the process sails past the host's 15 s hook timeout with a
# 5 s timeout set and gets killed anyway. `_hard_deadline` (SIGALRM) is what
# makes the bound total rather than per-operation. Proven red by neutering that
# context manager into a no-op: the run then never returns on its own.
DRIB_PORTFILE="$TMP/dribble.port"
python3 - "$DRIB_PORTFILE" <<'DRIBBLE' &
import socket, sys, time
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", 0))
s.listen(8)
with open(sys.argv[1], "w") as f:
    f.write("%d\n" % s.getsockname()[1])
deadline = time.time() + 120
while time.time() < deadline:
    s.settimeout(max(0.1, deadline - time.time()))
    try:
        conn, _ = s.accept()
    except OSError:
        continue
    try:
        conn.recv(65536)                      # swallow the request
        # One byte of the status line every 2 s: each read is fast, the
        # response never completes. This is the shape that escapes timeout=.
        for ch in b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}":
            conn.sendall(bytes([ch]))
            time.sleep(2)
    except OSError:
        pass
DRIBBLE
DRIBBLE_PID=$!
for _ in 1 2 3 4 5 6 7 8 9 10; do [[ -s "$DRIB_PORTFILE" ]] && break; sleep 0.2; done
[[ -s "$DRIB_PORTFILE" ]] || fail 'dribble listener never published its port'
DRIB_PORT="$(tr -d '[:space:]' < "$DRIB_PORTFILE")"
# A fast local `hermes` this time: the dashboard is the only slow transport, so
# any overrun is attributable to it alone.
cat > "$TMP/bin/hermes" <<'SH'
#!/bin/sh
printf '%s\n' "$*" >> "$CALLS"
cat > /dev/null
SH
chmod +x "$TMP/bin/hermes"
printf 'tok-123\n' > "$HOME/.config/orchestratormaxxing/dashboard-token"
note7=$(python3 -c "import json;print(json.dumps({
  'hook_event_name':'Notification','session_id':'budget-2','cwd':'/tmp/miproyecto',
  'message':'dashboard que gotea'}))")
t0=$(python3 -c 'import time;print(int(time.time()*1000))')
out="$(printf '%s' "$note7" | DASHBOARD_URL="http://127.0.0.1:$DRIB_PORT" PATH="$BASEPATH" "$TOOL")" \
  || fail 'a dribbling dashboard must still exit 0'
t1=$(python3 -c 'import time;print(int(time.time()*1000))')
kill $DRIBBLE_PID 2>/dev/null || true; wait $DRIBBLE_PID 2>/dev/null || true
elapsed=$((t1 - t0))
[[ -z "$out" ]] || fail 'a dribbling dashboard must stay silent'
[[ "$elapsed" -lt 14000 ]] || fail "a dribbling dashboard must not outlive the hook timeout (took ${elapsed} ms)"
# It must be the cap that ended it, not a fast failure: a per-operation timeout
# of 5 s can only end this run by expiring, so the run has to have waited.
[[ "$elapsed" -ge 3000 ]] || fail "the dribbling POST must really be attempted (took only ${elapsed} ms)"
rm -f "$HOME/.config/orchestratormaxxing/dashboard-token"

# --- 15. _hard_deadline must not damage the process's signal state (lq-5f90ad15) ---
# The SIGALRM cap is the one part of this change that reaches outside its own
# call, so it gets assertions that do not depend on timing at all. Both were
# raised by cross-family critics of the cap, the first by two families
# independently, and both are cheap to get wrong and silent when wrong:
#   (a) the previous handler is restored even when arming the timer FAILS —
#       otherwise `_expire` stays installed process-wide and a later SIGALRM
#       raises TimeoutError at an arbitrary point instead of being ignored;
#   (b) an existing SIGALRM handler is left completely alone — suppressing a
#       parent's or a library's timeout to enforce ours is the same class of bug
#       this whole change exists to fix.
python3 - "$TOOL" <<'SIGGUARD' || fail '_hard_deadline must not damage process signal state'
import importlib.util, signal, sys
from importlib.machinery import SourceFileLoader

# The tool ships without a .py suffix, so it needs an explicit source loader.
loader = SourceFileLoader("adn", sys.argv[1])
adn = importlib.util.module_from_spec(importlib.util.spec_from_loader("adn", loader))
loader.exec_module(adn)

# (b) a pre-existing handler is untouched, and the block still runs.
sentinel = lambda *a: None
signal.signal(signal.SIGALRM, sentinel)
ran = False
with adn._hard_deadline(5.0):
    ran = True
    assert signal.getsignal(signal.SIGALRM) is sentinel, "existing SIGALRM handler was replaced"
assert ran, "the guarded block must still execute when the cap cannot be installed"
assert signal.getsignal(signal.SIGALRM) is sentinel, "existing SIGALRM handler not left intact"

# (a) restored after a normal run from the default handler.
signal.signal(signal.SIGALRM, signal.SIG_DFL)
with adn._hard_deadline(5.0):
    pass
assert signal.getsignal(signal.SIGALRM) == signal.SIG_DFL, "handler not restored after a clean exit"
assert signal.getitimer(signal.ITIMER_REAL)[0] == 0.0, "the timer was left armed"

# (a) restored even when arming the timer raises — the partial-install path.
real_setitimer = signal.setitimer
def boom(*a, **k):
    raise OSError("setitimer unavailable")
signal.setitimer = boom
try:
    with adn._hard_deadline(5.0):
        pass
finally:
    signal.setitimer = real_setitimer
assert signal.getsignal(signal.SIGALRM) == signal.SIG_DFL, \
    "handler leaked when arming the timer failed"

# and it does fire when it should: a block that overruns is cut, not allowed to run on.
signal.signal(signal.SIGALRM, signal.SIG_DFL)
import time
t0 = time.monotonic()
try:
    with adn._hard_deadline(0.3):
        time.sleep(5)
    raise AssertionError("the cap did not fire on an overrunning block")
except TimeoutError:
    pass
assert time.monotonic() - t0 < 2.0, "the cap fired far too late"
assert signal.getsignal(signal.SIGALRM) == signal.SIG_DFL, "handler not restored after the cap fired"
print("ok")
SIGGUARD

echo "agent-done-notify contract: PASS"
