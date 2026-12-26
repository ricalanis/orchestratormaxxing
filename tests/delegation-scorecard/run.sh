#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
python3 "$ROOT/tests/delegation-scorecard/run.py"
bash "$ROOT/tests/delegation-scorecard/o.sh"
