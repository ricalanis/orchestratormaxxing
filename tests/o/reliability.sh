#!/usr/bin/env bash
# Real tmux/process boundaries, no model calls. Reproduces the October 29 defects.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
. "$ROOT/tests/o/blocked-turn.sh"
SCRATCH="$(mktemp -d)"
RUN="$ROOT/.results/delegation/o-reliability-$$"
mkdir -p "$SCRATCH/bin" "$SCRATCH/tmux" "$RUN"
export TMUX_TMPDIR="$SCRATCH/tmux"
unset TMUX TMUX_PANE
# Keep the same tmux and Python when the fixture narrows PATH on macOS.
ln -s "$(command -v tmux)" "$SCRATCH/bin/tmux"
ln -s "$(command -v python3)" "$SCRATCH/bin/python3"
export PATH="$SCRATCH/bin:$ROOT/bin:/usr/bin:/bin"
export ORCHESTRATORMAXXING_O_SHELL="${O_SHELL_UNDER_TEST:-$ROOT/shell/opencode-o.sh}"
export O_TURN_TIMEOUT_SECONDS=20
export OPENCODE_FAKE_PROGRESS=1
export OPENCODE_ARGS_LOG="$SCRATCH/args.log"
ln -s "$ROOT/tests/o/fake-opencode.py" "$SCRATCH/bin/opencode"
cleanup() {
  "$ROOT/bin/o" close opencode-reliability --json >/dev/null 2>&1 || true
  tmux kill-server 2>/dev/null || true
  chmod -R u+w "$RUN" 2>/dev/null || true
  rm -rf "$SCRATCH" "$RUN"
}
trap cleanup EXIT
fail() { echo "o-reliability: $*" >&2; exit 1; }
printf 'A real bounded contract\n' > "$RUN/contract.md"
printf 'Work only in scope. PROGRESS_THREE_TOOLS\n' > "$RUN/brief.md"
chmod 444 "$RUN/brief.md"
set +e
bad="$($ROOT/bin/o delegate reliability --profile bounded-code --run-dir "$RUN" --json)"; rc=$?
set -e
[[ "$rc" == 2 && "$bad" == *'contract.md'* && "$bad" == *'writable'* && "$bad" == *'chmod'* ]] \
  || fail "writable contract detail: $bad"
chmod 444 "$RUN/contract.md"
chmod u+w "$RUN/brief.md"
: > "$RUN/brief.md"
chmod 444 "$RUN/brief.md"
set +e
bad="$($ROOT/bin/o delegate reliability --profile bounded-code --run-dir "$RUN" --json)"; rc=$?
set -e
[[ "$rc" == 2 && "$bad" == *'brief.md'* && "$bad" == *'empty'* ]] || fail "empty brief detail: $bad"
rm -f "$RUN/brief.md"
ln -s "$RUN/contract.md" "$RUN/brief.md"
set +e
bad="$($ROOT/bin/o delegate reliability --profile bounded-code --run-dir "$RUN" --json)"; rc=$?
set -e
[[ "$rc" == 2 && "$bad" == *'brief.md'* && "$bad" == *'symlink'* ]] || fail "symlink detail: $bad"
rm "$RUN/brief.md"
printf 'Work only in scope. PROGRESS_THREE_TOOLS\n' > "$RUN/brief.md"
chmod 444 "$RUN/brief.md"
chmod u+w "$RUN/brief.md"
printf '<!-- delegation-acceptance: root-judgment -->\nPaint a likeness.\n' > "$RUN/brief.md"
chmod 444 "$RUN/brief.md"
set +e
bad="$($ROOT/bin/o delegate reliability --profile bounded-code --run-dir "$RUN" --json)"; rc=$?
set -e
[[ "$rc" == 2 && "$bad" == *'Root judgment'* ]] || fail "subjective work was dispatched: $bad"
chmod u+w "$RUN/brief.md"
printf 'Work only in scope. PROGRESS_THREE_TOOLS\n' > "$RUN/brief.md"
chmod 444 "$RUN/brief.md"
# Refusal must happen before tmux or a run-dir claim; a refresh can then retry.
python3 - "$SCRATCH/unavailable.json" <<'PY'
import datetime,json,sys
json.dump({'fetched_at':datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
           'live_ids':['some-other-model']},open(sys.argv[1],'w'))
PY
set +e
bad="$(OLL_MODEL_CATALOG="$SCRATCH/unavailable.json" "$ROOT/bin/o" delegate reliability --profile bounded-code --run-dir "$RUN" --json)"; rc=$?
set -e
[[ "$rc" == 3 && "$bad" == *'model_unavailable'* ]] || fail "unavailable model dispatched: $bad"
[[ ! -d "$RUN/.delegation-started" ]] || fail 'failed preflight claimed the run directory'
! tmux has-session -t '=opencode-reliability' 2>/dev/null || fail 'refused work created a worker'
"$ROOT/bin/o" delegate reliability --profile bounded-code --run-dir "$RUN" --json >/dev/null
# The fake pauses after its three events: prove observation happens before finish.
seen=0
for ((i=0;i<40;i++)); do
  snap="$($ROOT/bin/o output opencode-reliability --lines 100 --json)"
  if [[ "$snap" == *'tool=read'* && "$snap" == *'tool=edit'* && "$snap" == *'tool=bash'* ]]; then seen=1; break; fi
  sleep 0.1
done
[[ "$seen" == 1 ]] || fail "live three-tool digest missing: $snap"
[[ "$snap" != *'PRIVATE_TOOL_SENTINEL'* ]] || fail 'tool arguments leaked into digest'
[[ ! -e "$RUN/binding.json" ]] || fail 'progress observed only after terminal completion'
start=$SECONDS
set +e
pending="$($ROOT/bin/o handoff opencode-reliability --no-wait --json)"; rc=$?
set -e
[[ "$rc" == 4 && "$pending" == *'"status":"pending"'* && $((SECONDS-start)) -lt 3 ]] \
  || fail "nonblocking handoff: rc=$rc $pending"
[[ ! -e "$RUN/output.md" ]] || fail 'pending published accepted-looking output'
[[ -s "$RUN/turn-1.events.jsonl" ]] || fail 'stream is not in the project run directory'
python3 - "$RUN/turn-1.events.jsonl" <<'PY'
import os,stat,sys
assert stat.S_IMODE(os.stat(sys.argv[1]).st_mode)==0o600, 'stream permissions are not private'
PY
"$ROOT/bin/o" handoff opencode-reliability --timeout 15 --json >/dev/null
[[ -s "$RUN/turn-1.events.jsonl" ]] || fail 'normal completion discarded stream'
# A stale installed agent model must not override the declared route on repairs.
grep -qF -- '--model ollama-cloud/deepseek-v4.1-flash:1214' "$SCRATCH/args.log" || fail 'declared model was not pinned on the command line'
"$ROOT/bin/o" send opencode-reliability --prompt NO_EVENT --json >/dev/null
turn_pid="$(blocked_turn_pid)" || fail 'blocked provider did not start'
[[ -s "$RUN/turn-2.pid" ]] || fail 'in-flight process id missing'
[[ -f "$RUN/turn-2.events.jsonl" ]] || fail 'in-flight stream missing'
"$ROOT/bin/o" close opencode-reliability --json >/dev/null
assert_turn_stopped "$turn_pid"
[[ ! -e "$RUN/turn-1.events.jsonl" ]] || fail 'close did not clean stream'
[[ ! -e "$RUN/turn-2.events.jsonl" ]] || fail 'interrupted close leaked stream'
printf 'o-reliability: PASS (file diagnostics, live tools, privacy, nonblocking handoff, stream lifecycle)\n'
