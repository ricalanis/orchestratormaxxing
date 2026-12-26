#!/usr/bin/env bash
# Proof of red for the attention-budget contract.
#
# Builds four named mutants of bin/attention-budget, each a one-line fault of
# the kind the contract exists to catch, and runs the contract against each.
# A mutant the contract still passes is a hole in the contract.
#
#   double-delivery   an event released exactly on time also stays held, so
#                     it is delivered again
#   drop-needs-input  a request is dropped when its session already has a
#                     pending event
#   hold-past-end     a held event is released an hour after its span ends
#   no-lock           the spool is read and rewritten without its lock, so two
#                     processes at once lose an event or deliver a digest twice
#
# The four runs go in parallel, each in its own scratch directory.
#
# Usage: mutants.sh <scratch-dir> [--show]   (--show prints each failing run)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SRC="$ROOT/bin/attention-budget"
OUT="${1:?scratch directory}"
SHOW="${2:-}"
mkdir -p "$OUT"

mutate() { # mutate <name> <exact old text> <new text>
  python3 - "$SRC" "$OUT/$1" "$2" "$3" <<'PY'
import sys
src, dst, old, new = sys.argv[1:5]
text = open(src, encoding="utf-8").read()
if text.count(old) != 1:
    sys.exit(f"mutant anchor not found exactly once: {old!r}")
open(dst, "w", encoding="utf-8").write(text.replace(old, new))
PY
}

mutate double-delivery \
  '    rest = [h for h in held if h["release_ts"] > now_ts]' \
  '    rest = [h for h in held if h["release_ts"] >= now_ts]'
mutate drop-needs-input \
  '    if event_id is not None:
        for item in pending:
            if isinstance(item, dict) and item.get("id") == event_id:' \
  '    if event_id is not None:
        for item in pending:
            if isinstance(item, dict) and (item.get("id") == event_id or (
                    kind == "needs_input" and item.get("session") == session)):'
mutate hold-past-end \
  '        hold_for = cap if remaining is None else min(remaining, cap)' \
  '        hold_for = cap if remaining is None else min(remaining + 3600, cap)'

mutate no-lock \
  '        fcntl.flock(handle, fcntl.LOCK_EX)' \
  '        pass'

NAMES="double-delivery drop-needs-input hold-past-end no-lock"
for name in $NAMES; do
  # A mutant may loop for ever. A run that outlives the limit counts as red.
  ( set +e
    ATTENTION_BUDGET_BIN="$OUT/$name" ATTENTION_BUDGET_SKIP_MUTANTS=1 \
      python3 - "$ROOT/tests/attention-budget/run.sh" "$OUT/$name.log" <<'PY'
import subprocess, sys
with open(sys.argv[2], "w") as log:
    try:
        code = subprocess.run([sys.argv[1]], stdout=log, stderr=subprocess.STDOUT,
                              timeout=40).returncode
    except subprocess.TimeoutExpired:
        log.write("  FAIL the contract did not finish in 40 seconds\n")
        code = 1
sys.exit(code)
PY
    echo $? > "$OUT/$name.rc" ) &
done
wait

# Red means a check of the contract failed. A run that left no result, or that
# exited non-zero without a failing check, is not proof of anything.
survived=0
for name in $NAMES; do
  code="$(cat "$OUT/$name.rc" 2>/dev/null || true)"
  fails="$(grep -c '^  FAIL' "$OUT/$name.log" 2>/dev/null || true)"
  if [[ "$code" == 0 ]]; then
    echo "SURVIVED $name"
    survived=1
  elif [[ -z "$code" || "${fails:-0}" == 0 ]]; then
    echo "UNKNOWN  $name (exit '${code}', no failing check: not counted as red)"
    survived=1
  else
    echo "killed   $name ($fails failing checks)"
    if [[ "$SHOW" == "--show" ]]; then
      echo "--- contract output against mutant: $name"
      grep -E '^  FAIL|contract:' "$OUT/$name.log" | sed 's/^/    /'
    fi
  fi
done
exit "$survived"
