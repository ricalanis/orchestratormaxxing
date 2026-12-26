#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# Contract: a claim names WHO holds it (lq-ed9be620).
#
# WHY. The 2026-09-21 stale-claim round made holds VISIBLE (age badge, status count) but
# a claim still carried only `claimed_at`: a hold that outlived its round could not be told
# from one a human is deliberately sitting on, so `⚠STALE-CLAIM(68d)` said how long and
# never who. Now `claim` stamps `claimed_by` — the launcher's round identity when
# harness-agent-run started the agent, else the only facts the process knows (user@host).
#
#   STAMPED    claim and claim --resume write claimed_by; resume re-stamps (new holder).
#   HONEST     no launcher → user@host, never a guessed round; a pre-stamp claim prints
#              `by ?`, never a fabricated owner.
#   VISIBLE    the stale-claim badge names the holder; list --json passes it through.
#   SAFE       claimed_by is a MUTABLE field: merge-poisoned twins differing only in the
#              claim rewrite still collapse under fsck (else a new field silently splits
#              an incarnation group and a duplicate survives).
#   REAL PATH  (Tier 1c) C7 runs the real bin/harness-agent-run with a stub agent binary
#              that calls the real bin/loop-queue claim — the environment must actually
#              carry the round identity across the process boundary.
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
unset LOOP_QUEUE_CLAIMANT LOOP_QUEUE_DORMANT_DAYS LOOP_QUEUE_STALE_CLAIM_DAYS HARNESS_RESULTS_DIR

pass=0; fail=0
ok()  { pass=$((pass+1)); printf '  ok  %s  %s\n' "$1" "$2"; }
bad() { fail=$((fail+1)); printf '  FAIL %s  %s\n' "$1" "$2" >&2; }

Q() { env -u ORCHESTRATORMAXXING_HARNESS_CHILD LOOP_QUEUE_DIR="$1" python3 "$ROOT/bin/loop-queue" "${@:2}"; }
seed() { mkdir -p "$1"; Q "$1" add --layer G --source manual "$2" >/dev/null; }
only_id() { Q "$1" list --status all --json | python3 -c "import json,sys;print(json.load(sys.stdin)[0]['id'])"; }
by() { Q "$1" list --status all --json | python3 -c "import json,sys;print(json.load(sys.stdin)[0].get('claimed_by'))"; }

# ── C1: a named claimant is stamped (whitespace collapsed) ──────────────────
d="$TMP/c1"; seed "$d" "named holder"; id="$(only_id "$d")"
LOOP_QUEUE_CLAIMANT="round:claude:X  @box" Q "$d" claim "$id" >/dev/null
[ "$(by "$d")" = "round:claude:X @box" ] && ok C1 "claim stamps \$LOOP_QUEUE_CLAIMANT" \
  || bad C1 "claimed_by=$(by "$d"), want 'round:claude:X @box'"

# ── C2: no launcher → user@host, never a guessed round ─────────────────────
d="$TMP/c2"; seed "$d" "anonymous holder"; id="$(only_id "$d")"
Q "$d" claim "$id" >/dev/null
want="${USER:-?}@$(python3 -c 'import socket;print(socket.gethostname())')"
[ "$(by "$d")" = "$want" ] && ok C2 "unnamed claim stamps user@host" \
  || bad C2 "claimed_by=$(by "$d"), want $want"

# ── C3: resume re-stamps the holder ────────────────────────────────────────
LOOP_QUEUE_CLAIMANT="round:codex:Y@box" Q "$d" claim "$id" --resume >/dev/null
[ "$(by "$d")" = "round:codex:Y@box" ] && ok C3 "claim --resume re-stamps claimed_by" \
  || bad C3 "claimed_by=$(by "$d") after resume"

# ── C4: the stale badge names the holder; a pre-stamp claim prints `by ?` ──
d="$TMP/c4"; seed "$d" "old hold"; id="$(only_id "$d")"
LOOP_QUEUE_CLAIMANT="round:claude:Z@box" Q "$d" claim "$id" >/dev/null
# force the hold stale by backdating claimed_at
python3 - "$d/loop-queue.jsonl" <<'PY'
import json,sys
p=sys.argv[1]; rows=[json.loads(l) for l in open(p) if l.strip()]
import datetime as D
for r in rows: r["claimed_at"]=(D.datetime.now(D.timezone.utc)-D.timedelta(days=40)).strftime("%Y-%m-%dT%H:%M:%SZ")
open(p,"w").write("".join(json.dumps(r)+"\n" for r in rows))
PY
listing="$(Q "$d" list --status claimed)"
grep -q "STALE-CLAIM(40d) by round:claude:Z@box" <<<"$listing" \
  && ok C4 "stale badge names the round that holds it" \
  || bad C4 "badge lacks holder: $listing"
d="$TMP/c4b"; seed "$d" "legacy hold"; id="$(only_id "$d")"; Q "$d" claim "$id" >/dev/null
python3 - "$d/loop-queue.jsonl" <<'PY'
import json,sys
p=sys.argv[1]; rows=[json.loads(l) for l in open(p) if l.strip()]
import datetime as D
for r in rows: r.pop("claimed_by",None); r["claimed_at"]=(D.datetime.now(D.timezone.utc)-D.timedelta(days=40)).strftime("%Y-%m-%dT%H:%M:%SZ")
open(p,"w").write("".join(json.dumps(r)+"\n" for r in rows))
PY
listing="$(Q "$d" list --status claimed)"
grep -q "STALE-CLAIM(40d) by ?" <<<"$listing" \
  && ok C4b "a pre-stamp claim reads 'by ?', not a fabricated owner" \
  || bad C4b "legacy badge: $listing"

# ── C5: list --json passes claimed_by through as stored data ───────────────
d="$TMP/c1"
Q "$d" list --status claimed --json | python3 -c "
import json,sys; r=json.load(sys.stdin)[0]
sys.exit(0 if r.get('claimed_by')=='round:claude:X @box' and 'claimed_by' not in r['derived'] else 1)" \
  && ok C5 "list --json carries claimed_by as a stored field" \
  || bad C5 "claimed_by missing from list --json or leaked into derived"

# ── C6: claimed_by is MUTABLE — poisoned twins still collapse ──────────────
d="$TMP/c6"; seed "$d" "merge poisoned"
python3 - "$d/loop-queue.jsonl" <<'PY'
import json,sys
p=sys.argv[1]; r=json.loads(open(p).readline())
twin=dict(r, status="claimed", claimed_at="2026-09-01T00:00:00Z", claimed_by="round:claude:A@box")
open(p,"w").write(json.dumps(r)+"\n"+json.dumps(twin)+"\n")
PY
out="$(Q "$d" fsck 2>&1)"; rc=$?
# fsck exits 1 while a duplicated incarnation is left in place, 0 on "clean" — and "clean"
# prints "no duplicated incarnations", so the exit code is the discriminating signal.
[ "$rc" -eq 1 ] && grep -q "⚠ duplicated" <<<"$out" && ok C6 "fsck sees twins differing only in claimed_by as ONE incarnation" \
  || bad C6 "fsck missed the poisoned pair: $out"

# ── C7 (real path): harness-agent-run carries a round identity to the claim ─
d="$TMP/c7"; seed "$d" "launcher holder"; id="$(only_id "$d")"
cat > "$TMP/fake-claude" <<STUB
#!/usr/bin/env bash
python3 "$ROOT/bin/loop-queue" claim "$id" >/dev/null
echo '{"result":"stub","usage":{}}'
STUB
chmod +x "$TMP/fake-claude"
# An outer LOOP_QUEUE_CLAIMANT is passed IN on purpose: the launcher must mint its own round
# identity, never inherit one (an inherited name would stamp this round's claims wrongly).
( cd "$TMP" && env -u ORCHESTRATORMAXXING_HARNESS_CHILD -u HARNESS_HOST LOOP_QUEUE_CLAIMANT="outer:leak" LOOP_QUEUE_DIR="$d" \
    CLAUDE_BIN="$TMP/fake-claude" HARNESS_RESULTS_DIR="$TMP/results" HARNESS_TIMEOUT_SECONDS=60 \
    bash "$ROOT/bin/harness-agent-run" self-improve >/dev/null 2>&1 )
got="$(by "$d")"
case "$got" in
  round:claude:20*Z@*) ok C7 "harness-agent-run → agent → claim stamps round:claude:<ts>@<host> (never an inherited name)" ;;
  *) bad C7 "claimed_by=$got after a launcher round" ;;
esac

echo "loop-queue-claimant: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
