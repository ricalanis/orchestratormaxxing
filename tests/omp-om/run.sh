#!/usr/bin/env bash
# Contract for the `om` launcher (shell/omp-om.sh). Real private tmux server
# (TMUX_TMPDIR scratch, so the launcher's own bare tmux calls are exercised) and a
# recording `omp` stub on PATH — no model call. Runs in bash, and in zsh when present.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
. "$ROOT/tests/lib/precondition.sh"
harness_need_cmd tmux "omp-om: tmux"
SCRATCH="$(mktemp -d "${TMPDIR:-/tmp}/omp-om.XXXXXX")"
SCRATCH="$(cd "$SCRATCH" && pwd -P)"
export TMUX_TMPDIR="$SCRATCH/tmux"; mkdir -p "$TMUX_TMPDIR"
unset TMUX
FAKE_BIN="$SCRATCH/bin"; mkdir -p "$FAKE_BIN"
export OMP_LOG="$SCRATCH/omp.jsonl"
WORK="$SCRATCH/My Project"; mkdir -p "$WORK"

cleanup() {
  while IFS= read -r s; do
    [[ -n "$s" ]] && tmux kill-session -t "=$s" 2>/dev/null || true
  done < <(tmux list-sessions -F '#{session_name}' 2>/dev/null || true)
  rm -f /tmp/omp-omtest-*-output.jsonl
  rm -rf "$SCRATCH"
}
trap cleanup EXIT
fail() { printf 'omp-om contract: %s\n' "$*" >&2; exit 1; }

cat > "$FAKE_BIN/omp" <<'PY'
#!/usr/bin/env python3
import json, os, sys, time
with open(os.environ["OMP_LOG"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd()}) + "\n")
if "-p" in sys.argv[1:]:
    print("STUB-OK")
    sys.exit(0)
time.sleep(60)
PY
chmod +x "$FAKE_BIN/omp"
export PATH="$FAKE_BIN:$PATH"

last_argv() { python3 -c 'import json,sys;print(json.dumps(json.loads(open(sys.argv[1]).read().splitlines()[-1])["argv"]))' "$OMP_LOG"; }
wait_log() {  # wait until the stub has logged N lines
  local n="$1" i
  for i in $(seq 1 50); do
    [ -f "$OMP_LOG" ] && [ "$(wc -l < "$OMP_LOG")" -ge "$n" ] && return 0
    sleep 0.1
  done
  return 1
}

run_case() {  # run_case <shell>: every assertion below, in that shell
  local sh="$1" lines
  : > "$OMP_LOG"
  # M1: --detach creates exact `omp-<slug>` in the cwd, injects --approval-mode yolo
  # first, forwards argv literally, and prints the session name.
  out="$(cd "$WORK" && "$sh" -c '. "$1"; om omtest --detach --model @reasoning "lit eral"' s "$ROOT/shell/omp-om.sh" 2>/dev/null)"
  [ "$out" = "omp-omtest" ] || fail "[$sh] M1 --detach printed '$out'"
  tmux has-session -t "=omp-omtest" 2>/dev/null || fail "[$sh] M1 session omp-omtest missing"
  wait_log 1 || fail "[$sh] M1 omp never launched in the session"
  [ "$(last_argv)" = '["--approval-mode", "yolo", "--model", "@reasoning", "lit eral"]' ] \
    || fail "[$sh] M1 argv $(last_argv)"
  [ "$(tmux display-message -p -t '=omp-omtest:' '#{pane_current_path}')" = "$WORK" ] \
    || fail "[$sh] M1 session not started in the cwd"

  # M2: a second launch with the same name gets omp-omtest-2 (never reuses/prefix-matches).
  out="$(cd "$WORK" && "$sh" -c '. "$1"; om omtest --detach' s "$ROOT/shell/omp-om.sh" 2>/dev/null)"
  [ "$out" = "omp-omtest-2" ] || fail "[$sh] M2 second session named '$out'"

  # M3: the operator's own approval flag replaces the injected yolo.
  out="$(cd "$WORK" && "$sh" -c '. "$1"; om omtest-own --detach --approval-mode write' s "$ROOT/shell/omp-om.sh" 2>/dev/null)"
  wait_log 3 || fail "[$sh] M3 omp never launched"
  [ "$(last_argv)" = '["--approval-mode", "write"]' ] || fail "[$sh] M3 argv $(last_argv)"

  # M4: `om --prompt` is a one-shot print run with no tmux session.
  before="$(tmux list-sessions 2>/dev/null | wc -l)"
  out="$(cd "$WORK" && "$sh" -c '. "$1"; om --prompt "say hi"' s "$ROOT/shell/omp-om.sh")"
  [ "$out" = "STUB-OK" ] || fail "[$sh] M4 one-shot output '$out'"
  [ "$(last_argv)" = '["-p", "--approval-mode", "yolo", "say hi"]' ] || fail "[$sh] M4 argv $(last_argv)"
  [ "$(tmux list-sessions 2>/dev/null | wc -l)" = "$before" ] || fail "[$sh] M4 one-shot created a session"

  # M5: --headless runs `omp -p --mode json` detached with output in /tmp.
  (cd "$WORK" && "$sh" -c '. "$1"; om omtest-hl --headless --prompt "do X"' s "$ROOT/shell/omp-om.sh" >/dev/null)
  wait_log 5 || fail "[$sh] M5 headless omp never launched"
  [ "$(last_argv)" = '["-p", "--mode", "json", "--approval-mode", "yolo", "do X"]' ] || fail "[$sh] M5 argv $(last_argv)"
  for _ in $(seq 1 30); do [ -s /tmp/omp-omtest-hl-output.jsonl ] && break; sleep 0.1; done
  grep -q STUB-OK /tmp/omp-omtest-hl-output.jsonl || fail "[$sh] M5 headless output not captured"

  # M6: `om ls` lists only omp-* sessions; an exact name never prefix-matches.
  tmux new-session -d -s "codex-not-omp" sleep 60
  lines="$("$sh" -c '. "$1"; om ls' s "$ROOT/shell/omp-om.sh")"
  printf '%s\n' "$lines" | grep 'omp-omtest ' >/dev/null || fail "[$sh] M6 ls missing omp-omtest"
  ! printf '%s\n' "$lines" | grep 'codex-not-omp' >/dev/null || fail "[$sh] M6 ls listed a non-omp session"
  set +e
  lines="$("$sh" -c '. "$1"; om ls omtest-o' s "$ROOT/shell/omp-om.sh" 2>&1)"; rc=$?
  set -e
  [ "$rc" -ne 0 ] || fail "[$sh] M6 'om ls omtest-o' exited 0"
  printf '%s\n' "$lines" | grep "No session named 'omtest-o'" >/dev/null \
    || fail "[$sh] M6 'om ls omtest-o' prefix-matched instead of refusing: $lines"

  # M7: usage errors are exit 2; a missing omp is exit 127 and creates nothing.
  set +e
  "$sh" -c '. "$1"; om x --attach --detach' s "$ROOT/shell/omp-om.sh" >/dev/null 2>&1; rc1=$?
  "$sh" -c '. "$1"; om x -W bogus --detach' s "$ROOT/shell/omp-om.sh" >/dev/null 2>&1; rc2=$?
  PATH="/usr/bin:/bin" "$sh" -c '. "$1"; om nobin --detach' s "$ROOT/shell/omp-om.sh" >/dev/null 2>&1; rc3=$?
  set -e
  [ "$rc1" -eq 2 ] && [ "$rc2" -eq 2 ] || fail "[$sh] M7 usage exits $rc1/$rc2 (want 2/2)"
  [ "$rc3" -eq 127 ] || fail "[$sh] M7 missing omp exit $rc3 (want 127)"
  ! tmux has-session -t "=omp-nobin" 2>/dev/null || fail "[$sh] M7 session created without omp"

  while IFS= read -r s; do
    [[ -n "$s" ]] && tmux kill-session -t "=$s" 2>/dev/null || true
  done < <(tmux list-sessions -F '#{session_name}' 2>/dev/null || true)
  rm -f /tmp/omp-omtest-*-output.jsonl
}

run_case bash
ran="bash"
if command -v zsh >/dev/null 2>&1; then run_case zsh; ran="bash+zsh"; fi
printf 'omp-om contract: 7/7 PASS (%s)\n' "$ran"
