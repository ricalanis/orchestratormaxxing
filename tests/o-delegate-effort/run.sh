#!/usr/bin/env bash
# Contract: `o delegate --effort LEVEL` bounds a stateful worker's reasoning
# budget ON THE WIRE (lq-aad4ca5a).
#
# The witness is the HTTP request body a real `opencode run` sends, captured by a
# loopback fake OpenAI-compatible endpoint. Nothing weaker counts: the provider
# accepts and ignores unknown keys (`{"think": false}`, measured 2026-08-26), so a
# config key that "looks right" proves nothing until it reaches the body.
#
#   C1  unset effort   → the agent request carries NO reasoning_effort (byte-identical default)
#   C2  --effort low   → the agent request carries reasoning_effort="low"
#   C3  a caller's OPENCODE_CONFIG_CONTENT is merged into, not replaced
#   C4  an unparseable caller OPENCODE_CONFIG_CONTENT refuses the turn (exit 2, no request)
#   C5  o delegate --effort <invalid> exits 2 before any session exists (validated by oll)
#   C6  dispatch forwards a bound level, forwards nothing for "unset", and REFUSES an
#       empty (failed/missing) binding instead of running unbounded
#   C7  oll --check-effort is the single closed-set validator
#   C8  o run-turn validates --effort at the injection point (exit 2, no request)
#   C5b a caller-override agent off Ollama Cloud refuses --effort (the set is Ollama's, measured)
#   C9  end to end: the REAL o delegate binds the option and the REAL reader forwards it
#       (stateful fake tmux; no option reader is stubbed, so the two literals cannot drift)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
O_SHELL_UNDER_TEST="${O_SHELL_UNDER_TEST:-$ROOT/shell/opencode-o.sh}"
# shellcheck source=../lib/precondition.sh
source "$ROOT/tests/lib/precondition.sh"
REAL_HOME="$HOME"
# OpenCode's own installer target; a minimal-PATH run must not skip an installed binary.
[[ -x "$REAL_HOME/.opencode/bin/opencode" ]] && ! command -v opencode >/dev/null 2>&1 \
  && PATH="$REAL_HOME/.opencode/bin:$PATH"
harness_need_cmd python3
harness_need_cmd opencode
harness_need_bounded_run
OC="$(command -v opencode)"

S="$(mktemp -d "${TMPDIR:-/tmp}/o-delegate-effort.XXXXXX")"
SRV_PID=""
cleanup() { [[ -n "$SRV_PID" ]] && kill "$SRV_PID" 2>/dev/null; rm -rf "$S"; }
trap cleanup EXIT
fail() { printf 'o-delegate-effort: %s\n' "$*" >&2; exit 1; }

# --- loopback fake endpoint: records every chat body (minus messages) --------
cat > "$S/srv.py" <<'PY'
import http.server, json, sys
out, portfile = sys.argv[1], sys.argv[2]
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200); self.send_header("content-type", "application/json"); self.end_headers()
        self.wfile.write(b'{"data":[{"id":"fake-model","object":"model"}]}')
    def do_POST(self):
        n = int(self.headers.get("content-length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        row = {k: v for k, v in body.items() if k not in ("messages", "tools")}
        row["has_tools"] = bool(body.get("tools"))
        with open(out, "a") as f:
            f.write(json.dumps(row) + "\n")
        chunk = {"id": "x", "object": "chat.completion.chunk", "created": 1, "model": "fake-model",
                 "choices": [{"index": 0, "delta": {"role": "assistant", "content": "ok"}, "finish_reason": None}]}
        done = {"id": "x", "object": "chat.completion.chunk", "created": 1, "model": "fake-model",
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
        self.send_response(200); self.send_header("content-type", "text/event-stream"); self.end_headers()
        self.wfile.write(("data: " + json.dumps(chunk) + "\n\ndata: " + json.dumps(done)
                          + "\n\ndata: [DONE]\n\n").encode())
s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
open(portfile, "w").write(str(s.server_address[1]))
s.serve_forever()
PY
python3 "$S/srv.py" "$S/bodies.jsonl" "$S/port" &
SRV_PID=$!
for _ in $(seq 1 50); do [[ -s "$S/port" ]] && break; sleep 0.1; done
[[ -s "$S/port" ]] || fail "fake endpoint did not start"
PORT="$(cat "$S/port")"

# --- isolated OpenCode home: one fake provider, one agent -------------------
export HOME="$S/home" XDG_CONFIG_HOME="$S/home/.config" XDG_DATA_HOME="$S/home/.local/share" \
       XDG_STATE_HOME="$S/home/.local/state" XDG_CACHE_HOME="$S/home/.cache" \
       OPENCODE_DISABLE_DEFAULT_PLUGINS=1 OPENCODE_PURE=1 ORCHESTRATORMAXXING_HARNESS_CHILD=1
unset OPENCODE_CONFIG OPENCODE_CONFIG_DIR OPENCODE_CONFIG_CONTENT
mkdir -p "$XDG_CONFIG_HOME/opencode" "$S/ws"
cat > "$XDG_CONFIG_HOME/opencode/opencode.json" <<JSON
{"\$schema":"https://opencode.ai/config.json",
 "provider":{"fake":{"npm":"@ai-sdk/openai-compatible",
   "options":{"baseURL":"http://127.0.0.1:$PORT/v1","apiKey":"fixture"},
   "models":{"fake-model":{"name":"fake"}}}},
 "agent":{"probe":{"model":"fake/fake-model","mode":"primary"}}}
JSON
printf 'say ok' > "$S/turn-1.prompt"

# One real turn through the launcher under test; prints its exit code.
run_turn() {
  : > "$S/bodies.jsonl"
  local rc=0
  local turn_dir
  turn_dir="$(mktemp -d "$S/effort-turn.XXXXXX")"
  printf 'say ok' > "$turn_dir/turn-1.prompt"
  ( cd "$S/ws" && PATH="$ROOT/bin:$PATH" harness_timeout 60 bash -c \
      'source "$1"; shift; _o_run_turn "$@"' _ "$O_SHELL_UNDER_TEST" \
      --agent probe --prompt-file "$turn_dir/turn-1.prompt" --timeout 50 "$@" ) >"$S/turn.log" 2>&1 || rc=$?
  echo "$rc"
}
# Field of the agent request (the one carrying tools), or <absent>/<no-agent-request>.
agent_field() {
  python3 - "$S/bodies.jsonl" "$1" <<'PY'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
agent = [r for r in rows if r.get("has_tools")]
if not agent:
    print("<no-agent-request>")
else:
    print(json.dumps(agent[-1][sys.argv[2]]) if sys.argv[2] in agent[-1] else "<absent>")
PY
}

# C1 — unset: no reasoning_effort anywhere, and the agent request did happen.
rc="$(run_turn)"
[[ "$rc" == 0 ]] || fail "C1 run-turn exit $rc: $(tail -n 5 "$S/turn.log")"
[[ "$(agent_field reasoning_effort)" == "<absent>" ]] \
  || fail "C1 unset effort must send no reasoning_effort, got $(agent_field reasoning_effort)"
grep -q '"reasoning_effort"' "$S/bodies.jsonl" && fail "C1 some request carried reasoning_effort with effort unset"

# C2 — --effort low reaches the wire.
rc="$(run_turn --effort low)"
[[ "$rc" == 0 ]] || fail "C2 run-turn exit $rc: $(tail -n 5 "$S/turn.log")"
[[ "$(agent_field reasoning_effort)" == '"low"' ]] \
  || fail "C2 --effort low must send reasoning_effort=\"low\", got $(agent_field reasoning_effort)"

# C3 — a caller's inline config survives the merge (unknown provider options are
# spread into the body by openai-compatible, so the marker is wire-observable).
rc="$(OPENCODE_CONFIG_CONTENT='{"agent":{"probe":{"cmaxMarker":"kept"}}}' run_turn --effort high)"
[[ "$rc" == 0 ]] || fail "C3 run-turn exit $rc: $(tail -n 5 "$S/turn.log")"
[[ "$(agent_field reasoning_effort)" == '"high"' ]] || fail "C3 effort lost in merge: $(agent_field reasoning_effort)"
[[ "$(agent_field cmaxMarker)" == '"kept"' ]] || fail "C3 caller OPENCODE_CONFIG_CONTENT was replaced, not merged"

# C4 — unparseable caller config refuses instead of silently dropping a side.
rc="$(OPENCODE_CONFIG_CONTENT='not json' run_turn --effort low)"
[[ "$rc" == 2 ]] || fail "C4 unparseable OPENCODE_CONFIG_CONTENT must exit 2, got $rc"
[[ ! -s "$S/bodies.jsonl" ]] || fail "C4 a refused turn still reached the provider"

# C8 — the injection point validates too; a bad level never reaches the provider.
rc="$(run_turn --effort bogus)"
[[ "$rc" == 2 ]] || fail "C8 o run-turn --effort bogus must exit 2, got $rc"
[[ ! -s "$S/bodies.jsonl" ]] || fail "C8 an invalid effort still reached the provider"

# --- C5/C6 use a fake tmux: they judge argument flow, not the transport -----
# harness-precondition: tmux stubbed — a fake tmux, never the real binary (C9, tests/harness-skip-protocol)
mkdir -p "$S/shim"
cat > "$S/shim/tmux" <<'SH'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$TMUX_CALL_LOG"
exit 0
SH
chmod +x "$S/shim/tmux"
export TMUX_CALL_LOG="$S/tmux-calls.log"

# C5 — an invalid effort is refused before any session or run-dir work.
: > "$TMUX_CALL_LOG"
rc=0
( cd "$S/ws" && PATH="$S/shim:$ROOT/bin:$PATH" bash -c 'source "$1"; shift; _o_delegate_worker "$@"' _ \
    "$O_SHELL_UNDER_TEST" effort-probe --profile bounded-code --effort minimal \
    --run-dir "$S/ws/.results/delegation/x" --json ) >"$S/c5.out" 2>&1 || rc=$?
[[ "$rc" == 2 ]] || fail "C5 invalid --effort must exit 2, got $rc: $(tail -n 3 "$S/c5.out")"
grep -q 'invalid_effort' "$S/c5.out" || fail "C5 refusal must be typed invalid_effort: $(tail -n 3 "$S/c5.out")"
[[ ! -s "$TMUX_CALL_LOG" ]] || fail "C5 a session was touched before the effort was validated"

# C5b — the closed set was measured on Ollama Cloud only; an override agent whose
# model is elsewhere must refuse --effort rather than send an unmeasured value.
: > "$TMUX_CALL_LOG"
rc=0
( cd "$S/ws" && PATH="$S/shim:$ROOT/bin:$PATH" bash -c 'source "$1"; shift; _o_delegate_worker "$@"' _ \
    "$O_SHELL_UNDER_TEST" effort-probe --agent probe --effort low \
    --run-dir "$S/ws/.results/delegation/x" --json ) >"$S/c5b.out" 2>&1 || rc=$?
[[ "$rc" == 2 ]] && grep -q 'unmeasured_effort_provider' "$S/c5b.out" \
  || fail "C5b off-Ollama override must refuse --effort (unmeasured_effort_provider), rc=$rc: $(tail -n 2 "$S/c5b.out")"
[[ ! -s "$TMUX_CALL_LOG" ]] || fail "C5b a session was touched before the provider was checked"
rc=0
( cd "$S/ws" && PATH="$S/shim:$ROOT/bin:$PATH" bash -c 'source "$1"; shift; _o_delegate_worker "$@"' _ \
    "$O_SHELL_UNDER_TEST" effort-probe --agent probe \
    --run-dir "$S/ws/.results/delegation/x" --json ) >"$S/c5b.out" 2>&1 || rc=$?
grep -q 'unmeasured_effort_provider' "$S/c5b.out" && fail "C5b the provider rule fired without --effort"

# C6 — the dispatch command carries the bound effort, nothing for "unset", and an
# empty binding is refused (no respawn) rather than dispatched unbounded.
submit_cmd() {
  : > "$TMUX_CALL_LOG"
  mkdir -p "$S/run"
  # Stub only the tmux-option readers; the command construction under test is real.
  local rc=0
  ( PATH="$S/shim:$PATH" BOUND_EFFORT="$1" BOUND_RUN_DIR="$S/run" bash -c '
      source "$1"
      _o_worker_option() {
        case "$2" in
          @orchestratormaxxing_run_dir) printf "%s" "$BOUND_RUN_DIR" ;;
          @orchestratormaxxing_turn) printf 1 ;;
          @orchestratormaxxing_effort) printf "%s" "$BOUND_EFFORT" ;;
        esac
      }
      _o_resolve_pane() { printf "%%1"; }
      _o_submit_run_turn opencode-probe probe "" "say ok"' _ "$O_SHELL_UNDER_TEST" ) \
    >"$S/c6.out" 2>&1 || rc=$?
  echo "rc=$rc $(tr '\n' ' ' < "$TMUX_CALL_LOG")"
}
calls="$(submit_cmd low)"
[[ "$calls" == "rc=0 "*"respawn-pane"*"--effort low"* ]] || fail "C6 bound effort not forwarded: $calls"
calls="$(submit_cmd unset)"
[[ "$calls" == "rc=0 "*"respawn-pane"* ]] || fail "C6 unset-bound submit did not dispatch: $calls"
[[ "$calls" != *"--effort"* ]] || fail "C6 unset-bound worker must forward no --effort: $calls"
calls="$(submit_cmd '')"
[[ "$calls" != "rc=0"* && "$calls" != *"respawn-pane"* ]] \
  || fail "C6 an empty effort binding must refuse dispatch, not run unbounded: $calls"
grep -q 'no effort binding' "$S/c6.out" || fail "C6 the refusal must say why (no effort binding): $(cat "$S/c6.out")"

# C9 — end to end through the real delegate, with a STATEFUL fake tmux so the
# option written by _o_delegate_worker is the option _o_submit_run_turn reads.
mkdir -p "$S/kv" "$S/e2e"
cat > "$S/kv/tmux" <<'PY'
#!/usr/bin/env python3
import json, os, sys
state_path = os.environ["TMUX_KV_STATE"]
try:
    st = json.load(open(state_path))
except (OSError, ValueError):
    st = {}
a = sys.argv[1:]
def target():
    t = a[a.index("-t") + 1] if "-t" in a else ""
    t = t.lstrip("=").rstrip(":")
    return next(iter(st), "") if t.startswith("%") else t
def save():
    json.dump(st, open(state_path, "w"))
cmd = a[0] if a else ""
if cmd == "has-session":
    sys.exit(0 if target() in st else 1)
if cmd == "new-session":
    st[a[a.index("-s") + 1]] = {}; save(); sys.exit(0)
if cmd == "kill-session":
    st.pop(target(), None); save(); sys.exit(0)
if cmd == "list-sessions":
    print("\n".join(st)); sys.exit(0)
if cmd == "set-option":
    rest = [x for x in a[1:] if x != "-t" and x != a[a.index("-t") + 1]]
    if target() not in st: sys.exit(1)
    st[target()][rest[0]] = rest[1]; save(); sys.exit(0)
if cmd == "show-options":
    val = st.get(target(), {}).get(a[-1])
    if val is None: sys.exit(1)
    print(val); sys.exit(0)
if cmd == "display-message":
    sys.exit(0) if a[-1] != "#{pane_id}" else (print("%1"), sys.exit(0 if target() in st else 1))
if cmd == "respawn-pane":
    open(os.environ["TMUX_CALL_LOG"], "a").write(" ".join(a) + "\n"); sys.exit(0)
sys.exit(0)
PY
chmod +x "$S/kv/tmux"
e2e_delegate() {  # <run-name> [extra args...] → prints "rc=<n> <json>"
  local run="$1"; shift
  mkdir -p "$S/e2e/.results/delegation/$run"
  printf 'Acceptance: hello.txt says hello.\n' > "$S/e2e/.results/delegation/$run/contract.md"
  printf '<!-- o-delegate-turn-1:begin -->\nWrite hello.txt containing hello.\n<!-- o-delegate-turn-1:end -->\n' \
    > "$S/e2e/.results/delegation/$run/brief.md"
  chmod 444 "$S/e2e/.results/delegation/$run/"{contract,brief}.md
  : > "$TMUX_CALL_LOG"
  local rc=0 out
  out="$(cd "$S/e2e" && PATH="$S/kv:$ROOT/bin:$PATH" TMUX_KV_STATE="$S/kv-state.json" bash -c \
      'source "$1"; shift; _o_delegate_worker "$@"' _ "$O_SHELL_UNDER_TEST" \
      "e2e-$run" --profile bounded-code --run-dir ".results/delegation/$run" --json "$@" 2>/dev/null)" || rc=$?
  echo "rc=$rc $(printf '%s' "$out" | tail -n 1)"
}
res="$(e2e_delegate r1 --effort LOW)"
[[ "$res" == 'rc=0 {"status":"sent"'* && "$res" == *'"effort":"low"'* ]] || fail "C9 delegate --effort LOW: $res"
grep -q 'respawn-pane.*--effort low' "$TMUX_CALL_LOG" || fail "C9 real binding was not forwarded: $(cat "$TMUX_CALL_LOG")"
res="$(e2e_delegate r2)"
[[ "$res" == 'rc=0 {"status":"sent"'* && "$res" == *'"effort":null'* ]] || fail "C9 delegate without --effort: $res"
grep -q 'respawn-pane' "$TMUX_CALL_LOG" || fail "C9 unset delegate did not dispatch"
grep -q -- '--effort' "$TMUX_CALL_LOG" && fail "C9 unset delegate forwarded an effort: $(cat "$TMUX_CALL_LOG")"

# C7 — oll owns the closed set.
[[ "$(PATH="$ROOT/bin:$PATH" oll --check-effort LOW </dev/null)" == low ]] || fail "C7 oll --check-effort LOW must print low"
for bad in minimal default ''; do
  if PATH="$ROOT/bin:$PATH" oll --check-effort "$bad" </dev/null >/dev/null 2>&1; then
    fail "C7 oll --check-effort '$bad' must exit nonzero"
  fi
done

echo "o-delegate-effort: PASS (C1-C9, opencode $("$OC" --version 2>/dev/null | head -n 1))"
