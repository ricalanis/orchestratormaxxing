#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# Contract: an item BOUND to another machine never holds this machine's gate open.
#
# WHY. The queue is git-synced across machines, but some flaws only one machine can
# reproduce (a macOS-only signal-timing red, a hang under BSD userland). Such an item kept
# the Ubuntu gate ACT, so unattended Ubuntu rounds fired and came back dry — twice in one
# day (2026-09-25 #7, #8) on exactly two Mac-only items. `bind <id> --host <m>` routes an
# item to the one machine that can drain it.
#
#   ROUTED     bound elsewhere → not actionable, not dormant; counted as bound_elsewhere.
#   OWNED      bound HERE → ordinary work (domain/case differences do not matter).
#   DEFAULT    unbound items are unaffected: provenance `host` alone never routes.
#   VISIBLE    list badges the owner; list --json derives foreign_bound; status reports it.
#   REVERSIBLE --clear restores the item to every gate; bind is mutable (fsck-safe).
#   REFUSES    bind without a name exits 2 and writes nothing.
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
unset LOOP_QUEUE_DORMANT_DAYS LOOP_QUEUE_STALE_CLAIM_DAYS LOOP_QUEUE_TS

pass=0; fail=0
ok()  { pass=$((pass+1)); printf '  ok  %s  %s\n' "$1" "$2"; }
bad() { fail=$((fail+1)); printf '  FAIL %s  %s\n' "$1" "$2" >&2; }

# Every call runs "on" ubuntu-box unless the caller overrides LOOP_QUEUE_HOST.
Q() { env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_HOST="${H:-ubuntu-box}" \
        LOOP_QUEUE_DIR="$1" python3 "$ROOT/bin/loop-queue" "${@:2}"; }
seed() { mkdir -p "$1"; Q "$1" add --layer V --source manual "$2" >/dev/null; }
id_of() { Q "$1" list --status all --json | python3 -c "
import json,sys
print([i['id'] for i in json.load(sys.stdin) if i['flaw']==sys.argv[1]][0])" "$2"; }
st() { Q "$1" status --json | python3 -c "import json,sys;print(json.load(sys.stdin)[sys.argv[1]])" "$2"; }
gate() { Q "$1" status --gate >/dev/null 2>&1; echo $?; }

# ── C1: an item bound to another machine does not fire this gate ────────────
d="$TMP/c1"; seed "$d" "mac only"; id="$(id_of "$d" "mac only")"
Q "$d" bind "$id" --host "Owner-Laptop-2.local" >/dev/null
[ "$(st "$d" actionable)" = 0 ] && [ "$(gate "$d")" = 1 ] \
  && ok C1 "bound elsewhere → actionable=0, gate idle" \
  || bad C1 "actionable=$(st "$d" actionable) gate=$(gate "$d")"
[ "$(st "$d" bound_elsewhere)" = 1 ] && ok C1b "status reports bound_elsewhere=1" \
  || bad C1b "bound_elsewhere=$(st "$d" bound_elsewhere)"

# ── C2: on the bound machine it IS work (domain + case ignored) ─────────────
[ "$(H="owner-laptop-2" st "$d" actionable)" = 1 ] \
  && [ "$(H="OWNER-LAPTOP-2.lan" gate "$d")" = 0 ] \
  && [ "$(H="owner-laptop-2" st "$d" bound_elsewhere)" = 0 ] \
  && ok C2 "bound here → actionable, gate ACT, bound_elsewhere=0" \
  || bad C2 "on owner: actionable=$(H=owner-laptop-2 st "$d" actionable)"

# ── C3: unbound items keep firing everywhere; provenance host never routes ──
d="$TMP/c3"; mkdir -p "$d"
H="some-mac.local" Q "$d" add --layer V --source manual "seen on mac" >/dev/null
[ "$(st "$d" actionable)" = 1 ] && [ "$(st "$d" bound_elsewhere)" = 0 ] \
  && ok C3 "unbound item stamped on another host still actionable here" \
  || bad C3 "actionable=$(st "$d" actionable) bound_elsewhere=$(st "$d" bound_elsewhere)"

# ── C4: a bound-elsewhere item is excluded ALONE — its sibling still fires ──
seed "$d" "portable"; seed "$d" "mac hang"
Q "$d" bind "$(id_of "$d" "mac hang")" --host mac >/dev/null
[ "$(st "$d" actionable)" = 2 ] && [ "$(st "$d" bound_elsewhere)" = 1 ] \
  && ok C4 "only the foreign-bound item leaves the count (3 open → 2 actionable)" \
  || bad C4 "actionable=$(st "$d" actionable) bound_elsewhere=$(st "$d" bound_elsewhere)"

# ── C5: a foreign-bound OLD item is not reported dormant here either ────────
d="$TMP/c5"; mkdir -p "$d"
LOOP_QUEUE_TS="2026-01-01T00:00:00Z" Q "$d" add --layer V --source manual "old mac" >/dev/null
Q "$d" bind "$(id_of "$d" "old mac")" --host mac >/dev/null
[ "$(st "$d" dormant)" = 0 ] && [ "$(st "$d" bound_elsewhere)" = 1 ] \
  && ok C5 "foreign-bound item counted once, as bound_elsewhere, not dormant" \
  || bad C5 "dormant=$(st "$d" dormant) bound_elsewhere=$(st "$d" bound_elsewhere)"
[ "$(H=mac st "$d" dormant)" = 1 ] && ok C5b "on its owner the same item IS dormant" \
  || bad C5b "owner dormant=$(H=mac st "$d" dormant)"

# ── C6: visible in list (badge) and list --json (derived.foreign_bound) ─────
Q "$d" list | grep "⌂mac(elsewhere)" >/dev/null && ok C6 "list badges the owning machine" \
  || bad C6 "no ⌂mac badge: $(Q "$d" list | head -1)"
fb="$(Q "$d" list --json | python3 -c "import json,sys;print(json.load(sys.stdin)[0]['derived']['foreign_bound'])")"
ofb="$(H=mac Q "$d" list --json | python3 -c "import json,sys;print(json.load(sys.stdin)[0]['derived']['foreign_bound'])")"
[ "$fb" = True ] && [ "$ofb" = False ] && ok C6b "derived.foreign_bound True here, False on owner" \
  || bad C6b "here=$fb owner=$ofb"

# ── C7: --clear restores it to every gate ───────────────────────────────────
Q "$d" bind "$(id_of "$d" "old mac")" --clear >/dev/null
[ "$(st "$d" bound_elsewhere)" = 0 ] && [ "$(st "$d" dormant)" = 1 ] \
  && ! grep -q bound_host "$d/loop-queue.jsonl" \
  && ok C7 "--clear drops the field; item back in this host's arithmetic" \
  || bad C7 "after clear: bound_elsewhere=$(st "$d" bound_elsewhere)"

# ── C8: bind with no usable name refuses and writes nothing ─────────────────
d="$TMP/c8"; seed "$d" "x"; id="$(id_of "$d" "x")"
before="$(sha256sum "$d/loop-queue.jsonl")"
Q "$d" bind "$id" --host " " >/dev/null 2>&1; rc=$?
Q "$d" bind "$id" --host ".local" >/dev/null 2>&1; rc2=$?
[ "$rc" = 2 ] && [ "$rc2" = 2 ] && [ "$before" = "$(sha256sum "$d/loop-queue.jsonl")" ] \
  && ok C8 "blank/domain-only name → exit 2, queue untouched" || bad C8 "rc=$rc rc2=$rc2"
Q "$d" bind lq-nope --host mac >/dev/null 2>&1; [ $? = 1 ] && ok C8b "unknown id → exit 1" \
  || bad C8b "unknown id did not exit 1"

# ── C8c: every verb outcome has its exit code and says what it did ──────────
d="$TMP/c8c"; seed "$d" "y"; id="$(id_of "$d" "y")"
out="$(Q "$d" bind "$id" --host mac 2>&1)"; rc=$?
[ "$rc" = 0 ] && [[ "$out" == *"bound to mac"* ]] && ok C8c "bind → exit 0, names the machine" \
  || bad C8c "rc=$rc out=$out"
out="$(Q "$d" bind "$id" --clear 2>&1)"; rc=$?
[ "$rc" = 0 ] && [[ "$out" == *"unbound"* ]] && ok C8d "--clear → exit 0, says unbound" \
  || bad C8d "rc=$rc out=$out"
err="$(Q "$d" bind lq-nope --host mac 2>&1 >/dev/null)"
[[ "$err" == *"bind: no item lq-nope"* && "$err" != *Traceback* ]] \
  && ok C8e "unknown id → one clean stderr line" || bad C8e "stderr=$err"
err="$(Q "$d" bind "$id" --host " " 2>&1 >/dev/null)"
[[ "$err" == *"needs a machine name"* ]] && ok C8f "blank name → says why" || bad C8f "stderr=$err"

# ── C8g: binding to a machine the queue never saw warns (still binds) ──────
d="$TMP/c8g"; seed "$d" "z"; id="$(id_of "$d" "z")"
err="$(Q "$d" bind "$id" --host "macbok" 2>&1 >/dev/null)"; rc=$?
[ "$rc" = 0 ] && [[ "$err" == *"was ever stamped by 'macbok'"* && "$err" == *"ubuntu-box"* ]] \
  && [ "$(st "$d" bound_elsewhere)" = 1 ] \
  && ok C8g "unseen host → warning naming known hosts, binding kept" || bad C8g "rc=$rc err=$err"
err="$(Q "$d" bind "$id" --host "UBUNTU-BOX.lan" 2>&1 >/dev/null)"
[ -z "$err" ] && ok C8h "a host the queue has seen binds silently" || bad C8h "stderr=$err"

# ── C9: bound_host is MUTABLE — a bound row and its unbound twin collapse ───
d="$TMP/c9"; seed "$d" "twin"; id="$(id_of "$d" "twin")"
cp "$d/loop-queue.jsonl" "$TMP/unbound.jsonl"
Q "$d" bind "$id" --host mac >/dev/null
cat "$TMP/unbound.jsonl" >> "$d/loop-queue.jsonl"     # merge-resurrected twin
[ "$(st "$d" poisoned_incarnations)" = 1 ] && ok C9 "bind does not split identity (fsck sees one incarnation)" \
  || bad C9 "poisoned_incarnations=$(st "$d" poisoned_incarnations)"

printf 'loop-queue-bound-host: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
