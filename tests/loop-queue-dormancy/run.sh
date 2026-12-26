#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# Contract: an UNDRAINED flaw stops firing rounds — and never stops being visible.
#
# WHY (measured 2026-09-21, lq-2df895b3). `loop-queue status` counted every open
# non-research item toward `actionable`, regardless of age, and `loop-tick` fires a
# round whenever actionable > 0. 21 of this repo's 25 actionable items were 30-55
# days old, so the gate had answered ACT on every tick for two months and the loop's
# documented stop condition — "loop-until-dry, then back off" — was unreachable by
# construction. tests/loop-queue-release fixed the same shape for MACHINE-enqueued
# reds by releasing them; a human-sourced flaw is resolved by judgement and may never
# be auto-released, so the only safe move on that half is to stop counting it toward
# the gate while keeping it fully visible.
#
# Dormancy is therefore a REPORTING change, not a deletion, and the dangerous
# direction is silence. Every case below either proves an item stops holding the gate
# for a measured reason, or proves it is still being shown:
#   VISIBLE      `list` annotates a dormant item with its age; `status` counts it in
#                its own field (human + JSON); loop-tick's tick line names the count
#                and an IDLE-because-dormant tick says so in words.
#   MEASURED     an absent/unparseable stamp is NEVER dormant — "I could not measure
#                its age" is not "it is old" (knowledge/signal-vs-artifact-2026-07-19).
#   TOUCHED      a reopen restarts the clock: a recurrence is fresh signal.
#   HELD         a claimed item belongs to a round in flight; it is neither.
#   OFF-SWITCH   LOOP_QUEUE_DORMANT_DAYS=0 disables the notion entirely.
#
# REAL BOUNDARY (Tier 1c): every case runs the real bin/loop-queue as a real
# subprocess against a real JSONL queue, and C10-C12 drive the real bin/loop-tick.
# Only harness-verify / mem-audit / harness-agent-run are stubs — they are what we
# need to drive to a chosen colour, and the agent-run stub is what proves a round was
# NOT fired.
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

Q()   { env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$1" python3 "$ROOT/bin/loop-queue" "${@:2}"; }
# stamp N days before now, in the queue's exact format
ago() { python3 -c "
import sys,datetime
n=float(sys.argv[1])
print((datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(days=n)).strftime('%Y-%m-%dT%H:%M:%SZ'))
" "$1"; }
# seed one item aged $2 days: $1=dir $2=days $3=source $4=flaw
seed() {
  local d="$1" days="$2" src="$3" flaw="$4"
  mkdir -p "$d"
  env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$d" LOOP_QUEUE_TS="$(ago "$days")" \
      python3 "$ROOT/bin/loop-queue" add --layer G --source "$src" "$flaw" >/dev/null
}
field() { Q "$1" status --json | python3 -c "import json,sys;print(json.load(sys.stdin)[sys.argv[1]])" "$2"; }

# ── C1: a fresh flaw is actionable, nothing is dormant ───────────────────────
d="$TMP/c1"; seed "$d" 0 manual "fresh flaw"
[ "$(field "$d" actionable)" = 1 ] && [ "$(field "$d" dormant)" = 0 ] \
  && ok C1 "fresh open flaw is actionable (dormant=0)" \
  || bad C1 "fresh flaw: actionable=$(field "$d" actionable) dormant=$(field "$d" dormant), want 1/0"
Q "$d" status --gate >/dev/null; [ $? -eq 0 ] && ok C1b "gate ACT on a fresh flaw" || bad C1b "gate should be ACT"
# nothing dormant must read as nothing dormant, everywhere (a mutated `else 0` / a mutated
# annotation predicate both show up as a fresh item wearing a DORMANT badge or a phantom age)
got="$(Q "$d" status --json | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['dormant_oldest_days'],d['dormant_days'])")"
[ "$got" = "0 30" ] && ok C1c "no dormancy → oldest=0, and the default threshold is 30d" \
  || bad C1c "got '$got', want '0 30'"
# NB: every match below is a HERESTRING, never a pipe. `producer | grep -q` exits the
# consumer on first match, so under `set -o pipefail` a PASSING assertion can return 141
# (SIGPIPE) and read as a failure — harness-verify lints exactly this shape.
listing="$(Q "$d" list 2>/dev/null)"
grep -q "DORMANT" <<<"$listing" \
  && bad C1d "a fresh item is annotated DORMANT" || ok C1d "fresh item carries no DORMANT badge"

# ── C2: past the threshold it stops holding the gate ─────────────────────────
d="$TMP/c2"; seed "$d" 31 manual "old undrained flaw"
a="$(field "$d" actionable)"; dm="$(field "$d" dormant)"; old="$(field "$d" dormant_oldest_days)"
[ "$a" = 0 ] && [ "$dm" = 1 ] && [ "$old" -ge 31 ] \
  && ok C2 "31d-old flaw is dormant, not actionable (oldest=${old}d)" \
  || bad C2 "31d flaw: actionable=$a dormant=$dm oldest=$old, want 0/1/>=31"
Q "$d" status --gate >/dev/null; [ $? -eq 1 ] && ok C2b "gate IDLE when only dormant flaws remain" || bad C2b "gate should be IDLE"

# ── C3: a dormant item is still LISTED, annotated with its age ───────────────
out="$(Q "$d" list 2>/dev/null)"
grep -q "old undrained flaw" <<<"$out" \
  && ok C3 "dormant item still appears in list" || bad C3 "dormant item vanished from list"
grep -qE 'DORMANT\(3[0-9]d\)' <<<"$out" \
  && ok C3b "list annotates it with its age" || bad C3b "no DORMANT(Nd) annotation: $out"
# and the human status line reports the count (not only --json)
grep -q "dormant=1" <<<"$(Q "$d" status 2>/dev/null)" \
  && ok C3c "human status line reports dormant=1" || bad C3c "human status line hides dormancy"

# ── C4: a reopen restarts the clock (a recurrence is fresh signal) ───────────
d="$TMP/c4"; seed "$d" 40 manual "flaw that came back"
id="$(Q "$d" list --json | python3 -c "import json,sys;print(json.load(sys.stdin)[0]['id'])")"
Q "$d" resolve "$id" --round test >/dev/null
Q "$d" reopen "$id" >/dev/null
[ "$(field "$d" actionable)" = 1 ] && [ "$(field "$d" dormant)" = 0 ] \
  && ok C4 "reopened 40d-old flaw is actionable again" \
  || bad C4 "reopen did not restart the clock: actionable=$(field "$d" actionable) dormant=$(field "$d" dormant)"

# ── C5: research leads are excluded upstream, never double-counted ───────────
d="$TMP/c5"; seed "$d" 45 research "old research lead"
[ "$(field "$d" actionable)" = 0 ] && [ "$(field "$d" dormant)" = 0 ] \
  && ok C5 "old research lead: actionable=0 dormant=0 (it never held the gate)" \
  || bad C5 "research lead miscounted: actionable=$(field "$d" actionable) dormant=$(field "$d" dormant)"

# ── C6: an unmeasurable stamp is never dormant (fail safe toward action) ─────
d="$TMP/c6"; seed "$d" 50 manual "flaw with a broken stamp"
python3 - "$d/loop-queue.jsonl" <<'PY'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
for r in rows: r["ts"] = "not-a-timestamp"
open(sys.argv[1], "w").write("".join(json.dumps(r) + "\n" for r in rows))
PY
[ "$(field "$d" actionable)" = 1 ] && [ "$(field "$d" dormant)" = 0 ] \
  && ok C6 "unparseable stamp stays actionable (unmeasured != old)" \
  || bad C6 "unparseable stamp: actionable=$(field "$d" actionable) dormant=$(field "$d" dormant), want 1/0"

# ── C6b: an unreadable threshold falls back to the default, it does not DISABLE ─
d="$TMP/c6b"; seed "$d" 31 manual "old flaw under a garbage threshold"
got="$(LOOP_QUEUE_DORMANT_DAYS=not-a-number Q "$d" status --json | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['actionable'],d['dormant'],d['dormant_days'])")"
[ "$got" = "0 1 30" ] && ok C6b "garbage LOOP_QUEUE_DORMANT_DAYS → default 30d (never off)" \
  || bad C6b "got '$got', want '0 1 30' — a bad value must not silently disable dormancy"

# ── C7: the threshold is configurable, and 0 disables dormancy ───────────────
d="$TMP/c7"; seed "$d" 31 manual "old flaw"
got="$(LOOP_QUEUE_DORMANT_DAYS=0 Q "$d" status --json | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['actionable'],d['dormant'],d['dormant_days'])")"
[ "$got" = "1 0 0" ] && ok C7 "LOOP_QUEUE_DORMANT_DAYS=0 disables dormancy" || bad C7 "off-switch broken: got '$got', want '1 0 0'"
got="$(LOOP_QUEUE_DORMANT_DAYS=90 Q "$d" status --json | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['actionable'],d['dormant'])")"
[ "$got" = "1 0" ] && ok C7b "a 31d flaw is actionable under a 90d threshold" || bad C7b "threshold ignored: got '$got'"
got="$(LOOP_QUEUE_DORMANT_DAYS=7 Q "$d" status --json | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['actionable'],d['dormant'])")"
[ "$got" = "0 1" ] && ok C7c "a 31d flaw is dormant under a 7d threshold" || bad C7c "threshold ignored: got '$got'"

# ── C8: a CLAIMED item is neither actionable nor dormant ────────────────────
d="$TMP/c8"; seed "$d" 60 manual "claimed old flaw"
id="$(Q "$d" list --json | python3 -c "import json,sys;print(json.load(sys.stdin)[0]['id'])")"
Q "$d" claim "$id" >/dev/null
[ "$(field "$d" actionable)" = 0 ] && [ "$(field "$d" dormant)" = 0 ] \
  && ok C8 "claimed item belongs to a round: neither actionable nor dormant" \
  || bad C8 "claimed miscounted: actionable=$(field "$d" actionable) dormant=$(field "$d" dormant)"

# ── C9: boundary — just under the threshold still fires ─────────────────────
d="$TMP/c9"; seed "$d" 29 manual "29 day old flaw"
[ "$(field "$d" actionable)" = 1 ] && [ "$(field "$d" dormant)" = 0 ] \
  && ok C9 "29d < 30d threshold: still actionable" \
  || bad C9 "boundary wrong at 29d: actionable=$(field "$d" actionable) dormant=$(field "$d" dormant)"

# ── C9b: the boundary is INCLUSIVE, measured against a frozen clock ──────────
# `now` honours LOOP_QUEUE_TS, so the age can be pinned to exactly the threshold —
# the only way to tell `>= limit` from `> limit` without racing the wall clock.
d="$TMP/c9b"; born="$(ago 30)"
env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$d" LOOP_QUEUE_TS="$born" \
    python3 "$ROOT/bin/loop-queue" add --layer G --source manual "exactly at the threshold" >/dev/null
exact="$(python3 -c "
import sys,datetime
t=datetime.datetime.strptime(sys.argv[1],'%Y-%m-%dT%H:%M:%SZ')
print((t+datetime.timedelta(days=30)).strftime('%Y-%m-%dT%H:%M:%SZ'))" "$born")"
got="$(LOOP_QUEUE_TS="$exact" Q "$d" status --json | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['actionable'],d['dormant'])")"
[ "$got" = "0 1" ] && ok C9b "age == threshold is dormant (inclusive)" || bad C9b "boundary exclusive: got '$got', want '0 1'"
grep -q "DORMANT(30d)" <<<"$(LOOP_QUEUE_TS="$exact" Q "$d" list 2>/dev/null)" \
  && ok C9c "list uses the same inclusive boundary as status" || bad C9c "list boundary disagrees with status"
one_sec_early="$(python3 -c "
import sys,datetime
t=datetime.datetime.strptime(sys.argv[1],'%Y-%m-%dT%H:%M:%SZ')
print((t-datetime.timedelta(seconds=1)).strftime('%Y-%m-%dT%H:%M:%SZ'))" "$exact")"
got="$(LOOP_QUEUE_TS="$one_sec_early" Q "$d" status --json | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['actionable'],d['dormant'])")"
[ "$got" = "1 0" ] && ok C9d "one second under the threshold still fires" || bad C9d "got '$got', want '1 0'"

# ── loop-tick fixture (real tick, stubbed watchers) ─────────────────────────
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
tick() {  # $1=repo
  TICK_OUT="$( cd "$1" && rm -f "$1/.results/watch-stamp.json" \
        && env -u ORCHESTRATORMAXXING_HARNESS_CHILD python3 "$ROOT/bin/loop-tick" --gate 2>&1 )"
  TICK_RC=$?
}

# ── C10: dormant-only queue → IDLE, and the tick SAYS why ───────────────────
repo="$(mk_repo c10)"; seed "$repo/knowledge" 44 manual "aged dashboard flaw"
tick "$repo"; out="$TICK_OUT"
[ "$TICK_RC" -eq 1 ] && ok C10 "dormant-only queue: tick is IDLE (rc=1)" || bad C10 "tick rc=$TICK_RC, want 1"
grep -q "IDLE" <<<"$out" && grep -q "dormant=1" <<<"$out" \
  && ok C10b "tick line carries dormant=1" || bad C10b "tick line hides dormancy: $out"
grep -qi "not draining them" <<<"$out" \
  && ok C10c "IDLE-because-dormant tick names the backlog in words" || bad C10c "no dormant nag: $out"
if grep -q "IDLE | open=0 dormant=1" "$repo/knowledge/loop-tick.log" 2>/dev/null; then
  ok C10e "the durable tick log records the dormant count"
else
  bad C10e "tick log lost the dormant count: $(cat "$repo/knowledge/loop-tick.log" 2>/dev/null)"
fi

# ── C11: one fresh flaw beside a dormant backlog still ACTs ─────────────────
repo="$(mk_repo c11)"; seed "$repo/knowledge" 44 manual "aged dashboard flaw"
seed "$repo/knowledge" 0 manual "today's real flaw"
tick "$repo"; out="$TICK_OUT"
[ "$TICK_RC" -eq 0 ] && ok C11 "a fresh flaw beside dormant ones still ACTs" || bad C11 "tick rc=$TICK_RC, want 0"
grep -q "ACT | open=1 dormant=1" <<<"$out" \
  && ok C11b "tick line separates today's work from the backlog" || bad C11b "bad ACT line: $out"

# ── C12: the behaviour that actually changed — a full (non --gate) tick over a
#         dormant-only queue must NOT fire a round; its control proves the stub fires.
full_tick() { TICK_OUT="$( cd "$1" && rm -f "$1/.results/watch-stamp.json" \
        && env -u ORCHESTRATORMAXXING_HARNESS_CHILD python3 "$ROOT/bin/loop-tick" 2>&1 )"; TICK_RC=$?; }
repo="$(mk_repo c12)"; seed "$repo/knowledge" 44 manual "aged dashboard flaw"
full_tick "$repo"
[ ! -f "$repo/agent-run.log" ] && ok C12 "dormant-only queue fires NO round (real runner path)" \
  || bad C12 "a round fired on a 44d-old backlog: $TICK_OUT"
repo="$(mk_repo c12b)"; seed "$repo/knowledge" 1 manual "yesterday's flaw"
full_tick "$repo"
[ -f "$repo/agent-run.log" ] && ok C12b "control: a fresh flaw still fires a round" \
  || bad C12b "control failed — the stub runner never ran (C12 would be vacuous): $TICK_OUT"

printf '\nloop-queue-dormancy: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
