#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# Contract: data-flow invariants of the double-charge kind, and the open rules.
#
# Each file under checks/ states ONE invariant about a side effect: it happens
# once, it is never reported done without happening, and only the right actor
# can cause it. A check drives the real tool or the real orchestrator function
# and then counts what was actually written (rows in a real SQLite file, lines
# in a real queue file); it never trusts a return value alone.
#
# Each file under rules/ states ONE candidate business rule that nobody has
# ratified yet, and records whether today's code violates it. A rule check is
# not a regression test: "reproduced" is an expected result. What this contract
# pins is the record. open-rules.json holds the status each rule check observed;
# the run fails when a check observes anything else, so a rule cannot be fixed,
# broken or made untestable without that file changing in the same commit.
#
# Real boundaries (Tier 1c): the orchestrator checks open a real SQLite file on
# disk; the race checks start real, separate processes against one file.
# No model call, no network, no credential, nothing outside the sandbox:
# HOME, TMPDIR and every store are redirected into a throwaway directory.
#
# The tree under test is $DFI_ROOT (default: this checkout). Pointing it at an
# export of the commit before a fix is how each check was proven red:
# prove-red.sh does that for every check and fails if any of them stays green.
#
#   run.sh                     run every invariant and every rule check
#   run.sh --only I03          run the invariant whose file name starts with i03
#   run.sh --only R07          run the rule check whose file name starts with r07
#   run.sh --rules-json FILE   also write each rule's status and figures to FILE
#   run.sh --count             print the number of invariants under test
#   run.sh --count-rules       print the number of rule checks
#   run.sh --list              print id and statement, one per line
#
# Exit 0 when every invariant holds and every rule's observed status is the one
# open-rules.json records. Exit 1 otherwise, naming the invariant or the rule.
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="${DFI_ROOT:-$(cd "$HERE/../.." && pwd)}"
CHECKS="$HERE/checks"
RULES="$HERE/rules"
OPEN_RULES="$HERE/open-rules.json"
PER_CHECK_TIMEOUT="${DFI_CHECK_TIMEOUT:-25}"
RULE_JOBS="${DFI_RULE_JOBS:-4}"

only=""; rules_json=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --count) ls "$CHECKS"/i[0-9]*.py 2>/dev/null | wc -l | tr -d ' '; exit 0 ;;
    --count-rules) ls "$RULES"/r[0-9]*.py 2>/dev/null | wc -l | tr -d ' '; exit 0 ;;
    --list)
      for f in "$CHECKS"/i[0-9]*.py; do
        printf '%s  %s\n' "$(basename "$f" .py | cut -d_ -f1 | tr a-z A-Z)" \
          "$(sed -n 's/^INVARIANT = "\(.*\)"$/\1/p' "$f" | head -1)"
      done
      for f in "$RULES"/r[0-9]*.py; do
        [ -e "$f" ] || continue
        printf '%s  %s\n' "$(basename "$f" .py | cut -d_ -f1 | tr a-z A-Z)" \
          "$(sed -n 's/^RULE = "\(.*\)"$/\1/p' "$f" | head -1)"
      done
      exit 0 ;;
    --only) only="$(printf '%s' "${2:-}" | tr A-Z a-z)"; shift ;;
    --rules-json) rules_json="${2:-}"; shift ;;
    *) printf 'usage: run.sh [--only I03|R07] [--rules-json FILE] | --count | --count-rules | --list\n' >&2
       exit 2 ;;
  esac
  shift
done

[ -d "$ROOT/bin" ] && [ -d "$ROOT/orchestrator" ] || {
  printf 'dataflow-invariants: %s is not a harness tree (no bin/ or orchestrator/)\n' "$ROOT" >&2
  exit 2
}

SBX="$(mktemp -d "${TMPDIR:-/tmp}/dfi.XXXXXX")"
trap 'rm -rf "$SBX"' EXIT
. "$HERE/../lib/precondition.sh"
harness_need_bounded_run
python="$(command -v python3)" || exit 1

# One sandbox per check. env -i: nothing from the caller's session (tokens,
# fleet config, live paths) reaches a check. TZ is pinned because several
# invariants and rules are day or month windows.
run_boxed() {  # run_boxed <file> <box>  -> output on stdout, exit code of the check
  mkdir -p "$2/home" "$2/tmp"
  # Resolve the bound before clearing PATH, including gtimeout or the Python fallback.
  harness_timeout "$PER_CHECK_TIMEOUT" env -i PATH="/usr/local/bin:/usr/bin:/bin" LANG=C.UTF-8 \
      HOME="$2/home" TMPDIR="$2/tmp" TZ="America/Mexico_City" \
      PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$HERE/lib" \
      DFI_ROOT="$ROOT" DFI_SBX="$2" TESTING=1 \
      ORCHESTRATORMAXXING_HARNESS_CHILD=1 \
      "$python" "$1" 2>&1
}

# ── invariants ───────────────────────────────────────────────────────────────
pass=0; fail=0; failed=""
for f in "$CHECKS"/i[0-9]*.py; do
  name="$(basename "$f" .py)"
  id="${name%%_*}"
  [ -n "$only" ] && [ "$id" != "$only" ] && continue
  out="$(run_boxed "$f" "$SBX/$name")"
  rc=$?
  if [ "$rc" -eq 0 ]; then
    pass=$((pass+1)); printf '  ok   %s\n' "$out" | tail -1
  else
    fail=$((fail+1)); failed="$failed $id"
    [ "$rc" -eq 124 ] && out="$out
TIMEOUT after ${PER_CHECK_TIMEOUT}s"
    printf '  FAIL %s (exit %s)\n' "$name" "$rc"
    printf '%s\n' "$out" | sed 's/^/       /'
  fi
done
total=$((pass+fail))

# ── rules ────────────────────────────────────────────────────────────────────
# Run concurrently (each check owns its sandbox and its SQLite files), report in
# order. The status logic lives in lib/rules_report.py.
rules_ran=0; rules_rc=0
RES="$SBX/rule-results"; mkdir -p "$RES"
for f in "$RULES"/r[0-9]*.py; do
  [ -e "$f" ] || continue
  name="$(basename "$f" .py)"
  id="${name%%_*}"
  [ -n "$only" ] && [ "$id" != "$only" ] && continue
  rules_ran=$((rules_ran+1))
  (
    run_boxed "$f" "$SBX/$name" >"$RES/$name.out"
    printf '%s\n' "$?" >"$RES/$name.rc"
  ) &
  while [ "$(jobs -rp | wc -l)" -ge "$RULE_JOBS" ]; do wait -n 2>/dev/null || break; done
done
wait
if [ "$rules_ran" -gt 0 ]; then
  report_args=("$RES" "$OPEN_RULES")
  [ -n "$only" ] && report_args+=(--only "$only")
  [ -n "$rules_json" ] && report_args+=(--json "$rules_json")
  rules_line="$(python3 "$HERE/lib/rules_report.py" "${report_args[@]}")"
  rules_rc=$?
  printf '%s\n' "$rules_line" | grep -v '^RULES ' || true
  rules_line="$(printf '%s\n' "$rules_line" | grep '^RULES ' | tail -1)"
fi

if [ "$((total+rules_ran))" -eq 0 ]; then
  printf 'dataflow-invariants: no check matched\n' >&2; exit 2
fi

status=0
if [ "$total" -gt 0 ]; then
  if [ "$fail" -eq 0 ]; then
    printf 'dataflow-invariants: PASS — %s/%s invariants hold (tree: %s)\n' "$pass" "$total" "$ROOT"
  else
    printf 'dataflow-invariants: FAIL — %s of %s invariants broken:%s (tree: %s)\n' \
      "$fail" "$total" "$failed" "$ROOT" >&2
    status=1
  fi
fi
if [ "$rules_ran" -gt 0 ]; then
  if [ "$rules_rc" -eq 0 ]; then
    printf 'dataflow-invariants: PASS — %s\n' "${rules_line#RULES }"
  else
    printf 'dataflow-invariants: FAIL — %s\n' "${rules_line#RULES }" >&2
    status=1
  fi
fi
exit "$status"
