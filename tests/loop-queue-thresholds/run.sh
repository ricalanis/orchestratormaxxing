#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# Contract: a misconfigured threshold falls back to the DEFAULT, never to silence —
# and the two knobs make that decision identically.
#
# WHY (measured 2026-09-21, lq-79585371). Both thresholds read their environment through
# `max(0, int(...))`, so a NEGATIVE value was silently coerced to 0 — which is the explicit
# off-switch. `LOOP_QUEUE_DORMANT_DAYS=-1` therefore turned dormancy off and
# `LOOP_QUEUE_STALE_CLAIM_DAYS=-1` turned stale-claim reporting off, indistinguishably from
# somebody asking for it, while `banana` correctly fell back to the default. The two
# unusable-value paths disagreed, and the one that disagreed chose silence: a typo in a
# scheduler unit disables the report the loop uses to notice its own backlog, and nothing says
# so. Measured before the fix on this repo's real queue: DAYS=-1 → dormant_days=0,
# stale_claim_days=0, actionable 7 → 28, dormant 21 → 0, stale_claimed 2 → 0.
#
# The rule this pins: `0` is the ONLY value that disables. Every other unusable value
# (negative, fractional, garbage, empty) falls back to the default, so a misconfiguration
# fails toward the loop still watching — the same direction both knobs' own comments already
# claim ("fail toward the loop noticing").
#
# SYMMETRY IS THE POINT, not a bonus case. The queue item was explicit that a one-sided patch
# is the real hazard: two clocks that read their environment differently drift apart and the
# next reader cannot know which rule applies. So every case below runs the SAME value table
# against BOTH knobs, and C4 asserts the two agree — that assertion is what a patch fixing
# only one of them fails.
#
# EFFECT, NOT JUST THE REPORTED NUMBER. Each case asserts the resulting dormant /
# stale_claimed COUNTS alongside `*_days`, because an implementation that reports 30 while
# computing with 0 would pass a number-only assertion.
#
# REAL BOUNDARY (Tier 1c): every case runs the real bin/loop-queue as a real subprocess
# against a real JSONL queue on disk. No stubs — the tool's own env reading is the thing
# under test, so mocking it would be a statement about the mock.
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
unset HARNESS_RESULTS_DIR
unset LOOP_QUEUE_DORMANT_DAYS LOOP_QUEUE_STALE_CLAIM_DAYS

[ -f "$ROOT/bin/loop-queue" ] || { echo "missing bin/loop-queue" >&2; exit 1; }

pass=0; fail=0
ok()  { pass=$((pass+1)); printf '  ok  %s  %s\n' "$1" "$2"; }
bad() { fail=$((fail+1)); printf '  FAIL %s  %s\n' "$1" "$2" >&2; }

Q() { env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$1" python3 "$ROOT/bin/loop-queue" "${@:2}"; }
ago() { python3 -c "
import sys,datetime
print((datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(days=float(sys.argv[1]))).strftime('%Y-%m-%dT%H:%M:%SZ'))
" "$1"; }
only_id() { Q "$1" list --status all --json | python3 -c "import json,sys;print(json.load(sys.stdin)[0]['id'])"; }

seed() {
  local d="$1" days="$2" flaw="$3"
  mkdir -p "$d"
  env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$d" LOOP_QUEUE_TS="$(ago "$days")" \
      python3 "$ROOT/bin/loop-queue" add --layer G --source manual "$flaw" >/dev/null
}

# One fixture serving BOTH knobs: an OPEN item aged 40d (dormant when dormancy is on) and a
# separate item CLAIMED 40d ago (stale when stale-claim is on). They must be different items —
# a claimed item is never dormant, so one item could only ever exercise one knob.
FIX="$TMP/queue"
seed "$FIX" 40 "open and undrained for forty days"
seed "$TMP/stage" 40 "claimed and held for forty days"
env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$TMP/stage" LOOP_QUEUE_TS="$(ago 40)" \
    python3 "$ROOT/bin/loop-queue" claim "$(only_id "$TMP/stage")" >/dev/null
cat "$TMP/stage"/*.jsonl >> "$FIX"/$(cd "$FIX" && ls *.jsonl | head -1)

# report: "<dormant_days> <stale_claim_days> <dormant> <stale_claimed>" under $1 as BOTH knobs
report() {
  LOOP_QUEUE_DORMANT_DAYS="$1" LOOP_QUEUE_STALE_CLAIM_DAYS="$1" \
    Q "$FIX" status --json \
    | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['dormant_days'],d['stale_claim_days'],d['dormant'],d['stale_claimed'])"
}

# ── C0: the fixture is live — with no knobs set at all, both notions fire ───
got="$(Q "$FIX" status --json | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['dormant_days'],d['stale_claim_days'],d['dormant'],d['stale_claimed'])")"
[ "$got" = "30 14 1 1" ] \
  && ok C0 "unset → defaults 30/14 and both notions fire (1 dormant, 1 stale claim)" \
  || bad C0 "fixture not live: got '$got', want '30 14 1 1' — every case below would be vacuous"

# ── C1: a NEGATIVE value falls back to the default, for BOTH knobs ─────────
# This is the measured defect: -1 used to read as an explicit 0.
for v in -1 -30 -99999; do
  got="$(report "$v")"
  [ "$got" = "30 14 1 1" ] \
    && ok "C1[$v]" "negative → default 30/14, both notions still fire" \
    || bad "C1[$v]" "negative silently changed behaviour: got '$got', want '30 14 1 1'"
done

# ── C2: every OTHER unusable value also falls back (the path that was already right) ──
# Kept as cases so a later refactor cannot fix the negative path by breaking this one.
# NB: deliberately NOT here — "５" (U+FF15). Python's int() accepts fullwidth digits, so it
# resolves to a plain 5, identically on both knobs. That is a valid non-negative integer by
# the only definition this tool has; asserting it must be rejected would be inventing a
# requirement and would narrow the accepted input set for no measured reason.
for v in banana 3.5 "" " " "1e3" "0x5"; do
  got="$(report "$v")"
  [ "$got" = "30 14 1 1" ] \
    && ok "C2[$v]" "unparseable → default 30/14, both notions still fire" \
    || bad "C2[$v]" "got '$got', want '30 14 1 1'"
done

# ── C3: 0 is the ONLY off-switch, and a positive value is honoured ─────────
got="$(report 0)"
[ "$got" = "0 0 0 0" ] \
  && ok C3 "an EXPLICIT 0 still disables both notions (the off-switch survives the fix)" \
  || bad C3 "off-switch broken: got '$got', want '0 0 0 0'"
got="$(report 90)"
[ "$got" = "90 90 0 0" ] \
  && ok C3b "90 is honoured by both knobs (40d item is under the threshold)" \
  || bad C3b "got '$got', want '90 90 0 0'"
got="$(report 7)"
[ "$got" = "7 7 1 1" ] \
  && ok C3c "7 is honoured by both knobs (40d item is over the threshold)" \
  || bad C3c "got '$got', want '7 7 1 1'"

# ── C4: SYMMETRY — the two knobs resolve every value the same way ──────────
# The divergence guard. A patch fixing only one knob passes C1 for that knob and fails here.
# Each knob is read ALONE (the other unset) so this cannot be satisfied by them sharing a
# single wrong global; the assertion is that each independently keeps its own default.
for v in -1 -30 banana 3.5 "" " "; do
  d_alone="$(LOOP_QUEUE_DORMANT_DAYS="$v" Q "$FIX" status --json \
    | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['dormant_days'],d['dormant'])")"
  s_alone="$(LOOP_QUEUE_STALE_CLAIM_DAYS="$v" Q "$FIX" status --json \
    | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['stale_claim_days'],d['stale_claimed'])")"
  if [ "$d_alone" = "30 1" ] && [ "$s_alone" = "14 1" ]; then
    ok "C4[$v]" "both knobs resolve '$v' to their own default, read independently"
  else
    bad "C4[$v]" "knobs diverge on '$v': dormant='$d_alone' (want '30 1'), stale='$s_alone' (want '14 1')"
  fi
done
# …and the off-switch is symmetric too: 0 on one knob must not disable the other.
d_alone="$(LOOP_QUEUE_DORMANT_DAYS=0 Q "$FIX" status --json \
  | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['dormant_days'],d['dormant'],d['stale_claim_days'],d['stale_claimed'])")"
[ "$d_alone" = "0 0 14 1" ] \
  && ok C4b "DORMANT_DAYS=0 disables dormancy ONLY — stale-claim keeps its default" \
  || bad C4b "one knob's off-switch leaked into the other: got '$d_alone', want '0 0 14 1'"
s_alone="$(LOOP_QUEUE_STALE_CLAIM_DAYS=0 Q "$FIX" status --json \
  | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['dormant_days'],d['dormant'],d['stale_claim_days'],d['stale_claimed'])")"
[ "$s_alone" = "30 1 0 0" ] \
  && ok C4c "STALE_CLAIM_DAYS=0 disables stale-claim ONLY — dormancy keeps its default" \
  || bad C4c "one knob's off-switch leaked into the other: got '$s_alone', want '30 1 0 0'"

# ── C5: the gate follows the effect, not just the report ───────────────────
# `status --gate` is what loop-tick reads. A negative value used to make the 40d item
# actionable again (dormancy off) and so could flip the gate; it must not.
LOOP_QUEUE_DORMANT_DAYS=-1 Q "$FIX" status --gate >/dev/null 2>&1; neg=$?
Q "$FIX" status --gate >/dev/null 2>&1; unset_rc=$?
[ "$neg" = "$unset_rc" ] \
  && ok C5 "a negative DORMANT_DAYS leaves the gate exit code unchanged ($neg)" \
  || bad C5 "negative value moved the gate: $neg vs $unset_rc unset"

# ── C6: the fallback is not silent either (adopted from both critics, 2026-09-21) ──
# Substituting the default quietly still leaves the operator believing their value is in
# force. The warning is the whole adopted finding, so it gets real assertions: it must reach
# STDERR (never stdout, or `status --json` stops being machine-parseable), it must NOT change
# the exit code (this is read on `--gate`, and taking the watcher down on a typo is the
# failure direction this contract exists to remove), and it must not fire on a good value.
err="$(LOOP_QUEUE_DORMANT_DAYS=-1 Q "$FIX" status 2>&1 >/dev/null)"
grep -q "LOOP_QUEUE_DORMANT_DAYS" <<<"$err" && grep -q "using the default 30d" <<<"$err" \
  && ok C6 "a rejected value is named on stderr with the default it fell back to" \
  || bad C6 "fallback was silent: stderr='$err'"
out="$(LOOP_QUEUE_DORMANT_DAYS=-1 Q "$FIX" status --json 2>/dev/null)"
python3 -c "import json,sys;json.loads(sys.argv[1])" "$out" 2>/dev/null \
  && ok C6b "…and stdout stays parseable JSON (the warning never leaks into it)" \
  || bad C6b "warning polluted stdout: $out"
LOOP_QUEUE_DORMANT_DAYS=-1 Q "$FIX" status --gate >/dev/null 2>&1; warned_rc=$?
Q "$FIX" status --gate >/dev/null 2>&1; base_rc=$?
[ "$warned_rc" = "$base_rc" ] \
  && ok C6c "…and warning never changes the gate exit code ($warned_rc) — it warns, not refuses" \
  || bad C6c "warning moved the gate: $warned_rc vs $base_rc"
# Once per knob per PROCESS, not once per internal call. This MUST run a path that reads the
# knob more than once or the assertion is vacuous: measured 2026-09-21, plain `status` reads
# each knob once while `status --json` reads it twice. The first draft used plain `status` and
# a mutation deleting the `_THRESHOLD_WARNED.add()` dedupe SURVIVED it — the case could not
# have failed. `--json` is the path under test for exactly that reason.
n="$(LOOP_QUEUE_DORMANT_DAYS=-1 Q "$FIX" status --json 2>&1 >/dev/null | grep -c "LOOP_QUEUE_DORMANT_DAYS")"
[ "$n" = 1 ] && ok C6d "warned exactly once per knob on a path that reads it twice (got $n)" \
  || bad C6d "warning repeated per internal call: $n lines"
m="$(LOOP_QUEUE_STALE_CLAIM_DAYS=-1 Q "$FIX" status --json 2>&1 >/dev/null | grep -c "LOOP_QUEUE_STALE_CLAIM_DAYS")"
[ "$m" = 1 ] && ok C6d2 "…and the other knob dedupes identically (got $m)" \
  || bad C6d2 "stale-claim warning repeated: $m lines"
err="$(LOOP_QUEUE_DORMANT_DAYS=45 Q "$FIX" status 2>&1 >/dev/null)"
grep -q "LOOP_QUEUE_DORMANT_DAYS" <<<"$err" \
  && bad C6e "a VALID value was warned about: $err" || ok C6e "a valid value is not warned about"
err="$(LOOP_QUEUE_DORMANT_DAYS=0 Q "$FIX" status 2>&1 >/dev/null)"
grep -q "LOOP_QUEUE_DORMANT_DAYS" <<<"$err" \
  && bad C6f "the deliberate off-switch was warned about: $err" \
  || ok C6f "an explicit 0 is a deliberate choice, not a misconfiguration"

printf '\nloop-queue-thresholds: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
