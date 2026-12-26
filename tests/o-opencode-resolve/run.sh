#!/usr/bin/env bash
# Contract: a delegated worker finds OpenCode's installer target, not only the
# caller's PATH (lq-d6806487, measured 2026-09-17).
#
# A worker pane inherits its CALLER's PATH. A non-interactive caller (Claude's
# Bash tool, systemd, cron) never sourced the rc line that adds ~/.opencode/bin,
# so `o run-turn` exited 127 one second after launch and `o handoff` waited out
# its whole timeout on a dead pane.
#
#   C1  opencode absent from PATH, installed at $HOME/.opencode/bin → that binary runs
#   C2  an exported OPENCODE_BIN is ignored (a host export must never bypass a PATH fake)
#   C3  a PATH opencode still wins over the installer target (precedence unchanged)
#   C4  nothing anywhere → exit 127 naming both places checked, no binary runs
#   C5  no launcher site resolves opencode through PATH alone any more
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
O_SHELL_UNDER_TEST="${O_SHELL_UNDER_TEST:-$ROOT/shell/opencode-o.sh}"
# shellcheck source=../lib/precondition.sh
source "$ROOT/tests/lib/precondition.sh"
harness_need_cmd python3
harness_need_bounded_run
BASH_BIN="$(command -v bash)"

S="$(mktemp -d "${TMPDIR:-/tmp}/o-opencode-resolve.XXXXXX")"
trap 'rm -rf "$S"' EXIT
fail() { printf 'o-opencode-resolve: %s\n' "$*" >&2; exit 1; }

# A PATH with the coreutils/python the runner needs and deliberately no opencode.
MIN_PATH="/usr/bin:/bin"
for d in ${MIN_PATH//:/ }; do
  if [[ -x "$d/opencode" ]]; then
    printf 'o-opencode-resolve: SKIP opencode is installed in %s, so C1 cannot hide it\n' "$d" >&2
    exit "$HARNESS_SKIP_EXIT"
  fi
done

# Scorecard admission is now a worker runtime dependency. Supply the REAL gate
# while still withholding OpenCode from PATH; no stub or policy bypass here.
mkdir -p "$S/support-bin"
ln -s "$ROOT/bin/delegate-ledger" "$S/support-bin/delegate-ledger"
MIN_PATH="$S/support-bin:$MIN_PATH"

# Fake opencode: records which copy ran, emits one terminal event, exits 0.
make_fake() {
  mkdir -p "$(dirname "$1")"
  cat > "$1" <<SH
#!/bin/sh
printf '%s\n' "$2" >> "$S/ran"
printf '%s\n' '{"type":"step_finish","sessionID":"ses_fake","part":{"messageID":"msg_1","reason":"stop"}}'
SH
  chmod +x "$1"
}
printf 'say ok' > "$S/turn-1.prompt"

# One turn through the launcher under test with an explicit environment; prints rc.
run_turn() {
  local home="$1" path="$2"; shift 2
  : > "$S/ran"
  local rc=0
  local turn_dir
  turn_dir="$(mktemp -d "$S/resolve-turn.XXXXXX")"
  printf 'say ok' > "$turn_dir/turn-1.prompt"
  ( cd "$S" && harness_timeout 30 env -i HOME="$home" PATH="$path" TMPDIR="$S" "$@" \
      "$BASH_BIN" -c 'source "$1"; shift; _o_run_turn "$@"' _ "$O_SHELL_UNDER_TEST" \
      --agent probe --prompt-file "$turn_dir/turn-1.prompt" --timeout 20 ) >"$S/turn.log" 2>&1 || rc=$?
  echo "$rc"
}

# C1 — installer target reached with no opencode on PATH.
make_fake "$S/h1/.opencode/bin/opencode" home
rc="$(run_turn "$S/h1" "$MIN_PATH")"
[[ "$rc" == 0 ]] || fail "C1 run-turn exit $rc with opencode only at \$HOME/.opencode/bin: $(tail -n 3 "$S/turn.log")"
[[ "$(cat "$S/ran")" == home ]] || fail "C1 expected the installer-target binary to run, ran: '$(cat "$S/ran")'"

# C2 — an exported OPENCODE_BIN (working or stale) changes nothing.
make_fake "$S/override/opencode" override
make_fake "$S/pathbin/opencode" path
rc="$(run_turn "$S/h1" "$S/pathbin:$MIN_PATH" OPENCODE_BIN="$S/override/opencode")"
[[ "$rc" == 0 ]] || fail "C2 run-turn exit $rc: $(tail -n 3 "$S/turn.log")"
[[ "$(cat "$S/ran")" == path ]] || fail "C2 an exported OPENCODE_BIN must not bypass the PATH binary, ran: '$(cat "$S/ran")'"
rc="$(run_turn "$S/h1" "$MIN_PATH" OPENCODE_BIN="$S/missing/opencode")"
[[ "$rc" == 0 && "$(cat "$S/ran")" == home ]] || fail "C2 a stale OPENCODE_BIN must not break resolution, rc=$rc ran: '$(cat "$S/ran")'"

# C3 — PATH still outranks the installer target.
rc="$(run_turn "$S/h1" "$S/pathbin:$MIN_PATH")"
[[ "$rc" == 0 ]] || fail "C3 run-turn exit $rc: $(tail -n 3 "$S/turn.log")"
[[ "$(cat "$S/ran")" == path ]] || fail "C3 PATH opencode must outrank \$HOME/.opencode/bin, ran: '$(cat "$S/ran")'"

# C4 — nothing installed: typed 127, actionable message, nothing ran.
mkdir -p "$S/h4"
rc="$(run_turn "$S/h4" "$MIN_PATH")"
[[ "$rc" == 127 ]] || fail "C4 missing opencode must exit 127, got $rc"
grep -q 'PATH or at ~/.opencode/bin' "$S/turn.log" || fail "C4 message must name both places checked: $(tail -n 3 "$S/turn.log")"
[[ ! -s "$S/ran" ]] || fail "C4 no binary may run"

# C5 — every launcher site goes through the shared resolver: the only PATH
# lookup left is the one inside _o_opencode_bin.
n="$(grep -c 'command -v opencode' "$O_SHELL_UNDER_TEST" || true)"
[[ "$n" == 1 ]] || fail "C5 expected exactly one PATH lookup (inside _o_opencode_bin), found $n: $(grep -n 'command -v opencode' "$O_SHELL_UNDER_TEST" | head -3)"

echo "o-opencode-resolve: C1-C5 ok"
