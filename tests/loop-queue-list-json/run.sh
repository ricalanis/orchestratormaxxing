#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# Contract: the MACHINE surface reports the same state the human surface badges.
#
# WHY (lq-9ee17cc3, found by glm-5.3 reviewing the stale-claim round, 2026-09-21). Dormancy
# and stale-claim are DERIVED at read time and never written to the queue file. `list` drew
# them as badges and `status --json` counted them, but `list --json` printed the raw stored
# rows — so a machine consumer iterating items saw a `claimed` row with no way to tell a 68d
# abandoned hold from a fresh one, and a 55d dormant flaw indistinguishable from today's.
# Measured on this repo's real queue at the pre-fix tool: `list --json` carried 237 rows and
# zero occurrences of either notion, while `status --json` reported dormant=21 (oldest 55d)
# and stale_claimed=2. Two machine surfaces of one tool disagreeing about state the tool
# itself computes — and the silent one is the one a consumer iterates. Same failure family as
# the flaws both notions exist to close: silence != blindness.
#
# WHAT IS PINNED, and why each half is load-bearing:
#   PROJECTED   every item in `list --json` carries a `derived` object: dormant, idle_days,
#               stale_claim, claim_held_days, plus the two thresholds in force, so a number
#               is interpretable without the consumer re-reading the environment.
#   PASSTHROUGH the stored row is byte-for-byte unchanged (item minus `derived` == the JSONL
#               row). `derived` is NESTED for that reason: read-time state must be
#               distinguishable from schema, and must never be one round-trip away from
#               being written back into the queue as data (C10 asserts the file is untouched).
#   ONE SOURCE  the badges and the JSON come from the SAME helper. C7 compares them item by
#               item on one mixed queue: that is the case a second implementation fails, and
#               a second implementation is exactly how these surfaces drifted apart.
#   AGREEMENT   C8 aggregates `list --json` and asserts it equals `status --json`. The two
#               machine surfaces are now checkable against each other by construction.
#   ASYMMETRIES both inherited unchanged from the gate, and both deliberate: an item whose
#               stamp cannot be read is NEVER dormant (unmeasured != old), while a HOLD that
#               cannot be timed IS stale (a hold nobody sees is the hazard) and reports a
#               null age rather than a guessed one.
#   OFF-SWITCH  0 disables the FLAG but not the AGE — a disabled notion must not read as
#               "nothing is held".
#
# REAL BOUNDARY (Tier 1c): every case runs the real bin/loop-queue as a real subprocess
# against a real JSONL queue on disk, and C10 re-reads the real file with sha256. No stubs —
# the tool's own two output surfaces are the thing under test.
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

# seed an item enqueued $2 days ago: $1=dir $3=flaw $4=source (default manual)
seed() {
  local d="$1" days="$2" flaw="$3" src="${4:-manual}"
  mkdir -p "$d"
  env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$d" LOOP_QUEUE_TS="$(ago "$days")" \
      python3 "$ROOT/bin/loop-queue" add --layer G --source "$src" "$flaw" >/dev/null
}
# born $2 days ago, claimed $3 days ago — SEPARATE clocks, so a case cannot pass against an
# implementation reading `ts` where it should read `claimed_at` (the v1 defect of the round
# that shipped stale-claim).
seed_claimed_at() {
  local d="$1" born="$2" held="$3" flaw="$4"
  seed "$d" "$born" "$flaw"
  env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$d" LOOP_QUEUE_TS="$(ago "$held")" \
      python3 "$ROOT/bin/loop-queue" claim "$(only_id "$d")" >/dev/null
}
# read one derived field of the FIRST item: $1=dir $2=field  → prints the JSON value
drv() {
  Q "$1" list --status all --json 2>/dev/null | python3 -c "
import json,sys
items = json.load(sys.stdin)
d = items[0].get('derived')
if d is None: print('MISSING'); raise SystemExit(0)
v = d.get(sys.argv[1], 'MISSING-FIELD')
print('null' if v is None else ('true' if v is True else ('false' if v is False else v)))
" "$2"
}

# ── C1: a dormant item SAYS it is dormant on the machine surface ─────────────
d="$TMP/c1"; seed "$d" 44 "open and undrained for forty-four days"
[ "$(drv "$d" dormant)" = true ] \
  && ok C1 "a 44d open item is flagged dormant in list --json" \
  || bad C1 "derived.dormant=$(drv "$d" dormant), want true — the machine surface is silent"
[ "$(drv "$d" idle_days)" = 44 ] \
  && ok C1b "…and carries the measured age (44d)" || bad C1b "idle_days=$(drv "$d" idle_days), want 44"
[ "$(drv "$d" dormant_days)" = 30 ] \
  && ok C1c "…and the threshold in force, so the number is interpretable" \
  || bad C1c "dormant_days=$(drv "$d" dormant_days), want 30"

# PASSTHROUGH: the stored row must survive byte-for-byte. A projection that dropped or
# rewrote a field would break every existing consumer (bin/loop-tick's releaser reads
# source/flaw/host/status off exactly these rows).
raw="$(cat "$d"/*.jsonl)"
Q "$d" list --status all --json 2>/dev/null | python3 -c "
import json, sys
item = json.load(sys.stdin)[0]
stored = json.loads(sys.argv[1].strip())
got = {k: v for k, v in item.items() if k != 'derived'}
raise SystemExit(0 if got == stored else 1)
" "$raw" \
  && ok C1d "the stored row is passed through unchanged (item minus derived == the JSONL row)" \
  || bad C1d "the projection mutated or dropped stored fields"

# ── C2: a fresh item is not dormant, and says so with a MEASURED age ─────────
d="$TMP/c2"; seed "$d" 1 "filed yesterday"
[ "$(drv "$d" dormant)" = false ] && ok C2 "a 1d-old item is not dormant" \
  || bad C2 "dormant=$(drv "$d" dormant), want false"
[ "$(drv "$d" idle_days)" = 1 ] \
  && ok C2b "…and its age is 1, not null — measurable is never reported as unknown" \
  || bad C2b "idle_days=$(drv "$d" idle_days), want 1"

# ── C3: the off-switch disables the FLAG, never the AGE ──────────────────────
d="$TMP/c3"; seed "$d" 44 "forty-four days, dormancy switched off"
[ "$(LOOP_QUEUE_DORMANT_DAYS=0 drv "$d" dormant)" = false ] \
  && ok C3 "LOOP_QUEUE_DORMANT_DAYS=0 clears the flag" \
  || bad C3 "dormant=$(LOOP_QUEUE_DORMANT_DAYS=0 drv "$d" dormant) with the notion disabled"
[ "$(LOOP_QUEUE_DORMANT_DAYS=0 drv "$d" idle_days)" = 44 ] \
  && ok C3b "…and the age is still reported (a disabled notion must not read as 'nothing old')" \
  || bad C3b "idle_days=$(LOOP_QUEUE_DORMANT_DAYS=0 drv "$d" idle_days) with the notion disabled"
[ "$(LOOP_QUEUE_DORMANT_DAYS=0 drv "$d" dormant_days)" = 0 ] \
  && ok C3c "…and the threshold reports 0, so a consumer can see WHY the flag is false" \
  || bad C3c "dormant_days=$(LOOP_QUEUE_DORMANT_DAYS=0 drv "$d" dormant_days), want 0"
# a garbage threshold falls back to the default HERE TOO (one reader, both surfaces)
[ "$(LOOP_QUEUE_DORMANT_DAYS=banana drv "$d" dormant)" = true ] \
  && ok C3d "a garbage threshold falls back to the default on this surface as well" \
  || bad C3d "dormant=$(LOOP_QUEUE_DORMANT_DAYS=banana drv "$d" dormant) under a garbage knob"
out="$(LOOP_QUEUE_DORMANT_DAYS=banana Q "$d" list --status all --json 2>/dev/null)"
python3 -c "import json,sys;json.loads(sys.argv[1])" "$out" 2>/dev/null \
  && ok C3e "…and the warning never leaks into the JSON" || bad C3e "stdout is not JSON: $out"
# A critic read the knob-reading now happening on the JSON path as a smuggled side effect. It is
# the FEATURE — the surface reports the threshold in force, so it must read it — and the useful
# consequence is pinned here rather than argued: a machine consumer of a MISCONFIGURED queue gets
# told on stderr, exactly like a human. Silence on the automated surface is what this round is about.
err="$(LOOP_QUEUE_DORMANT_DAYS=banana Q "$d" list --status all --json 2>&1 >/dev/null)"
grep -q "LOOP_QUEUE_DORMANT_DAYS" <<<"$err" \
  && ok C3f "…and the misconfiguration is still announced on stderr on the machine surface" \
  || bad C3f "list --json swallowed the threshold warning: '$err'"

# ── C4: a stale HOLD is visible, timed off claimed_at (not ts) ───────────────
d="$TMP/c4"; seed_claimed_at "$d" 60 20 "enqueued 60d ago, held 20d"
[ "$(drv "$d" stale_claim)" = true ] \
  && ok C4 "a 20d hold is flagged stale in list --json" \
  || bad C4 "stale_claim=$(drv "$d" stale_claim), want true"
[ "$(drv "$d" claim_held_days)" = 20 ] \
  && ok C4b "…and reports the HOLD age (20d), not the enqueue age (60d)" \
  || bad C4b "claim_held_days=$(drv "$d" claim_held_days), want 20 — wrong clock"
[ "$(drv "$d" stale_claim_days)" = 14 ] \
  && ok C4c "…and the threshold in force (14d)" \
  || bad C4c "stale_claim_days=$(drv "$d" stale_claim_days), want 14"
[ "$(drv "$d" dormant)" = false ] \
  && ok C4d "…and a claimed item is never dormant (the gate's rule, unchanged)" \
  || bad C4d "a claimed item was flagged dormant"
d="$TMP/c4e"; seed_claimed_at "$d" 60 2 "held two days"
[ "$(drv "$d" stale_claim)" = false ] \
  && ok C4e "a 2d hold is held, not stale" || bad C4e "stale_claim=$(drv "$d" stale_claim), want false"
[ "$(drv "$d" claim_held_days)" = 2 ] \
  && ok C4f "…and still reports its age, so a live hold is legible too" \
  || bad C4f "claim_held_days=$(drv "$d" claim_held_days), want 2"

# ── C5: an untimeable hold is stale with a NULL age, never a guessed one ─────
# The real queue's lq-ae2fea2e / lq-5cf45065 are exactly this shape, and they carry a RECENT
# `ts`: an implementation falling back to it would report a fresh, plausible, MEASURED hold.
d="$TMP/c5"; seed_claimed_at "$d" 40 40 "claimed before claimed_at existed"
python3 - "$d/loop-queue.jsonl" <<'PY'
import json, sys, datetime
p = sys.argv[1]
fresh = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
rows = [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
for r in rows:
    r.pop("claimed_at", None)
    r["ts"] = fresh
open(p, "w", encoding="utf-8").write("".join(json.dumps(r) + "\n" for r in rows))
PY
[ "$(drv "$d" stale_claim)" = true ] \
  && ok C5 "a hold with no claim stamp is reported stale even with a fresh ts" \
  || bad C5 "stale_claim=$(drv "$d" stale_claim) — the ts fallback is back"
[ "$(drv "$d" claim_held_days)" = null ] \
  && ok C5b "…with a null age rather than an invented number" \
  || bad C5b "claim_held_days=$(drv "$d" claim_held_days), want null"

# ── C6: the stale-claim off-switch behaves identically ───────────────────────
d="$TMP/c6"; seed_claimed_at "$d" 40 40 "held forty days, notion off"
[ "$(LOOP_QUEUE_STALE_CLAIM_DAYS=0 drv "$d" stale_claim)" = false ] \
  && ok C6 "LOOP_QUEUE_STALE_CLAIM_DAYS=0 clears the flag" \
  || bad C6 "stale_claim=$(LOOP_QUEUE_STALE_CLAIM_DAYS=0 drv "$d" stale_claim) with the notion off"
[ "$(LOOP_QUEUE_STALE_CLAIM_DAYS=0 drv "$d" claim_held_days)" = 40 ] \
  && ok C6b "…and the hold age survives the off-switch (symmetric with C3b)" \
  || bad C6b "claim_held_days=$(LOOP_QUEUE_STALE_CLAIM_DAYS=0 drv "$d" claim_held_days), want 40"

# ── C7: ANTI-DRIFT — the JSON and the badges agree, item by item ─────────────
# This is the case a SECOND implementation of either notion fails, and a second
# implementation is precisely how the two surfaces drifted apart in the first place.
MIX="$TMP/mix"
seed "$MIX" 44 "dormant open flaw"
seed "$TMP/s2" 1 "fresh open flaw"
seed "$TMP/s3" 44 "research lead aged forty-four days" research
seed_claimed_at "$TMP/s4" 60 20 "stale hold"
seed_claimed_at "$TMP/s5" 9 2 "live hold"
seed "$TMP/s6" 44 "resolved long ago"
env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$TMP/s6" \
    python3 "$ROOT/bin/loop-queue" resolve "$(only_id "$TMP/s6")" --round 2026-09-21 >/dev/null
for s in s2 s3 s4 s5 s6; do cat "$TMP/$s"/*.jsonl >> "$MIX/loop-queue.jsonl"; done
[ "$(Q "$MIX" list --status all --json | python3 -c 'import json,sys;print(len(json.load(sys.stdin)))')" = 6 ] \
  && ok C7pre "the mixed fixture holds all 6 shapes" || bad C7pre "mixed fixture is not 6 items"
Q "$MIX" list --status all --json 2>/dev/null > "$TMP/mix.json"
Q "$MIX" list --status all 2>/dev/null > "$TMP/mix.txt"
python3 - "$TMP/mix.json" "$TMP/mix.txt" <<'PY'
import json, re, sys
items = json.load(open(sys.argv[1], encoding="utf-8"))
lines = [l for l in open(sys.argv[2], encoding="utf-8") if l.startswith("lq-")]
by_id = {}
for l in lines:
    by_id[l.split()[0]] = l
bad = []
for it in items:
    line, d = by_id.get(it["id"], ""), it["derived"]
    m = re.search(r"⏳DORMANT\((\d+)d\)", line)
    if bool(m) != d["dormant"]:
        bad.append(f"{it['id']}: badge dormant={bool(m)} json={d['dormant']}")
    elif m and int(m.group(1)) != d["idle_days"]:
        bad.append(f"{it['id']}: badge {m.group(1)}d vs json {d['idle_days']}d")
    s = re.search(r"⚠STALE-CLAIM\((\?|\d+)d\)", line)
    if bool(s) != d["stale_claim"]:
        bad.append(f"{it['id']}: badge stale={bool(s)} json={d['stale_claim']}")
    elif s:
        want = "?" if d["claim_held_days"] is None else str(d["claim_held_days"])
        if s.group(1) != want:
            bad.append(f"{it['id']}: badge age {s.group(1)} vs json {want}")
if bad:
    print("; ".join(bad), file=sys.stderr)
raise SystemExit(1 if bad else 0)
PY
[ $? -eq 0 ] && ok C7 "every item's JSON flags match its human badge, ages included" \
  || bad C7 "the two surfaces disagree (see stderr) — they are not one computation"

# ── C8: the two MACHINE surfaces agree with each other ───────────────────────
python3 - "$TMP/mix.json" "$(Q "$MIX" status --json 2>/dev/null)" <<'PY'
import json, sys
items = json.load(open(sys.argv[1], encoding="utf-8"))
st = json.loads(sys.argv[2])
dorm = [i["derived"] for i in items if i["derived"]["dormant"]]
held = [i["derived"] for i in items if i["derived"]["stale_claim"]]
measured = [h["claim_held_days"] for h in held if h["claim_held_days"] is not None]
checks = {
    "dormant": (len(dorm), st["dormant"]),
    "dormant_oldest_days": (max((d["idle_days"] for d in dorm), default=0),
                            st["dormant_oldest_days"]),
    "dormant_days": (items[0]["derived"]["dormant_days"], st["dormant_days"]),
    "stale_claimed": (len(held), st["stale_claimed"]),
    "stale_claim_oldest_days": (max(measured, default=0), st["stale_claim_oldest_days"]),
    "stale_claim_unmeasurable": (len(held) - len(measured), st["stale_claim_unmeasurable"]),
    "stale_claim_days": (items[0]["derived"]["stale_claim_days"], st["stale_claim_days"]),
}
diff = [f"{k}: list={a} status={b}" for k, (a, b) in checks.items() if a != b]
if diff:
    print("; ".join(diff), file=sys.stderr)
raise SystemExit(1 if diff else 0)
PY
[ $? -eq 0 ] && ok C8 "aggregating list --json reproduces status --json exactly (7 fields)" \
  || bad C8 "the two machine surfaces disagree (see stderr)"

# ── C9: non-candidates report no notion rather than a misleading number ──────
rid="$(python3 -c "
import json,sys
for l in open(sys.argv[1], encoding='utf-8'):
    r = json.loads(l)
    if r.get('source') == 'research': print(r['id']); break
" "$MIX/loop-queue.jsonl")"
python3 - "$TMP/mix.json" "$rid" <<'PY'
import json, sys
it = next(i for i in json.load(open(sys.argv[1], encoding="utf-8")) if i["id"] == sys.argv[2])
d = it["derived"]
raise SystemExit(0 if (d["dormant"] is False and d["idle_days"] is None) else 1)
PY
[ $? -eq 0 ] \
  && ok C9 "a 44d RESEARCH lead is not dormant and reports a null age (never a gate candidate)" \
  || bad C9 "a research lead carries a dormancy age it can never act on"
python3 - "$TMP/mix.json" <<'PY'
import json, sys
it = next(i for i in json.load(open(sys.argv[1], encoding="utf-8")) if i["status"] == "resolved")
d = it["derived"]
raise SystemExit(0 if (d["dormant"] is False and d["stale_claim"] is False
                       and d["idle_days"] is None and d["claim_held_days"] is None) else 1)
PY
[ $? -eq 0 ] && ok C9b "a resolved item carries neither notion and no ages" \
  || bad C9b "a resolved item was flagged"

# ── C10: derived state is READ-TIME — it is never written back to the queue ──
before="$(sha256sum "$MIX/loop-queue.jsonl" | cut -d' ' -f1)"
Q "$MIX" list --status all --json >/dev/null 2>&1
Q "$MIX" list --json >/dev/null 2>&1
Q "$MIX" status --json >/dev/null 2>&1
after="$(sha256sum "$MIX/loop-queue.jsonl" | cut -d' ' -f1)"
[ "$before" = "$after" ] && ok C10 "reading the projection leaves the queue file byte-identical" \
  || bad C10 "list --json mutated the queue file"
grep -q '"derived"' "$MIX/loop-queue.jsonl" \
  && bad C10b "the derived block was persisted into the queue as data" \
  || ok C10b "no stored row carries a derived key (read-time state never becomes schema)"

# ── C11: inclusive boundaries, both notions ─────────────────────────────────
d="$TMP/c11"; seed "$d" 30 "exactly at the dormancy threshold"
[ "$(drv "$d" dormant)" = true ] && ok C11 "age == threshold is dormant (inclusive)" \
  || bad C11 "dormant=$(drv "$d" dormant) at exactly 30d"
d="$TMP/c11b"; seed "$d" 29 "one day under the threshold"
[ "$(drv "$d" dormant)" = false ] && ok C11b "29d is not dormant" \
  || bad C11b "dormant=$(drv "$d" dormant) at 29d"
d="$TMP/c11c"; seed_claimed_at "$d" 40 14 "held exactly at the threshold"
[ "$(drv "$d" stale_claim)" = true ] && ok C11c "hold == threshold is stale (inclusive)" \
  || bad C11c "stale_claim=$(drv "$d" stale_claim) at exactly 14d"
d="$TMP/c11d"; seed_claimed_at "$d" 40 13 "held one day under"
[ "$(drv "$d" stale_claim)" = false ] && ok C11d "a 13d hold is not stale" \
  || bad C11d "stale_claim=$(drv "$d" stale_claim) at 13d"

# ── C10c: a STORED `derived` key is shadowed, never trusted ─────────────────
# A critic's strongest finding: nesting the flags under one key is a naming convention, and the
# file could acquire a stored `derived` by hand edit or by a consumer writing this output back.
# The enforceable guarantee is on the READ side — whatever the file says, the reported value is
# the COMPUTED one. This case is red if the spread order in cmd_list is ever reversed.
d="$TMP/c10c"; seed "$d" 44 "carries a poisoned derived block"
python3 - "$d/loop-queue.jsonl" <<'INNER'
import json, sys
p = sys.argv[1]
rows = [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
for r in rows:
    r["derived"] = {"dormant": False, "idle_days": 0, "dormant_days": 999,
                    "stale_claim": True, "claim_held_days": 7, "stale_claim_days": 999}
open(p, "w", encoding="utf-8").write("".join(json.dumps(r) + "\n" for r in rows))
INNER
[ "$(drv "$d" dormant)" = true ] && [ "$(drv "$d" idle_days)" = 44 ] \
  && ok C10c "a stored derived block is overwritten by the computed one (dormant=true, 44d)" \
  || bad C10c "the stored block won: dormant=$(drv "$d" dormant) idle_days=$(drv "$d" idle_days)"
[ "$(drv "$d" stale_claim)" = false ] && [ "$(drv "$d" claim_held_days)" = null ] \
  && ok C10d "…including its flags — an open item cannot inherit a fabricated hold" \
  || bad C10d "stale_claim=$(drv "$d" stale_claim) held=$(drv "$d" claim_held_days) from the file"

# ── C11e: the boundary again against a FROZEN clock ─────────────────────────
# `ago 14` lands a hair PAST 14 days by the time the tool reads it, so `>=` and `>` agree and
# C11c/C11d cannot tell them apart — bin/mut proved exactly that (the `held >= claim_limit`
# mutant survived them). Pinning both stamps and `now` makes the difference EXACTLY the
# threshold, which is the only state that discriminates the two operators.
frozen() {  # $1=dir  $2=frozen now  → derived field $3 of the first item
  env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$1" LOOP_QUEUE_TS="$2" \
      python3 "$ROOT/bin/loop-queue" list --status all --json 2>/dev/null | python3 -c "
import json,sys
v = json.load(sys.stdin)[0]['derived'].get(sys.argv[1], 'MISSING-FIELD')
print('null' if v is None else ('true' if v is True else ('false' if v is False else v)))
" "$3"
}
d="$TMP/c11e"; mkdir -p "$d"
env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$d" LOOP_QUEUE_TS="2026-01-01T00:00:00Z" \
    python3 "$ROOT/bin/loop-queue" add --layer G --source manual "frozen clock fixture" >/dev/null
env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$d" LOOP_QUEUE_TS="2026-01-01T00:00:00Z" \
    python3 "$ROOT/bin/loop-queue" claim "$(only_id "$d")" >/dev/null
[ "$(frozen "$d" "2026-01-15T00:00:00Z" stale_claim)" = true ] \
  && ok C11e "a hold of EXACTLY 14.000d is stale (>=, not >), measured against a frozen clock" \
  || bad C11e "stale_claim=$(frozen "$d" "2026-01-15T00:00:00Z" stale_claim) at exactly 14d"
[ "$(frozen "$d" "2026-01-14T23:59:59Z" stale_claim)" = false ] \
  && ok C11f "…and one second under is not stale (the boundary is real, not always-true)" \
  || bad C11f "stale_claim=$(frozen "$d" "2026-01-14T23:59:59Z" stale_claim) one second early"
d="$TMP/c11g"; mkdir -p "$d"
env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$d" LOOP_QUEUE_TS="2026-01-01T00:00:00Z" \
    python3 "$ROOT/bin/loop-queue" add --layer G --source manual "frozen dormancy fixture" >/dev/null
[ "$(frozen "$d" "2026-01-31T00:00:00Z" dormant)" = true ] \
  && ok C11g "an idle age of EXACTLY 30.000d is dormant (>=, not >)" \
  || bad C11g "dormant=$(frozen "$d" "2026-01-31T00:00:00Z" dormant) at exactly 30d"
[ "$(frozen "$d" "2026-01-30T23:59:59Z" dormant)" = false ] \
  && ok C11h "…and one second under is not dormant" \
  || bad C11h "dormant=$(frozen "$d" "2026-01-30T23:59:59Z" dormant) one second early"

# ── C12b: an EMPTY queue answers with an empty ARRAY, not with nothing ───────
# A consumer must be able to tell "no items" from "the tool printed nothing"; and listing an
# empty queue is not an error (bin/loop-tick runs this on every clean tick).
d="$TMP/c12b"; mkdir -p "$d"
out="$(Q "$d" list --json 2>/dev/null)"; rc=$?
[ "$rc" = 0 ] && [ "$out" = "[]" ] \
  && ok C12b "an empty queue prints [] and exits 0" || bad C12b "rc=$rc out='$out', want 0 / []"
Q "$d" list >/dev/null 2>&1 \
  && ok C12c "…and the human surface exits 0 on an empty queue too" \
  || bad C12c "human list exited nonzero on an empty queue"

# ── C12: the SHAPE existing consumers parse is unchanged ────────────────────
# bin/loop-tick's releaser does json.loads(stdout) and iterates dicts with id/source/flaw/host.
Q "$MIX" list --json --status open 2>/dev/null | python3 -c "
import json,sys
data = json.load(sys.stdin)
assert isinstance(data, list), type(data)
assert data and all(isinstance(i, dict) and 'id' in i and 'status' in i for i in data)
assert all(i['status'] == 'open' for i in data), 'status filter broke'
" \
  && ok C12 "list --json is a flat array of dicts carrying every stored field plus derived (--status filter intact)" \
  || bad C12 "the output shape changed — existing consumers break"

# ── C13: ONE evaluator per notion — the gate and the listing call the same verdict ─
# lq-97dd0869: C7/C8 prove the surfaces AGREE today; this proves they cannot drift, because
# there is nothing to drift. Swap each verdict for a sentinel in-process: gate_split,
# stale_claims AND derived_state must all obey it. Re-inlining the arithmetic in any one of
# them (the pre-2026-09-25 shape) leaves that surface blind to the sentinel -> red.
LOOP_QUEUE_BIN="$ROOT/bin/loop-queue" python3 -c "
import importlib.machinery, importlib.util, os
ld = importlib.machinery.SourceFileLoader('lq', os.environ['LOOP_QUEUE_BIN'])
spec = importlib.util.spec_from_loader('lq', ld); m = importlib.util.module_from_spec(spec)
ld.exec_module(m)
now = m._parse_ts('2026-09-25T00:00:00Z')
fresh_open = {'id': 'a', 'status': 'open', 'source': 'manual', 'ts': '2026-09-24T00:00:00Z'}
fresh_claim = {'id': 'b', 'status': 'claimed', 'source': 'manual', 'ts': '2026-09-24T00:00:00Z',
               'claimed_at': '2026-09-24T00:00:00Z'}
m.dormancy_verdict = lambda it, now, limit: (True, 77.0)
m.claim_verdict = lambda it, now, limit: (it.get('status') == 'claimed', 66.0)
assert m.gate_split([fresh_open], now=now, limit=30) == (0, [77.0]), 'gate_split bypasses dormancy_verdict'
assert m.stale_claims([fresh_claim], now=now, limit=14) == [66.0], 'stale_claims bypasses claim_verdict'
d = m.derived_state(fresh_open, now, 30, 14)
assert d['dormant'] is True and d['idle_days'] == 77, ('derived_state bypasses dormancy_verdict', d)
c = m.derived_state(fresh_claim, now, 30, 14)
assert c['stale_claim'] is True and c['claim_held_days'] == 66, ('derived_state bypasses claim_verdict', c)
" \
  && ok C13 "gate_split, stale_claims and derived_state all route through dormancy_verdict/claim_verdict" \
  || bad C13 "a surface evaluates dormancy or stale-claim on its own — the two-evaluator drift is back"

printf '\nloop-queue-list-json: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
