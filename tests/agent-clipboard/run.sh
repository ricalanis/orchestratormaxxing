#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
. "$ROOT/tests/lib/precondition.sh"
harness_need_cmd tmux "agent-clipboard: tmux"
python3 "$ROOT/tests/agent-clipboard/contract.py" "${AGENT_CLIPBOARD_CONF:-$ROOT/shell/tmux.conf}"
