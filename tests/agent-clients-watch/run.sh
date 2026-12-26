#!/usr/bin/env bash
# Hermetic contract for the agent-clients drift catcher in bin/harness-verify.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
exec python3 "$ROOT/tests/agent-clients-watch/run.py"
