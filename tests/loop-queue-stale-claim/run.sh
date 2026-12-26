#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# Contract: a HELD flaw is reported — and holding one never moves the gate.
#
# WHY (measured 2026-09-21, lq-7875d05c). Dormancy bounded how long an OPEN item may
# PIN `--gate` at ACT. Nothing bounded the mirror case: a `claimed` item is excluded
# from `actionable` AND explicitly exempt from dormancy ("a round holds it"), so it
# left the gate with no floor under it and no report anywhere. That is not a rare
# corner — doctrine sends work there on purpose ("unattended stops at SELECT … leave
# the queue item claimed"). On this repo's own queue: 3 claims, the oldest untouched
# since 2026-07-15 (68d) and one (lq-5cf45065) tracking a harness-verify RED, while
# `status` printed `claimed=3` with no age, `list` drew no badge and loop-tick's tick
# line never named them. A round that parked a flaw and died was indistinguishable
# from a round still working.
#
# The fix is REPORTING ONLY, and that boundary IS the contract. Making a stale claim
# actionable would re-pin the gate with human-gated proposals no unattended round may
# ever commit — exactly the flaw dormancy removed. So the cases split in two:
#   VISIBLE      `list` badges the hold with its age; `status` counts it in its own
#                field (human + JSON); loop-tick carries it on the tick line, writes
#                it to the durable log, and says it in words on an IDLE tick.
#   INERT        `actionable`, the `--gate` exit code and the fire/no-fire decision
#                are byte-for-byte what they were. C3/C4/C10 exist to fail loudly if
#                a later change ever promotes a stale claim into a trigger.
#   MEASURED     an unmeasurable hold is reported STALE, the opposite of dormancy's
#                default — and deliberately: dormancy's dangerous direction is
#                silencing a real flaw, a claim's is a hold nobody sees. Both rules
#                fail toward the loop noticing.
#   TOUCHED      `claim --resume` restarts the clock; a round still working stays
#                fresh. `resolve` drops the hold entirely.
#   OFF-SWITCH   LOOP_QUEUE_STALE_CLAIM_DAYS=0 disables the notion entirely.
#
# REAL BOUNDARY (Tier 1c): every case runs the real bin/loop-queue as a real
# subprocess against a real JSONL queue on disk, and C10-C11 drive the real
# bin/loop-tick to a real exit code. Only harness-verify / mem-audit /
# harness-agent-run are stubs — they are what we need to drive to a chosen colour,
# and the agent-run stub is what proves a round was NOT fired.
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
unset HARNESS_RESULTS_DIR

[ -f "$ROOT/bin/loop-queue" ] || { echo "missing bin/loop-queue" >&2; exit 1; }
[ -f "$ROOT/bin/loop-tick" ]  || { echo "missing bin/loop-tick" >&2; exit 1; }

pass=0; fail=0
ok()  { pass=$((pass+1)); printf '  ok  %s  %s\n' "$1" "$2"; }
bad() { fail=$((fail+1)); printf '  FAIL %s  %s\n' "$1" "$2" >&2; }

Q() { env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$1" python3 "$ROOT/bin/loop-queue" "${@:2}"; }
ago() { python3 -c "
import sys,datetime
print((datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(days=float(sys.argv[1]))).strftime('%Y-%m-%dT%H:%M:%SZ'))
" "$1"; }
field() { Q "$1" status --json | python3 -c "import json,sys;print(json.load(sys.stdin)[sys.argv[1]])" "$2"; }
# id of the single item in a queue dir
only_id() { Q "$1" list --status all --json | python3 -c "import json,sys;print(json.load(sys.stdin)[0]['id'])"; }
# id of the item whose flaw text contains $2 — required whenever a dir holds more than one,
# since only_id always returns the first row and would silently re-target it
id_matching() {
  Q "$1" list --status all --json \
    | python3 -c "import json,sys;print(next(i['id'] for i in json.load(sys.stdin) if sys.argv[1] in i.get('flaw','')))" "$2"
}

# seed one OPEN item aged $2 days: $1=dir $2=days $3=flaw   (dormancy off unless a case wants it)
seed() {
  local d="$1" days="$2" flaw="$3"
  mkdir -p "$d"
  env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$d" LOOP_QUEUE_TS="$(ago "$days")" \
      python3 "$ROOT/bin/loop-queue" add --layer G --source manual "$flaw" >/dev/null
}
# seed an item enqueued $2 days ago and claimed $3 days ago: $1=dir $4=flaw
# The two clocks are SEPARATE arguments on purpose. A fixture that enqueues and claims at the
# same instant cannot tell `claimed_at` from `ts`, so every age assertion built on it passes
# just as well against an implementation reading the wrong clock (cross-family critic, C13).
seed_claimed_at() {
  local d="$1" born="$2" held="$3" flaw="$4"
  seed "$d" "$born" "$flaw"
  env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$d" LOOP_QUEUE_TS="$(ago "$held")" \
      python3 "$ROOT/bin/loop-queue" claim "$(only_id "$d")" >/dev/null
}
# the common case: enqueued and claimed the same number of days ago
seed_claimed() { seed_claimed_at "$1" "$2" "$2" "$3"; }

# ── C1: a fresh claim is held, not stale ────────────────────────────────────
d="$TMP/c1"; seed_claimed "$d" 2 "a round is working on this"
[ "$(field "$d" stale_claimed)" = 0 ] \
  && ok C1 "a 2d-old claim is not stale" || bad C1 "stale_claimed=$(field "$d" stale_claimed), want 0"
# NB: HERESTRING, never a pipe — `producer | grep -q` exits the producer on first match, so
# under `set -o pipefail` a PASSING assertion can return 141 (SIGPIPE) and read as a failure.
listing="$(Q "$d" list --status claimed 2>/dev/null)"
# The item must actually BE in the listing. Asserting only the ABSENCE of a badge is the
# signal-vs-artifact trap: a `list` that crashed prints nothing and "passes" the absence test.
# A mutation deleting cmd_list's `stale = ""` initializer does exactly that (NameError on the
# first non-stale row) and survived this contract until the measurement caught it.
grep -q "$(only_id "$d")" <<<"$listing" \
  && ok C1b0 "…and list actually printed the item (absence of a badge is not absence of output)" \
  || bad C1b0 "list produced no row for the item — an absence assertion below would be vacuous: $listing"
grep -q "STALE-CLAIM" <<<"$listing" \
  && bad C1b "a fresh claim wears a STALE-CLAIM badge" || ok C1b "fresh claim carries no badge"
got="$(Q "$d" status --json | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['stale_claim_oldest_days'],d['stale_claim_days'])")"
[ "$got" = "0 14" ] && ok C1c "no stale claim → oldest=0, and the default threshold is 14d" \
  || bad C1c "got '$got', want '0 14'"

# ── C2: a claim held past the threshold is reported, with its age ───────────
d="$TMP/c2"; seed_claimed "$d" 40 "parked at SELECT and never disposed"
[ "$(field "$d" stale_claimed)" = 1 ] \
  && ok C2 "a 40d-old claim is stale" || bad C2 "stale_claimed=$(field "$d" stale_claimed), want 1"
[ "$(field "$d" stale_claim_oldest_days)" = 40 ] \
  && ok C2b "status reports the measured hold age" || bad C2b "oldest=$(field "$d" stale_claim_oldest_days), want 40"
listing="$(Q "$d" list --status claimed 2>/dev/null)"
grep -q "STALE-CLAIM(40d)" <<<"$listing" \
  && ok C2c "list badges the hold with its age" || bad C2c "no badge in listing: $listing"
human="$(Q "$d" status 2>/dev/null)"
grep -q "stale_claimed=1" <<<"$human" \
  && ok C2d "the human status line names it (JSON is not the only surface)" || bad C2d "human line hides it: $human"

# ── C3: THE GATE DOES NOT MOVE — a stale claim is a nag, never a trigger ────
# This is the case that must fail if a later change ever promotes stale claims.
Q "$d" status --gate >/dev/null; rc=$?
[ "$rc" -eq 1 ] && ok C3 "a stale-claim-only queue is IDLE (rc=1), not ACT" || bad C3 "gate rc=$rc, want 1"
[ "$(field "$d" actionable)" = 0 ] \
  && ok C3b "a stale claim adds nothing to actionable" || bad C3b "actionable=$(field "$d" actionable), want 0"

# ── C4: the gate arithmetic is untouched beside real work ──────────────────
d="$TMP/c4"; seed_claimed "$d" 40 "old parked flaw"; seed "$d" 0 "today's real flaw"
got="$(Q "$d" status --json | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['actionable'],d['stale_claimed'],d['dormant'])")"
[ "$got" = "1 1 0" ] && ok C4 "one fresh flaw + one stale claim → actionable=1, stale_claimed=1" \
  || bad C4 "got '$got', want '1 1 0'"
Q "$d" status --gate >/dev/null; rc=$?
[ "$rc" -eq 0 ] && ok C4b "the fresh flaw still ACTs" || bad C4b "gate rc=$rc, want 0"

# ── C5: off-switch ─────────────────────────────────────────────────────────
d="$TMP/c5"; seed_claimed "$d" 90 "ancient claim"
got="$(LOOP_QUEUE_STALE_CLAIM_DAYS=0 Q "$d" status --json | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['stale_claimed'],d['stale_claim_days'])")"
[ "$got" = "0 0" ] && ok C5 "LOOP_QUEUE_STALE_CLAIM_DAYS=0 disables the notion" || bad C5 "got '$got', want '0 0'"
listing="$(LOOP_QUEUE_STALE_CLAIM_DAYS=0 Q "$d" list --status claimed 2>/dev/null)"
grep -q "STALE-CLAIM" <<<"$listing" \
  && bad C5b "the off-switch left the badge on" || ok C5b "the off-switch silences list too"
# a garbage threshold falls back to the default rather than crashing or disabling
got="$(LOOP_QUEUE_STALE_CLAIM_DAYS=banana Q "$d" status --json | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['stale_claimed'],d['stale_claim_days'])")"
[ "$got" = "1 14" ] && ok C5c "an unparseable threshold falls back to 14d, never to silence" \
  || bad C5c "got '$got', want '1 14'"

# ── C6: --resume restarts the clock (a round still working stays fresh) ────
d="$TMP/c6"; seed_claimed "$d" 40 "long-running round"
[ "$(field "$d" stale_claimed)" = 1 ] || bad C6pre "fixture is not stale before the resume"
Q "$d" claim "$(only_id "$d")" --resume >/dev/null
[ "$(field "$d" stale_claimed)" = 0 ] \
  && ok C6 "claim --resume re-stamps the hold and clears the badge" || bad C6 "resume did not restart the clock"
# …and the clock RESTARTS rather than being switched off: a resumed hold goes stale again.
# Without this, an implementation that clears the flag permanently on resume would pass C6.
d="$TMP/c6b"; seed_claimed "$d" 40 "held, resumed, then parked again"
env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$d" LOOP_QUEUE_TS="$(ago 20)" \
    python3 "$ROOT/bin/loop-queue" claim "$(only_id "$d")" --resume >/dev/null
got="$(Q "$d" status --json | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['stale_claimed'],d['stale_claim_oldest_days'])")"
[ "$got" = "1 20" ] \
  && ok C6b "a hold resumed 20d ago is stale again, timed from the RESUME" \
  || bad C6b "got '$got', want '1 20' — resume switched the clock off instead of restarting it"

# ── C7: an unmeasurable hold fails LOUD (reported stale, never silent) ─────
# A pre-`claimed_at` item is exactly this shape in the real queue (lq-ae2fea2e, lq-5cf45065).
# It also carries a RECENT `ts`, which is the case that matters: the first draft fell back to
# `ts` here and reported a fresh, plausible, measured hold — silently not stale. If a future
# change reinstates that fallback, this case goes red.
d="$TMP/c7"; seed_claimed "$d" 40 "claimed before claimed_at existed"
python3 - "$d/loop-queue.jsonl" <<'PY'
import json, sys, datetime
p = sys.argv[1]
fresh = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
rows = [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
for r in rows:
    r.pop("claimed_at", None)
    r["ts"] = fresh          # a recent FLAW stamp must not be mistaken for a recent HOLD
open(p, "w", encoding="utf-8").write("".join(json.dumps(r) + "\n" for r in rows))
PY
[ "$(field "$d" stale_claimed)" = 1 ] \
  && ok C7 "a hold with no claim stamp is REPORTED stale even when ts is fresh" \
  || bad C7 "stale_claimed=$(field "$d" stale_claimed), want 1 — the ts fallback is back"
listing="$(Q "$d" list --status claimed 2>/dev/null)"
grep -q "STALE-CLAIM(?d)" <<<"$listing" \
  && ok C7b "list says the age is unknown rather than inventing one" || bad C7b "no (?d) badge: $listing"
[ "$(field "$d" stale_claim_oldest_days)" = 0 ] \
  && ok C7c "an unmeasurable age never fabricates a number for oldest_days" \
  || bad C7c "oldest=$(field "$d" stale_claim_oldest_days), want 0"
[ "$(field "$d" stale_claim_unmeasurable)" = 1 ] \
  && ok C7e "…and a 0 oldest is explained by its own count, not left ambiguous" \
  || bad C7e "unmeasurable=$(field "$d" stale_claim_unmeasurable), want 1"
Q "$d" status --gate >/dev/null; rc=$?
[ "$rc" -eq 1 ] && ok C7d "even the loud case does not move the gate" || bad C7d "gate rc=$rc, want 1"
# an outright unparseable stamp is the same loud answer, never a crash
d="$TMP/c7f"; seed_claimed "$d" 40 "garbage claim stamp"
python3 - "$d/loop-queue.jsonl" <<'PY'
import json, sys
p = sys.argv[1]
rows = [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
for r in rows:
    r["claimed_at"] = "not-a-timestamp"
open(p, "w", encoding="utf-8").write("".join(json.dumps(r) + "\n" for r in rows))
PY
[ "$(field "$d" stale_claimed)" = 1 ] \
  && ok C7f "an unparseable claim stamp is stale, and does not crash the tool" \
  || bad C7f "stale_claimed=$(field "$d" stale_claimed), want 1"

# ── C7g: a MIXED queue — one timed stale hold beside an untimeable one ─────
# Both counters must stay independent. With only untimeable holds the two arithmetics
# `len(all) - len(measured)` and `len(all) + len(measured)` agree (measured is empty), so a
# mutation between them survived until a case carried both kinds at once.
d="$TMP/c7g"; seed_claimed "$d" 40 "a timed stale hold"
seed "$d" 30 "an untimeable stale hold"
env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$d" LOOP_QUEUE_TS="$(ago 30)" \
    python3 "$ROOT/bin/loop-queue" claim "$(id_matching "$d" untimeable)" >/dev/null
python3 - "$d/loop-queue.jsonl" <<'PY'
import json, sys
p = sys.argv[1]
rows = [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
for r in rows:
    if "untimeable" in r.get("flaw", ""):
        r.pop("claimed_at", None)
open(p, "w", encoding="utf-8").write("".join(json.dumps(r) + "\n" for r in rows))
PY
got="$(Q "$d" status --json | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['stale_claimed'],d['stale_claim_unmeasurable'],d['stale_claim_oldest_days'])")"
[ "$got" = "2 1 40" ] \
  && ok C7g "mixed holds: 2 stale, 1 untimeable, oldest measured = 40d" \
  || bad C7g "got '$got', want '2 1 40'"

# ── C8: no cross-contamination with dormancy ───────────────────────────────
d="$TMP/c8"; seed "$d" 40 "an OPEN 40d flaw"
got="$(Q "$d" status --json | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['dormant'],d['stale_claimed'])")"
[ "$got" = "1 0" ] && ok C8 "an old OPEN item is dormant, never a stale claim" || bad C8 "got '$got', want '1 0'"
d="$TMP/c8b"; seed_claimed "$d" 40 "an old CLAIMED flaw"
got="$(Q "$d" status --json | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['dormant'],d['stale_claimed'])")"
[ "$got" = "0 1" ] && ok C8b "an old CLAIMED item is a stale claim, never dormant" || bad C8b "got '$got', want '0 1'"

# ── C8c: the boundary is inclusive and one second matters ──────────────────
d="$TMP/c8c"; seed_claimed "$d" 14 "exactly at the threshold"
[ "$(field "$d" stale_claimed)" = 1 ] && ok C8c "age == threshold is stale (inclusive)" \
  || bad C8c "boundary exclusive: stale_claimed=$(field "$d" stale_claimed), want 1"
d="$TMP/c8d"; seed_claimed "$d" 13.999 "one second under"
[ "$(field "$d" stale_claimed)" = 0 ] && ok C8d "one second under the threshold is not stale" \
  || bad C8d "stale_claimed=$(field "$d" stale_claimed), want 0"
# `list` must use the SAME boundary as `status`, or the badge and the count disagree at the
# edge. Measured: a `>=` → `>` mutation in cmd_list alone survived every case above.
d="$TMP/c8e"; seed_claimed "$d" 14 "exactly at the threshold, as listed"
listing="$(Q "$d" list --status claimed 2>/dev/null)"
grep -q "STALE-CLAIM(14d)" <<<"$listing" \
  && ok C8e "list badges at exactly the threshold, agreeing with status" \
  || bad C8e "list boundary disagrees with status: $listing"

# ── C9: disposing the hold clears it ───────────────────────────────────────
d="$TMP/c9"; seed_claimed "$d" 40 "parked flaw finally disposed"
Q "$d" resolve "$(only_id "$d")" --round 2026-09-21 >/dev/null
[ "$(field "$d" stale_claimed)" = 0 ] \
  && ok C9 "resolve drops the hold out of stale_claimed" || bad C9 "resolve left a stale claim behind"

# ── loop-tick fixture (real tick, stubbed watchers) ────────────────────────
mk_repo() {
  local repo="$TMP/$1"; mkdir -p "$repo/bin" "$repo/knowledge" "$repo/.results"
  git -C "$repo" init -q 2>/dev/null
  git -C "$repo" config user.email t@t 2>/dev/null; git -C "$repo" config user.name t 2>/dev/null
  cat > "$repo/bin/harness-verify" <<'PY'
#!/usr/bin/env python3
import json
print(json.dumps({"errors": 0, "warnings": 0, "inconclusive": 0, "issues": [], "contract_results": []}))
PY
  cat > "$repo/bin/mem-audit" <<'PY2'
#!/usr/bin/env python3
import json
print(json.dumps({"files": 0, "stale": 0, "issues": []}))
PY2
  cat > "$repo/bin/harness-agent-run" <<SH
#!/bin/sh
echo fired >> "$repo/agent-run.log"
SH
  cp -p "$ROOT/bin/loop-queue" "$repo/bin/loop-queue"
  chmod +x "$repo/bin/harness-verify" "$repo/bin/mem-audit" "$repo/bin/harness-agent-run" "$repo/bin/loop-queue"
  printf '%s' "$repo"
}
# sets TICK_OUT / TICK_RC (never called in a subshell — rc must survive)
tick() {
  TICK_OUT="$( cd "$1" && rm -f "$1/.results/watch-stamp.json" \
        && env -u ORCHESTRATORMAXXING_HARNESS_CHILD python3 "$ROOT/bin/loop-tick" --gate 2>&1 )"
  TICK_RC=$?
}
full_tick() {
  TICK_OUT="$( cd "$1" && rm -f "$1/.results/watch-stamp.json" \
        && env -u ORCHESTRATORMAXXING_HARNESS_CHILD python3 "$ROOT/bin/loop-tick" 2>&1 )"
  TICK_RC=$?
}

# ── C10: a stale-claim-only queue is IDLE, and the tick SAYS why ───────────
repo="$(mk_repo c10)"; seed_claimed "$repo/knowledge" 40 "parked at SELECT, never disposed"
tick "$repo"; out="$TICK_OUT"
[ "$TICK_RC" -eq 1 ] && ok C10 "stale-claim-only queue: tick is IDLE (rc=1)" || bad C10 "tick rc=$TICK_RC, want 1"
grep -q "stale_claimed=1" <<<"$out" \
  && ok C10b "tick line carries stale_claimed=1" || bad C10b "tick line hides the hold: $out"
grep -qi "never came back" <<<"$out" \
  && ok C10c "IDLE-because-held tick names it in words" || bad C10c "no stale-claim nag: $out"
# The nag must offer all three dispositions. Naming only "dispose or reopen" reads as an
# instruction to abandon work that may still be owed a decision (cross-family critic).
grep -q -- "--resume" <<<"$out" \
  && ok C10f "…and names keeping the hold (claim --resume), not only disposing of it" \
  || bad C10f "the nag pushes disposal without offering --resume: $out"
if grep -q "IDLE | open=0 stale_claimed=1" "$repo/knowledge/loop-tick.log" 2>/dev/null; then
  ok C10d "the durable tick log records the hold (the cross-tick trail)"
else
  bad C10d "tick log lost it: $(cat "$repo/knowledge/loop-tick.log" 2>/dev/null)"
fi
# …and the behaviour that must NOT change: no round fires off a held flaw.
repo="$(mk_repo c10e)"; seed_claimed "$repo/knowledge" 40 "parked at SELECT, never disposed"
full_tick "$repo"
[ ! -f "$repo/agent-run.log" ] && ok C10e "a stale claim fires NO round (real runner path)" \
  || bad C10e "a round fired off a held flaw: $TICK_OUT"

# ── C11: a fresh flaw beside a stale claim still ACTs and still fires ──────
repo="$(mk_repo c11)"; seed_claimed "$repo/knowledge" 40 "old parked flaw"
seed "$repo/knowledge" 0 "today's real flaw"
tick "$repo"; out="$TICK_OUT"
[ "$TICK_RC" -eq 0 ] && ok C11 "a fresh flaw beside a stale claim still ACTs" || bad C11 "tick rc=$TICK_RC, want 0"
grep -q "ACT | open=1 stale_claimed=1" <<<"$out" \
  && ok C11b "tick line separates today's work from the hold" || bad C11b "bad ACT line: $out"
repo="$(mk_repo c11c)"; seed_claimed "$repo/knowledge" 40 "old parked flaw"
seed "$repo/knowledge" 0 "today's real flaw"
full_tick "$repo"
[ -f "$repo/agent-run.log" ] && ok C11c "control: the fresh flaw still fires a round" \
  || bad C11c "control failed — the stub runner never ran (C10e would be vacuous): $TICK_OUT"

# ── C12: a clean queue says nothing at all (no phantom suffix or nag) ──────
repo="$(mk_repo c12)"; seed "$repo/knowledge" 0 "today's real flaw"
tick "$repo"; out="$TICK_OUT"
grep -q "stale_claimed" <<<"$out" \
  && bad C12 "a queue with no claims still printed a stale_claimed suffix: $out" \
  || ok C12 "no claims → the tick line is unchanged"

# ── C13: the measured clock is the HOLD's, not the flaw's ──────────────────
# Divergent stamps. Without these, every age case above passes just as well against an
# implementation reading `ts`, and the whole feature would be the enqueue age in a costume.
d="$TMP/c13"; seed_claimed_at "$d" 60 2 "enqueued long ago, claimed two days ago"
[ "$(field "$d" stale_claimed)" = 0 ] \
  && ok C13 "a 60d-old flaw claimed 2d ago is NOT stale (ts is not the hold clock)" \
  || bad C13 "stale_claimed=$(field "$d" stale_claimed), want 0 — the flaw's age leaked in"
d="$TMP/c13b"; seed_claimed_at "$d" 60 20 "enqueued 60d ago, held 20d"
got="$(Q "$d" status --json | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['stale_claimed'],d['stale_claim_oldest_days'])")"
[ "$got" = "1 20" ] && ok C13b "the reported age is the 20d hold, never the 60d enqueue" \
  || bad C13b "got '$got', want '1 20'"
listing="$(Q "$d" list --status claimed 2>/dev/null)"
grep -q "STALE-CLAIM(20d)" <<<"$listing" \
  && ok C13c "list badges the hold age, not the flaw age" || bad C13c "wrong badge age: $listing"

# ── C14: the durable trail survives a QUIET tick (the unattended path) ─────
# The nag is suppressed under --quiet by design; the log line must not be, or the regime
# where "a round parked a flaw and died" is precisely the regime that records nothing.
repo="$(mk_repo c14)"; seed_claimed "$repo/knowledge" 40 "parked, unattended"
( cd "$repo" && rm -f "$repo/.results/watch-stamp.json" \
  && env -u ORCHESTRATORMAXXING_HARNESS_CHILD python3 "$ROOT/bin/loop-tick" --gate --quiet ) >/dev/null 2>&1
if grep -q "stale_claimed=1" "$repo/knowledge/loop-tick.log" 2>/dev/null; then
  ok C14 "a quiet tick still writes the hold to the durable log"
else
  bad C14 "quiet tick lost the trail: $(cat "$repo/knowledge/loop-tick.log" 2>/dev/null)"
fi

# ── C15: an untimeable hold is never described as "oldest 0d" ──────────────
repo="$(mk_repo c15)"; seed_claimed "$repo/knowledge" 40 "parked before claimed_at existed"
python3 - "$repo/knowledge/loop-queue.jsonl" <<'PY'
import json, sys, datetime
p = sys.argv[1]
fresh = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
rows = [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
for r in rows:
    r.pop("claimed_at", None)
    r["ts"] = fresh
open(p, "w", encoding="utf-8").write("".join(json.dumps(r) + "\n" for r in rows))
PY
tick "$repo"; out="$TICK_OUT"
grep -q "oldest 0d" <<<"$out" \
  && bad C15 "the nag told the operator the oldest hold is 0d: $out" \
  || ok C15 "an untimeable hold is not reported as 0d"
grep -q "age unknown" <<<"$out" \
  && ok C15b "…it says the age is unknown instead" || bad C15b "no honest age phrase: $out"

printf '\nloop-queue-stale-claim: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
