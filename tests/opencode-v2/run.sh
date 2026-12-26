#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
python3 "$ROOT/tests/opencode-v2/test_compat.py" "$ROOT"
PATH="$ROOT/bin:$PATH" bun "$ROOT/tests/opencode-v2/test_plugins.mjs" "$ROOT"
