#!/usr/bin/env bash
# Contract: o handoff and o close see a DEAD worker pane (lq-b6a9dbca, measured
# live 2026-09-17).
#
# A delegated pane has remain-on-exit on. When `o run-turn` exits before it binds
# a terminal event (unresolvable opencode, bad args, a crash), no handoff.json can
# ever arrive: handoff used to wait out its whole timeout and report
# `readiness_failure pending=1` (a death misreported as in-flight), and close
# died silently under bin/o's `set -euo pipefail` on a glob with no turn pidfile.
# Crosses the real boundary: a private tmux server (TMUX_TMPDIR) and the real
# bin/o entry point under its own shell options.
#
#   C1  dead pane, nothing bound → handoff returns fast: worker_exited, exit status named, rc 4
#   C2  dead pane that bound a valid handoff before exiting → completed_retrievable, rc 0
#   C3  live pane still pending → unchanged: waits the timeout, readiness_failure
#   C4  close on a dead pane with no turn pidfile → closed, rc 0, session gone
#   C5  close never signals a dead pane's stale pane_pid (a reused PID is not ours)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
O_SHELL_UNDER_TEST="${O_SHELL_UNDER_TEST:-$ROOT/shell/opencode-o.sh}"
# shellcheck source=../lib/precondition.sh
source "$ROOT/tests/lib/precondition.sh"
harness_need_cmd tmux "o-dead-pane: tmux"
harness_need_cmd python3
BASH_BIN="$(command -v bash)"

S="$(mktemp -d "${TMPDIR:-/tmp}/o-dead-pane.XXXXXX")"
export TMUX_TMPDIR="$S"
unset TMUX
cleanup() {
  while IFS= read -r session; do
    [[ -n "$session" ]] && tmux kill-session -t "=$session" 2>/dev/null || true
  done < <(tmux list-sessions -F '#{session_name}' 2>/dev/null || true)
  rm -rf "$S"
}
trap cleanup EXIT
fail() { printf 'o-dead-pane: %s\n' "$*" >&2; exit 1; }

o() { ORCHESTRATORMAXXING_O_SHELL="$O_SHELL_UNDER_TEST" "$BASH_BIN" "$ROOT/bin/o" "$@"; }

# An owned run-transport worker whose pane runs CMD (remain-on-exit, as o delegate births it).
make_worker() {
  local sess="$1" cmd="$2" run="$S/$1"
  mkdir -p "$run"
  tmux new-session -d -s "$sess" 'tail -f /dev/null'
  tmux set-option -t "=$sess:" remain-on-exit on >/dev/null
  local kv
  for kv in "@orchestratormaxxing_delegated 1" "@orchestratormaxxing_run_dir $run" "@orchestratormaxxing_turn 1" \
            "@orchestratormaxxing_pending 1" "@orchestratormaxxing_transport run"; do
    # shellcheck disable=SC2086
    tmux set-option -t "=$sess:" $kv >/dev/null
  done
  tmux respawn-pane -k -t "=$sess:" "$cmd"
}
wait_dead() {
  local i
  for i in $(seq 1 50); do
    [[ "$(tmux display-message -p -t "=$1:" '#{pane_dead}' 2>/dev/null)" == 1 ]] && return 0
    sleep 0.1
  done
  fail "$1 pane never died (fixture)"
}

# C1 — death with nothing bound is reported as death, promptly.
make_worker opencode-dp1 'exit 127'
wait_dead opencode-dp1
start=$SECONDS; rc=0
out="$(o handoff opencode-dp1 --timeout 30 --json)" || rc=$?
took=$((SECONDS - start))
[[ "$took" -le 10 ]] || fail "C1 handoff on a dead pane took ${took}s of a 30s timeout: $out"
[[ "$rc" == 4 ]] || fail "C1 expected rc 4, got $rc: $out"
python3 -c 'import json,sys; d=json.loads(sys.argv[1]); assert d["status"]=="worker_exited", d; assert "127" in d["detail"], d' "$out" \
  || fail "C1 expected status worker_exited naming exit 127, got: $out"

# C2 — a pane that bound its terminal event and then exited is a normal completion.
make_worker opencode-dp2 'exit 0'
wait_dead opencode-dp2
python3 -c 'import json,sys; json.dump({"schema_version":1,"worker_session":"opencode-dp2","turn":1,
  "opencode_session_id":"ses_x","message_id":"msg_1","finish":"stop","error_code":"","text":"done"},open(sys.argv[1],"w"))' "$S/opencode-dp2/handoff.json"
rc=0; out="$(o handoff opencode-dp2 --timeout 5 --json)" || rc=$?
[[ "$rc" == 0 ]] || fail "C2 bound-then-exited worker must hand off, rc=$rc: $out"
python3 -c 'import json,sys; assert json.loads(sys.argv[1])["status"]=="completed_retrievable"' "$out" || fail "C2 got: $out"

# C3 — a live, still-pending pane keeps the old semantics.
make_worker opencode-dp3 'sleep 60'
rc=0; out="$(o handoff opencode-dp3 --timeout 1 --json)" || rc=$?
[[ "$rc" == 4 ]] || fail "C3 expected rc 4 on timeout, got $rc: $out"
python3 -c 'import json,sys; assert json.loads(sys.argv[1])["status"]=="readiness_failure"' "$out" || fail "C3 live pending pane must stay readiness_failure: $out"

# C4 — close a dead pane that never wrote a turn pidfile.
rc=0; out="$(o close opencode-dp1 --json 2>&1)" || rc=$?
[[ "$rc" == 0 ]] || fail "C4 close on a dead pane exited $rc: '$out'"
python3 -c 'import json,sys; assert json.loads(sys.argv[1])["status"]=="closed"' "$out" || fail "C4 got: '$out'"
tmux has-session -t "=opencode-dp1" 2>/dev/null && fail "C4 session survived close"

# C5 — the stale pane_pid of a dead pane is never signalled.
make_worker opencode-dp5 'exit 3'
wait_dead opencode-dp5
stale="$(tmux display-message -p -t "=opencode-dp5:" '#{pane_pid}')"
: > "$S/kills"
rc=0
O_KILL_LOG="$S/kills" "$BASH_BIN" -c 'set -euo pipefail; source "$1"
kill() { printf "%s\n" "$*" >> "$O_KILL_LOG"; builtin kill "$@"; }
_o_close_worker opencode-dp5 --json' _ "$O_SHELL_UNDER_TEST" >/dev/null 2>&1 || rc=$?
[[ -e "$S/kills" ]] || fail "C5 fixture: kill log vanished"
[[ "$rc" == 0 ]] || fail "C5 close exited $rc"
if grep -Eq -- "(^|[ -])$stale\$" "$S/kills"; then
  fail "C5 close signalled the dead pane's stale pid $stale: $(tr '\n' ';' < "$S/kills")"
fi

echo "o-dead-pane: C1-C5 ok"
