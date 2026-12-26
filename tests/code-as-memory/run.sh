#!/usr/bin/env bash
# Use the real tools in a disposable checkout. Check the filesystem as well as
# git status so an ignore rule alone cannot make this test pass.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
export HOME="$TMP/home" XDG_DATA_HOME="$TMP/data" XDG_STATE_HOME="$TMP/state"
export ORCHESTRATORMAXXING_FLEET_ENV="$TMP/missing" ORCHESTRATORMAXXING_LAN_PEER=""
unset HARNESS_MEMORY_DIR SESSION_LOG_DIR ORCHESTRATORMAXXING_MEMORY_DIR GIT_DIR GIT_WORK_TREE
mkdir -p "$HOME" "$TMP/repo/bin" "$TMP/repo/subdir" "$TMP/stubs"
cd "$TMP/repo"
git init -q
printf '#!/bin/sh\necho install >> "%s/installed"\n' "$TMP" > install.sh
printf '#!/bin/sh\necho called >> "%s/called"\nexit 1\n' "$TMP" > bin/memoryctl
chmod +x install.sh bin/memoryctl
git add .
git -c user.name=fixture -c user.email=test@example.invalid commit -qm seed
"$ROOT/bin/harness-sync" setup --no-pull >/dev/null
test -f "$TMP/installed" && test ! -e "$TMP/called" || exit 1
test ! -e "$HOME/.claude/projects"
cd subdir
for tool in memoryctl mem-audit session-log; do cp ../bin/memoryctl "$TMP/stubs/$tool"; done
for tool in loop-tick agent-tab-status warp-agent-event agent-done-notify; do
    printf '#!/bin/sh\nexit 0\n' > "$TMP/stubs/$tool"
done
printf '#!/bin/sh\necho "{}"\n' > "$TMP/stubs/loop-queue"
chmod +x "$TMP"/stubs/*
export PATH="$TMP/stubs:$PATH"
session() {
    "$ROOT/bin/codex-session-start" > "$TMP/start"
    grep -q 'Self-improve queue' "$TMP/start"
    echo '{}' | "$ROOT/bin/codex-stop-hook" > "$TMP/stop"
    test "$(cat "$TMP/stop")" = '{}'
    test ! -e "$TMP/called"
}
session
reject() { if "$@" > "$TMP/out" 2>&1; then echo "unexpected success: $*" >&2; exit 1; fi; }
ctl="$ROOT/bin/memoryctl"
log="$ROOT/bin/session-log"
reject "$ctl" init
reject "$log" changelog unwanted
reject "$ROOT/bin/memory-bridge-hermes.sh" --dry-run
ln -s "$TMP/repo" "$TMP/alias"
for dir in "$TMP/repo" "$TMP/alias"; do
    reject env HARNESS_MEMORY_DIR="$dir/.agents/memory" "$ctl" init
    reject env SESSION_LOG_DIR="$dir/docs" "$log" changelog unwanted
done
test ! -e ../.agents && test ! -e ../docs || exit 1
test -z "$(git status --porcelain -uall)"
# Existing private/native and old versioned files must not enable implicit recall.
native="$HOME/.claude/projects/$(pwd -P | tr / -)/memory"
mkdir -p "$native" ../.agents/memory ../docs
for file in "$native/MEMORY.md" ../.agents/memory/MEMORY.md ../docs/WIP.md ../docs/changelog.md; do
    echo retired > "$file"
done
git add -A :/
test -z "$("$ctl" brief)"
test -z "$("$log" tail)"
test -z "$("$ROOT/bin/mem-audit")"
session
export HARNESS_MEMORY_DIR="$TMP/notes" SESSION_LOG_DIR="$TMP/handoffs"
"$ctl" add example --description external --source fixture --body outside >/dev/null
brief="$("$ctl" brief)"
grep -q 'example: external' <<< "$brief"
"$log" changelog external >/dev/null
echo voluntary | "$log" wip set >/dev/null
tail_text="$("$log" tail)"
grep -q voluntary <<< "$tail_text"
session
git diff --exit-code
test -z "$(git ls-files --others --exclude-standard --full-name)"
test "$(cat "$native/MEMORY.md")" = retired
echo 'PASS: clean setup and sessions, ignored legacy context, explicit external notes only'
