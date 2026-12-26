#!/usr/bin/env bash
# Contract for bin/postmortem-mine: planted repeated fixes and decoys in a
# synthetic git repository and synthetic transcripts. No model call, no network,
# fixed dates. Asserts the recall and precision thresholds that were written
# down before the miner existed, and fails unless two named mutants that break
# the clustering fail those thresholds.
#
# POSTMORTEM_MINE=<path> runs the same assertions against another copy of the
# tool. That is how the red run was produced:
#   python3 tests/postmortem-miner/check.py --write-mutant MUT_UNIQUE_SIGNATURE bin/postmortem-mine "$TMPDIR/mutant"
#   POSTMORTEM_MINE="$TMPDIR/mutant" tests/postmortem-miner/run.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
source "$ROOT/tests/lib/precondition.sh"
harness_need_cmd python3
harness_need_cmd git
REAL="$ROOT/bin/postmortem-mine"
TOOL="${POSTMORTEM_MINE:-$REAL}"
SCRATCH="$(mktemp -d)"
trap 'rm -rf "$SCRATCH"' EXIT

if [[ ! -f "$TOOL" ]]; then
  echo "postmortem-miner FAIL: $TOOL does not exist"
  exit 1
fi
python3 "$ROOT/tests/postmortem-miner/build_fixture.py" "$SCRATCH/fx"
python3 "$ROOT/tests/postmortem-miner/check.py" "$TOOL" "$SCRATCH/fx" "$SCRATCH" "$REAL"

# The check extracted from the mined history runs under this contract's row in
# bin/harness-verify. It proves itself on fixtures first, then runs on this
# repository.
"$ROOT/tests/installer-sources/run.sh"
