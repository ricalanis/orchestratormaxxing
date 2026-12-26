#!/usr/bin/env bash
# Active-policy real tmux boundary; no provider or user-session access.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
. "$ROOT/tests/lib/precondition.sh"
harness_need_cmd tmux 'scorecard-o: tmux'
TMP="$(mktemp -d)"
RUN="$ROOT/.results/delegation/scorecard-o-$$"
mkdir -p "$TMP/bin" "$TMP/home" "$TMP/tmux" "$RUN"
export HOME="$TMP/home" TMUX_TMPDIR="$TMP/tmux" DELEGATE_SCORECARD_POLICY="$TMP/policy.json"
unset TMUX TMUX_PANE DELEGATE_SCORECARD_EXECUTING DELEGATE_SCORECARD_ATTEMPT DELEGATE_RUN_DIR
export PATH="$TMP/bin:$ROOT/bin:$PATH" ORCHESTRATORMAXXING_HARNESS_CHILD=1
export ORCHESTRATORMAXXING_O_SHELL="$ROOT/shell/opencode-o.sh" O_READY_TIMEOUT_SECONDS=5 O_TURN_TIMEOUT_SECONDS=5
cleanup() {
  tmux kill-server 2>/dev/null || true
  rm -rf "$TMP" "$RUN"
}
trap cleanup EXIT
python3 - "$ROOT/tests/o/fake-opencode.py" "$TMP/bin/opencode" <<'PY'
from pathlib import Path
import sys
s=Path(sys.argv[1]).read_text().replace('"reason": reason}', '"reason": reason, "tokens":{"input":10,"output":2,"cache":{"read":3,"write":0}}}')
p=Path(sys.argv[2]);p.write_text(s);p.chmod(0o755)
PY
# A resolvable custom agent avoids catalog/network discovery in this fixture.
mkdir -p "$HOME/.config/opencode"
printf '{"agent":{"fixture-coder":{"model":"ollama-cloud/fixture-model"}}}\n' > "$HOME/.config/opencode/opencode.json"
printf 'Return the fixed fixture response.\n' > "$RUN/brief.md"
printf 'The final output is the fixture response.\n' > "$RUN/contract.md"
chmod 444 "$RUN/brief.md" "$RUN/contract.md"
delegate-ledger scorecard init --id test --registry "$TMP/registry" >/dev/null
set +e
result="$(o delegate scorecard --agent fixture-coder --run-dir "$RUN" --json 2>/dev/null)"; rc=$?
set -e
[[ "$rc" == 3 && "$result" == *scorecard_refused* ]]
! tmux has-session -t '=opencode-scorecard' 2>/dev/null
delegate-ledger scorecard prepare --run-dir "$RUN" --task-id fixture:real --class bounded-code --kind production --max-wall-s 60 --max-root-s 30 --max-tokens 100 --max-attempts 1 >/dev/null
o delegate scorecard --agent fixture-coder --run-dir "$RUN" --json > "$TMP/launch.json"
o handoff opencode-scorecard --json > "$TMP/handoff.json"
set +e
o send opencode-scorecard --prompt 'repair' --json > "$TMP/repair.json" 2>/dev/null; rc=$?
set -e
[[ "$rc" == 3 ]]
grep -q scorecard_refused "$TMP/repair.json"
# Damage the card: closing still kills the worker and retains the measurement.
rm "$RUN/scorecard.json"
o close opencode-scorecard --json > "$TMP/close.json"
! tmux has-session -t '=opencode-scorecard' 2>/dev/null
delegate-ledger scorecard report > "$TMP/report.json"
python3 - "$TMP/report.json" <<'PY'
import json,sys
r=json.load(open(sys.argv[1]));assert r['enrolled']==1,r
c=r['tasks'][0];assert c['attempts']==1 and c['tokens']==15,c
assert c['outcome']=='pending' and c['attempt_outcomes']['completed']==1,c
PY
printf 'scorecard-o: PASS (admission, usage, retry cap, damaged-card cleanup)\n'
