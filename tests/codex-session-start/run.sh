#!/usr/bin/env bash
# Root-authored contract for the bounded Codex SessionStart formatter.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TOOL="$ROOT/bin/codex-session-start"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/codex-session-start.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
FAKE="$TMP/bin"; mkdir -p "$FAKE"
LOG="$TMP/calls.log"; : > "$LOG"; export CODEX_START_TEST_LOG="$LOG"
fail(){ printf 'codex-session-start contract: %s\n' "$*" >&2; exit 1; }
pass(){ printf '  ok  %s\n' "$*"; }

[[ -x "$TOOL" ]] || fail 'formatter missing or not executable'

for tool in memoryctl mem-audit session-log; do
  printf '#!/bin/sh\necho forbidden >> "$CODEX_START_TEST_LOG"\n' > "$FAKE/$tool"
done
cat > "$FAKE/loop-tick" <<'SH'
#!/usr/bin/env bash
printf 'loop-tick %s\n' "$*" >> "$CODEX_START_TEST_LOG"
SH
cat > "$FAKE/loop-queue" <<'SH'
#!/usr/bin/env bash
printf 'loop-queue %s\n' "$*" >> "$CODEX_START_TEST_LOG"
case "$1 $2" in
  'status --json') printf '{"open":45,"claimed":2,"resolved":146,"total":193,"actionable":35}\n' ;;
  'list --json') printf '[{"id":"lq-first","status":"open"}]\n' ;;
  *) exit 2 ;;
esac
SH
chmod +x "$FAKE"/*

OUT="$TMP/out"
PATH="$FAKE:$PATH" "$TOOL" > "$OUT" || fail 'formatter returned non-zero'
python3 - "$OUT" <<'PY' || fail 'C1 output is not bounded valid UTF-8 with required state'
import pathlib, sys
b = pathlib.Path(sys.argv[1]).read_bytes()
assert len(b) <= 16384, len(b)
s = b.decode('utf-8')
for token in ('35 actionable', '45 open', '$orchestratormaxxing:self-improve', 'loop-queue list'):
    assert token in s, token
assert not any(x in s.lower() for x in ("memory", "session log", "changelog", "wip"))
PY
pass 'C1 output is valid UTF-8, <=16 KiB, and retains every required state signal'

[[ "$(grep -c '^loop-tick --kick --quiet$' "$LOG")" == 1 ]] \
  || fail 'C2 loop watcher did not run exactly once with --kick --quiet'
[[ "$(grep -c '^loop-queue status --json$' "$LOG")" == 1 ]] || fail 'C2 queue status call count'
! grep -q forbidden "$LOG" || fail 'C2 attempted automatic note retrieval'
pass 'C2 every startup dependency runs once and the watcher uses the non-blocking spelling'

: > "$LOG"
PATH="$FAKE:$PATH" SOLPLAN_CHILD=1 "$TOOL" > "$TMP/child"
[[ ! -s "$TMP/child" ]] || fail 'C3 planner child emitted startup context'
[[ ! -s "$LOG" ]] || fail 'C3 planner child invoked a startup dependency'
pass 'C3 SOLPLAN_CHILD is a complete silent no-op'

# Retain the UTF-8 budget even for malformed oversized queue data.
cat > "$FAKE/loop-queue" <<'SH'
#!/usr/bin/env python3
import json
print(json.dumps({"open": "界" * 10000}))
SH
PATH="$FAKE:$PATH" "$TOOL" > "$TMP/huge"
python3 - "$TMP/huge" <<'PY'
import pathlib, sys
data = pathlib.Path(sys.argv[1]).read_bytes()
assert 16000 < len(data) <= 16384 and "界" in data.decode()
PY
printf '#!/bin/sh\nexit 127\n' > "$FAKE/loop-queue"
PATH="$FAKE:$PATH" "$TOOL" > "$TMP/degraded" || fail 'C4 dependency failure broke startup'
python3 - "$TMP/degraded" <<'PY' || fail 'C4 degraded output invalid'
import pathlib, sys
b = pathlib.Path(sys.argv[1]).read_bytes(); s = b.decode('utf-8')
assert len(b) <= 16384
assert 'loop-queue' in s and ('unavailable' in s.lower() or 'failed' in s.lower())
PY
pass 'C4 dependency failure is bounded, named, and hook-safe'

python3 - "$ROOT/plugins/orchestratormaxxing/hooks/hooks.json" <<'PY' || fail 'C5 plugin hook shape'
import json, pathlib, sys
p = pathlib.Path(sys.argv[1]); hooks = json.loads(p.read_text())['hooks']
groups = hooks['SessionStart']
cmds = [h.get('command','') for g in groups for h in g.get('hooks',[])]
assert len(groups) == 2, groups
assert sum('codex-session-start' in c for c in cmds) == 1, cmds
assert sum('warp-agent-recovery' in c for c in cmds) == 1, cmds
for old in ('memoryctl', 'mem-audit', 'loop-queue', 'session-log tail'):
    assert not any(old in c for c in cmds), (old, cmds)
all_cmds = [h.get('command','') for gs in hooks.values() for g in gs for h in g.get('hooks',[])]
assert any('agent-guard" pre' in c for c in all_cmds)
assert any('agent-guard" post' in c for c in all_cmds)
PY
pass 'C5 plugin has one bounded visible hook and preserves lifecycle/security ownership'

grep -Fq 'bin/codex-session-start' "$ROOT/install.sh" || fail 'C6 formatter not copied by installer'
grep -Fq '"$BIN_DST/codex-session-start"' "$ROOT/install.sh" || fail 'C6 formatter not made executable'
pass 'C6 formatter is deployed by the public core installer'

printf 'codex-session-start contract: all cases passed\n'
