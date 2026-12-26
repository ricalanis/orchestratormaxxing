#!/usr/bin/env bash
# Contract for bin/attention-budget, the policy that decides when an agent
# event may interrupt the operator, and for the opt-in seam that lets
# bin/agent-done-notify consult it.
#
# What it pins:
#   C1  the policy is pure: no clock, file, network or process access
#   C2  a seeded synthetic stream, checked against an independent oracle:
#       no needs-input event is dropped, every event is in exactly one
#       delivery, nothing is held past the end of its protected span
#   C3  named scenarios, fail-open on malformed input, the hold cap
#   C4  an invalid policy file is refused
#   C5  the spool crosses a real file and real processes: a held event is
#       released once, and concurrent writers lose nothing, also when two
#       processes are forced to read the spool at the same moment
#   C6  the tool carries no schedule literal
#   C7  replay and measure print aggregates for a recorded stream
#   C8  the seam in bin/agent-done-notify: with the key unset the policy tool
#       is never started; with it set the notifier obeys the verdict, fails
#       open on every policy fault, and releases a digest exactly once
#   C9  four named mutants of the tool each turn this contract red
#
# No model call, no network. The schedule in the fixtures is synthetic.
# ATTENTION_BUDGET_BIN points the contract at another copy of the tool, which
# is how the mutants in C9 are run.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
HERE="$ROOT/tests/attention-budget"
TOOL="${ATTENTION_BUDGET_BIN:-$ROOT/bin/attention-budget}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

FAILED=0
ok()   { printf '  ok   %s\n' "$1"; }
bad()  { printf '  FAIL %s\n' "$1"; FAILED=1; }
expect() { # expect <name> <actual> <wanted>
  if [[ "$2" == "$3" ]]; then ok "$1"; else bad "$1: got '$2', wanted '$3'"; fi
}

[[ -f "$TOOL" ]] || { echo "attention-budget contract: tool missing: $TOOL" >&2; exit 1; }
export PYTHONDONTWRITEBYTECODE=1
unset ATTENTION_BUDGET_NOW ATTENTION_BUDGET_SPOOL ORCHESTRATORMAXXING_ATTENTION_POLICY 2>/dev/null || true
tool() { python3 "$TOOL" "$@"; }
field() { python3 -c 'import json,sys; print(json.load(sys.stdin).get(sys.argv[1]))' "$1"; }

echo "C1-C4 pure policy"
python3 "$HERE/checks.py" "$TOOL" || FAILED=1

# ── C4 (CLI): an invalid or unreadable policy is refused with exit 2 ────────
echo "C4 policy file"
POLICY="$TMP/policy.json"
cat > "$POLICY" <<'JSON'
{"version": 1,
 "blocks": [
   {"name": "alpha", "days": ["mon", "tue", "wed", "thu", "fri"], "start": "10:10", "end": "16:40"},
   {"name": "beta", "days": [0, 1, 2, 3, 4, 5, 6], "start": "23:20", "end": "05:50", "needs_input": "hold"}
 ],
 "echo_seconds": 90, "dedupe_seconds": 300, "max_hold_minutes": 720}
JSON
set +e
tool check --policy "$POLICY" > "$TMP/check.out" 2> "$TMP/check.err"; rc_ok=$?
printf '{"blocks": [{"name": "x", "days": ["mon"], "start": "nope", "end": "11:00"}]}' > "$TMP/bad.json"
tool check --policy "$TMP/bad.json" > /dev/null 2> "$TMP/bad.err"; rc_bad=$?
tool check --policy "$TMP/absent.json" > /dev/null 2> "$TMP/absent.err"; rc_absent=$?
printf 'not json' > "$TMP/garbage.json"
tool check --policy "$TMP/garbage.json" > /dev/null 2>&1; rc_garbage=$?
set -e
expect "C4c a valid policy passes check" "$rc_ok" 0
expect "C4d an invalid time is exit 2" "$rc_bad" 2
expect "C4e a missing policy file is exit 2" "$rc_absent" 2
expect "C4f a policy that is not JSON is exit 2" "$rc_garbage" 2
if [[ -s "$TMP/bad.err" && -s "$TMP/absent.err" ]]; then ok "C4g a refusal says why on stderr"
else bad "C4g a refusal says why on stderr"; fi

# ── C5: the spool, across a real file and real processes ───────────────────
echo "C5 spool"
export ATTENTION_BUDGET_SPOOL="$TMP/spool"
# 2026-01-05 is a Monday. Local noon is inside "alpha", which ends at 16:40.
at() { python3 -c 'import sys,datetime; print(datetime.datetime.fromisoformat(sys.argv[1]).timestamp())' "$1"; }
NOON="$(at 2026-01-05T12:00:00)"
BEFORE_END="$(at 2026-01-05T16:39:00)"
AFTER_END="$(at 2026-01-05T16:40:30)"
EVENING="$(at 2026-01-05T19:20:00)"
submit() { # submit <now> <id> <kind> <session> <line>
  printf '{"event": {"id": "%s", "kind": "%s", "session": "%s"}, "line": "%s"}' "$2" "$3" "$4" "$5" \
    | ATTENTION_BUDGET_NOW="$1" tool submit --policy "$POLICY"
}

out="$(submit "$NOON" d1 done sess-a 'first line')"
expect "C5a a done inside a block is held" "$(printf '%s' "$out" | field action)" hold
expect "C5b the hold names the end of the block" "$(printf '%s' "$out" | field release_at)" "2026-01-05T16:40:00"
[[ -f "$TMP/spool/state.json" ]] && ok "C5c the held event is on disk" || bad "C5c the held event is on disk"
expect "C5d the spool state is private" "$(stat -c '%a' "$TMP/spool/state.json" 2>/dev/null || stat -f '%Lp' "$TMP/spool/state.json")" 600

out="$(submit "$NOON" d1 done sess-a 'first line')"
expect "C5e the same id submitted again is dropped" "$(printf '%s' "$out" | field action)" drop
out="$(submit "$NOON" n1 needs_input sess-a 'asks')"
expect "C5f needs-input inside a send block goes out" "$(printf '%s' "$out" | field action)" send
out="$(submit "$NOON" i1 idle sess-a 'idle')"
expect "C5g an idle echo of a held done is dropped" "$(printf '%s' "$out" | field action)" drop
submit "$NOON" d2 done sess-b 'second line' > /dev/null
submit "$NOON" d3 done sess-a 'third line' > /dev/null

expect "C5h nothing is released before the block ends" \
  "$(ATTENTION_BUDGET_NOW="$BEFORE_END" tool flush --policy "$POLICY" | field digest)" ""
expect "C5i status counts what is held" \
  "$(ATTENTION_BUDGET_NOW="$BEFORE_END" tool status --policy "$POLICY" --json | field held)" 3

# Two releasers race at the boundary. Exactly one of them gets the digest.
ATTENTION_BUDGET_NOW="$AFTER_END" tool flush --policy "$POLICY" > "$TMP/flush.1" &
ATTENTION_BUDGET_NOW="$AFTER_END" tool flush --policy "$POLICY" > "$TMP/flush.2" &
wait
python3 - "$TMP/flush.1" "$TMP/flush.2" > "$TMP/race.out" <<'PY'
import json, sys
digests = [json.load(open(p))["digest"] for p in sys.argv[1:]]
full = [d for d in digests if d]
text = full[0] if full else ""
print(len(full), text.count("first line"), text.count("second line"), text.count("third line"),
      text.count("×2"))
PY
expect "C5j two racing releasers deliver the digest once, each session once" "$(cat "$TMP/race.out")" "1 0 1 1 1"
expect "C5k a second release finds nothing" \
  "$(ATTENTION_BUDGET_NOW="$AFTER_END" tool flush --policy "$POLICY" | field digest)" ""
expect "C5l nothing stays held" \
  "$(ATTENTION_BUDGET_NOW="$AFTER_END" tool status --policy "$POLICY" --json | field held)" 0
out="$(submit "$EVENING" d9 done sess-a 'open time')"
expect "C5m a done in open time goes out" "$(printf '%s' "$out" | field action)" send

# Twenty writers at once: a lost update would leave fewer than twenty held.
rm -rf "$TMP/spool"
for n in $(seq 1 20); do submit "$NOON" "c$n" done "sess-$n" "line $n" > /dev/null & done
wait
expect "C5n twenty concurrent submits are all held" \
  "$(ATTENTION_BUDGET_NOW="$NOON" tool status --policy "$POLICY" --json | field held)" 20

# An item nobody released is reported, not hidden.
set +e
ATTENTION_BUDGET_NOW="$(at 2026-01-05T17:30:00)" tool status --policy "$POLICY" --gate > "$TMP/gate.out"; rc_gate=$?
ATTENTION_BUDGET_NOW="$NOON" tool status --policy "$POLICY" --gate > /dev/null; rc_calm=$?
set -e
expect "C5o an overdue held item turns the gate red" "$rc_gate" 1
expect "C5p a held item that is not yet due leaves the gate green" "$rc_calm" 0
if [[ "$(wc -l < "$TMP/spool/ledger.jsonl" | tr -d ' ')" -ge 20 ]] \
   && ! grep -c 'line 1' "$TMP/spool/ledger.jsonl" > /dev/null; then
  ok "C5q the decision ledger records every decision and no text"
else bad "C5q the decision ledger records every decision and no text"; fi

# The two races above only happen to overlap. These two are forced: each
# process waits inside the read of the spool until the other has read too, so
# without the lock both act on the same state. With it they cannot meet, the
# wait runs out and they run one after the other. The store is what is graded.
rm -rf "$TMP/spool"
forced() { # forced <me> <peer> <now> <tool arguments>
  local me="$1" peer="$2" now="$3"; shift 3
  ATTENTION_BUDGET_NOW="$now" python3 "$HERE/forced.py" "$TOOL" _read_state \
    "$TMP/meet.$me" "$TMP/meet.$peer" 0.5 -- "$@"
}
printf '{"event": {"id": "f1", "kind": "done", "session": "sess-x"}, "line": "forced one"}' \
  | forced a b "$NOON" submit --policy "$POLICY" > /dev/null &
printf '{"event": {"id": "f2", "kind": "done", "session": "sess-y"}, "line": "forced two"}' \
  | forced b a "$NOON" submit --policy "$POLICY" > /dev/null &
wait
expect "C5r two writers forced to read together both keep their event" \
  "$(ATTENTION_BUDGET_NOW="$NOON" tool status --policy "$POLICY" --json | field held)" 2
rm -f "$TMP"/meet.*
forced a b "$AFTER_END" flush --policy "$POLICY" > "$TMP/forced.1" &
forced b a "$AFTER_END" flush --policy "$POLICY" > "$TMP/forced.2" &
wait
expect "C5s two releasers forced to read together deliver one digest" \
  "$(python3 -c 'import json,sys; print(sum(1 for p in sys.argv[1:] if json.load(open(p))["digest"]))' "$TMP/forced.1" "$TMP/forced.2")" 1
unset ATTENTION_BUDGET_SPOOL

# ── C6: no schedule in the tool ─────────────────────────────────────────────
echo "C6 literals"
if grep -nE '(^|[^0-9])[0-2]?[0-9]:[0-5][0-9]([^0-9]|$)' "$TOOL" > "$TMP/literals.out"; then
  bad "C6a the tool contains a clock time: $(head -n 2 "$TMP/literals.out" | tr '\n' ' ')"
else ok "C6a the tool contains no clock time"; fi

# ── C7: replay and measure over a recorded stream ──────────────────────────
echo "C7 replay"
python3 - "$TMP/events.jsonl" <<'PY'
import datetime, json, sys
base = datetime.datetime(2026, 1, 5).timestamp()      # Monday, local midnight
rows = [
    (11 * 3600, "done", "a"), (11 * 3600 + 30, "done", "b"), (12 * 3600, "needs_input", "a"),
    (19 * 3600, "done", "a"), (19 * 3600 + 63, "idle", "a"),
    (86400 + 2 * 3600, "needs_input", "c"), (86400 + 3 * 3600, "done", "c"),
]
with open(sys.argv[1], "w") as out:
    for offset, kind, session in rows:
        out.write(json.dumps({"ts": base + offset, "kind": kind, "session": session}) + "\n")
PY
tool replay --policy "$POLICY" --events "$TMP/events.jsonl" --days 2 > "$TMP/replay.json"
python3 - "$TMP/replay.json" > "$TMP/replay.out" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
d = r["needs_input_added_delay_seconds"]
print(r["before"]["pushes"], r["before"]["inside_protected"], r["after"]["inside_protected"],
      r["after"]["digests"], r["dropped"], r["needs_input_dropped"], r["exactly_once"],
      d["n"], int(d["p50"]), int(d["p95"]))
PY
# 7 pushes before, 5 inside a block. After: the two held done at 11 become one
# digest at 16:40, the request at noon passes, the idle echo is dropped, and
# the night request and done wait together for 05:50 (3 h 50 min).
expect "C7a replay reports before, after, drops and delay" "$(cat "$TMP/replay.out")" "7 5 1 2 1 0 True 2 0 13800"
tool measure --policy "$POLICY" --events "$TMP/events.jsonl" > "$TMP/measure.json"
python3 - "$TMP/measure.json" > "$TMP/measure.out" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
print(m["events"], m["done"], m["needs_input"], m["inside_protected"],
      m["by_block"]["alpha"]["done"], m["by_block"]["beta"]["needs_input"],
      m["by_day"]["2026-01-05"]["by_hour"]["11"]["done"])
PY
expect "C7b measure counts by block, day and hour" "$(cat "$TMP/measure.out")" "7 4 3 5 2 1 2"
set +e
printf '{"ts": "soon", "kind": "done"}\n' | tool replay --policy "$POLICY" --events - > /dev/null 2>&1; rc_stream=$?
set -e
expect "C7c a malformed stream is exit 2" "$rc_stream" 2

# ── C8: the opt-in seam in agent-done-notify ───────────────────────────────
echo "C8 seam"
NOTIFY="${ATTENTION_NOTIFY_BIN:-$ROOT/bin/agent-done-notify}"
SEAM="$TMP/seam"
mkdir -p "$SEAM/bin" "$SEAM/home" "$SEAM/msgs" "$SEAM/real" "$SEAM/stub" "$SEAM/alone"
SEAM_CALLS="$SEAM/calls"; : > "$SEAM_CALLS"
cat > "$SEAM/bin/hermes" <<'SH'
#!/bin/sh
printf '%s\n' "$*" >> "$CALLS"
n=$(awk 'END { print NR }' "$CALLS")
cat > "$MSGDIR/msg.$n"
SH
chmod +x "$SEAM/bin/hermes"
# The notifier looks for the policy tool beside itself first, so each copy
# below sits next to the tool it should find: the one under test, a stub, none.
cp "$NOTIFY" "$SEAM/real/agent-done-notify"; cp "$TOOL" "$SEAM/real/attention-budget"
cp "$NOTIFY" "$SEAM/stub/agent-done-notify"
cp "$NOTIFY" "$SEAM/alone/agent-done-notify"
python3 - "$POLICY" "$SEAM/policy.json" <<'PY'
import json, sys
policy = json.load(open(sys.argv[1]))
policy["engaged_minutes"] = 20
json.dump(policy, open(sys.argv[2], "w"))
PY
printf 'ORCHESTRATORMAXXING_NOTIFY_TARGET=telegram:100:4242\n' > "$SEAM/fleet-off.env"
printf 'ORCHESTRATORMAXXING_NOTIFY_TARGET=telegram:100:4242\nORCHESTRATORMAXXING_ATTENTION_POLICY=%s\n' \
  "$SEAM/policy.json" > "$SEAM/fleet-on.env"
printf 'ORCHESTRATORMAXXING_NOTIFY_TARGET=telegram:100:4242\nORCHESTRATORMAXXING_ATTENTION_POLICY=%s\n' \
  "$SEAM/no-such-policy.json" > "$SEAM/fleet-broken.env"
# Two transcripts: one whose prompt was typed a minute ago, one three hours ago.
python3 - "$SEAM" <<'PY'
import datetime, json, sys
now = datetime.datetime.now(datetime.timezone.utc)
for name, age, text in (("fresh", 60, "fresh answer"), ("stale", 3 * 3600, "stale answer")):
    stamp = (now - datetime.timedelta(seconds=age)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    rows = [
        {"type": "user", "timestamp": stamp, "message": {"role": "user", "content": "do it"}},
        {"type": "assistant", "timestamp": stamp,
         "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}},
    ]
    with open(f"{sys.argv[1]}/{name}.jsonl", "w") as out:
        out.write("".join(json.dumps(r) + "\n" for r in rows))
PY
pushes() { awk 'END { print NR }' "$SEAM_CALLS"; }
notify() { # notify <copy> <fleet-env> <now> <payload> [notifier args]
  local copy="$1" fleet="$2" now="$3" payload="$4"; shift 4
  printf '%s' "$payload" | env -i HOME="$SEAM/home" PATH="$SEAM/bin:/usr/bin:/bin" \
    CALLS="$SEAM_CALLS" MSGDIR="$SEAM/msgs" PYTHONDONTWRITEBYTECODE=1 \
    ORCHESTRATORMAXXING_FLEET_ENV="$fleet" ATTENTION_BUDGET_NOW="$now" \
    ATTENTION_BUDGET_SPOOL="$SEAM/spool" STUB_LOG="$SEAM/stub.log" \
    python3 "$SEAM/$copy/agent-done-notify" "$@"
}
stop()  { printf '{"hook_event_name":"Stop","session_id":"%s","cwd":"/work/demo","transcript_path":"%s"}' "$1" "$SEAM/$2.jsonl"; }
ask()   { printf '{"hook_event_name":"Notification","session_id":"%s","cwd":"/work/demo","message":"wants to run a command","notification_type":"%s"}' "$1" "$2"; }
codex() { printf '{"hook_event_name":"Stop","session_id":"%s","cwd":"/work/demo","last_assistant_message":"codex answer"}' "$1"; }
ON="$SEAM/fleet-on.env"; OFF="$SEAM/fleet-off.env"

# Key unset: one push per event, and the policy tool is never started.
cat > "$SEAM/stub/attention-budget" <<'PY'
import os, sys
open(os.environ["STUB_LOG"], "a").write(" ".join(sys.argv[1:3]) + "\n")
print('{"action": "hold", "digest": ""}')
PY
: > "$SEAM/stub.log"
notify stub "$OFF" "$NOON" "$(stop u1 stale)"
notify stub "$OFF" "$NOON" "$(ask u2 permission_prompt)"
notify stub "$OFF" "$NOON" "" --flush
expect "C8a key unset: every event is pushed, as before" "$(pushes)" 2
expect "C8b key unset: the policy tool is never started" "$(wc -c < "$SEAM/stub.log" | tr -d ' ')" 0
[[ ! -e "$SEAM/spool" ]] && ok "C8c key unset: no spool is created" || bad "C8c key unset: no spool is created"

# Key set: the notifier obeys the verdict it is given.
notify stub "$ON" "$NOON" "$(stop u3 stale)"
expect "C8d key set: a held event is not pushed" "$(pushes)" 2
expect "C8e key set: the policy tool is asked once, through submit" "$(cat "$SEAM/stub.log")" "submit --policy"

# Fail-open: every way the policy can fail still pushes.
printf 'print("not json")\n' > "$SEAM/stub/attention-budget"
notify stub "$ON" "$NOON" "$(stop u4 stale)"
expect "C8f an answer that is not JSON still pushes" "$(pushes)" 3
printf 'import sys\nsys.exit(3)\n' > "$SEAM/stub/attention-budget"
notify stub "$ON" "$NOON" "$(stop u5 stale)"
expect "C8g a failing policy tool still pushes" "$(pushes)" 4
printf 'import time\ntime.sleep(20)\n' > "$SEAM/stub/attention-budget"
started=$(date +%s)
notify stub "$ON" "$NOON" "$(stop u6 stale)"
took=$(( $(date +%s) - started ))
expect "C8h a hung policy tool still pushes" "$(pushes)" 5
if [[ "$took" -le 8 ]]; then ok "C8i a hung policy tool costs the hook a few seconds, not its budget"
else bad "C8i a hung policy tool took ${took}s"; fi
notify real "$SEAM/fleet-broken.env" "$NOON" "$(stop u7 stale)"
expect "C8j an unreadable policy file still pushes" "$(pushes)" 6
notify alone "$ON" "$NOON" "$(stop u8 stale)"
expect "C8k a missing policy tool still pushes" "$(pushes)" 7

# Key set, real tool, inside a block.
: > "$SEAM_CALLS"; rm -rf "$SEAM/spool" "$SEAM/msgs"; mkdir -p "$SEAM/msgs"
notify real "$ON" "$NOON" "$(stop r1 stale)"
expect "C8l a done inside a block is held" "$(pushes)" 0
notify real "$ON" "$NOON" "$(stop r2 fresh)"
expect "C8m a done the operator just asked for is pushed" "$(pushes)" 1
notify real "$ON" "$NOON" "$(ask r3 permission_prompt)"
expect "C8n needs-input inside a block is pushed" "$(pushes)" 2
notify real "$ON" "$NOON" "$(ask r1 idle_prompt)"
expect "C8o an idle prompt after a held done is not pushed" "$(pushes)" 2
notify real "$ON" "$NOON" "$(codex r4)" --agent codex
expect "C8p a done from another host is held too" "$(pushes)" 2
notify real "$ON" "$BEFORE_END" "" --flush
expect "C8q a flush before the block ends pushes nothing" "$(pushes)" 2
notify real "$ON" "$AFTER_END" "" --flush
expect "C8r a flush after the block ends pushes one digest" "$(pushes)" 3
if grep -c 'Resumen: 2 avisos' "$SEAM/msgs/msg.3" > /dev/null \
   && grep -c 'Claude terminó' "$SEAM/msgs/msg.3" > /dev/null \
   && grep -c 'Codex terminó' "$SEAM/msgs/msg.3" > /dev/null \
   && ! grep -c 'stale answer' "$SEAM/msgs/msg.3" > /dev/null; then
  ok "C8s the digest names both held events and carries no summary text"
else bad "C8s the digest names both held events and carries no summary text"; fi
notify real "$ON" "$AFTER_END" "" --flush
expect "C8t a second flush pushes nothing" "$(pushes)" 3

# Without a timer, the next hook event releases what is due, after its own push.
notify real "$ON" "$(at 2026-01-06T12:00:00)" "$(stop r5 stale)"
notify real "$ON" "$(at 2026-01-06T19:20:00)" "$(codex r6)" --agent codex
expect "C8u the next event after the block releases the digest" "$(pushes)" 5
if grep -c 'Codex terminó' "$SEAM/msgs/msg.4" > /dev/null \
   && grep -c 'Resumen: 1 avisos' "$SEAM/msgs/msg.5" > /dev/null; then
  ok "C8v the event's own push comes first, then the digest"
else bad "C8v the event's own push comes first, then the digest"; fi

# What counts as the prompt that began a turn. Only a typed prompt does.
python3 - "$SEAM" <<'PY'
import datetime, json, sys
now = datetime.datetime.now(datetime.timezone.utc)
def stamp(age):
    return (now - datetime.timedelta(seconds=age)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
def user(age, content="do it", **extra):
    return dict({"type": "user", "timestamp": stamp(age),
                 "message": {"role": "user", "content": content}}, **extra)
def assistant(age, text):
    return {"type": "assistant", "timestamp": stamp(age),
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}
files = {
    # A prompt three hours old, then newer entries that are not prompts.
    "tricky": [
        user(3 * 3600),
        user(60, [{"type": "tool_result", "tool_use_id": "t", "content": "ok"}]),
        user(60, isMeta=True), user(60, isCompactSummary=True), user(60, isSidechain=True),
        user(60, promptSource="system"), user(60, origin={"kind": "task-notification"}),
        {"type": "system", "timestamp": stamp(60), "subtype": "note"},
        assistant(60, "tricky answer"),
    ],
    "noprompt": [assistant(60, "no prompt answer")],
    # A stale prompt, more output than the tail holds, then a fresh prompt.
    "long": [user(3 * 3600)] + [assistant(600, "x" * 1000) for _ in range(90)]
            + [user(60, origin={"kind": "human"}), assistant(30, "long answer")],
    # A prompt typed with an attachment arrives as a list of blocks.
    "blocks": [user(60, [{"type": "text", "text": "do it"}]), assistant(30, "blocks answer")],
}
# A stamp without a fraction of a second is still a time.
plain = dict(user(60), timestamp=(now - datetime.timedelta(seconds=60)).strftime("%Y-%m-%dT%H:%M:%SZ"))
files["plain"] = [plain, assistant(30, "plain answer")]
for name, rows in files.items():
    with open(f"{sys.argv[1]}/{name}.jsonl", "w") as out:
        out.write("".join(json.dumps(r) + "\n" for r in rows))
PY
: > "$SEAM_CALLS"; rm -rf "$SEAM/spool"
notify real "$ON" "$NOON" "$(stop t1 tricky)"
expect "C8x tool results, summaries and background notices are not prompts" "$(pushes)" 0
notify real "$ON" "$NOON" "$(stop t2 noprompt)"
expect "C8y a transcript with no prompt is not engagement" "$(pushes)" 0
notify real "$ON" "$NOON" '{"hook_event_name":"Stop","session_id":"t3","cwd":"/work/demo","transcript_path":"/nonexistent/transcript.jsonl"}'
expect "C8z an unreadable transcript is not engagement, and not an error" "$(pushes)" 0
notify real "$ON" "$NOON" '{"hook_event_name":"Stop","session_id":"t4","cwd":"/work/demo"}'
expect "C8aa a payload without a transcript is held like any other" "$(pushes)" 0
notify real "$ON" "$NOON" "$(stop t5 long)"
expect "C8ab the latest prompt is found at the end of a long transcript" "$(pushes)" 1
expect "C8ac four events are held" \
  "$(ATTENTION_BUDGET_SPOOL="$SEAM/spool" ATTENTION_BUDGET_NOW="$NOON" tool status --policy "$SEAM/policy.json" --json | field held)" 4
notify real "$ON" "$NOON" "$(stop t6 blocks)"
expect "C8af a prompt made of blocks is a prompt" "$(pushes)" 2
notify real "$ON" "$NOON" "$(stop t7 plain)"
expect "C8ag a prompt stamped without a fraction of a second is a prompt" "$(pushes)" 3
# Only a Claude transcript says when a Claude turn began. Another host's done
# is never judged by one, even when its payload names a transcript.
notify real "$ON" "$NOON" '{"hook_event_name":"Stop","session_id":"t8","cwd":"/work/demo","last_assistant_message":"codex answer","transcript_path":"'"$SEAM/fresh.jsonl"'"}' --agent codex
expect "C8ah another host's done is not judged by a Claude transcript" "$(pushes)" 3
# A fault inside the seam itself: this session id cannot be encoded, so
# building the event fails before the policy is asked. Without a policy the
# event is pushed, and it must be pushed with one.
notify real "$ON" "$NOON" '{"hook_event_name":"Stop","session_id":"\ud83d","cwd":"/work/demo","last_assistant_message":"codex answer"}' --agent codex
expect "C8ai a fault inside the seam still pushes" "$(pushes)" 4

# A verdict only counts when the policy tool exits cleanly.
printf 'import sys\nprint(%s)\nsys.exit(3)\n' "'{\"action\": \"hold\"}'" > "$SEAM/stub/attention-budget"
notify stub "$ON" "$NOON" "$(stop u9 stale)"
expect "C8ad a verdict from a tool that exits non-zero is ignored" "$(pushes)" 5

# A host that fires the same event twice gets one push. The id is bucketed by
# ten seconds of wall clock, so a pair that straddles a bucket edge is retried
# once: the retry cannot straddle another edge.
: > "$SEAM_CALLS"; rm -rf "$SEAM/spool"
twice() { local before; before="$(pushes)"
  notify real "$ON" "$EVENING" "$(codex "$1")" --agent codex
  notify real "$ON" "$EVENING" "$(codex "$1")" --agent codex
  echo $(( $(pushes) - before )); }
got="$(twice dd1)"; [[ "$got" == 1 ]] || got="$(twice dd2)"
expect "C8ae the same event delivered twice is pushed once" "$got" 1
if grep -nE '(^|[^0-9])[0-2]?[0-9]:[0-5][0-9]([^0-9]|$)' "$NOTIFY" > "$TMP/literals2.out"; then
  bad "C8w the notifier contains a clock time: $(head -n 2 "$TMP/literals2.out" | tr '\n' ' ')"
else ok "C8w the notifier contains no clock time"; fi

# ── C9: the contract fails against each named mutant ────────────────────────
if [[ -z "${ATTENTION_BUDGET_SKIP_MUTANTS:-}" ]]; then
  echo "C9 mutants"
  if "$HERE/mutants.sh" "$TMP/mutants" > "$TMP/mutants.out" 2>&1; then
    ok "C9 each named mutant turns the contract red ($(grep -c '^killed' "$TMP/mutants.out") of 4)"
  else
    bad "C9 a named mutant survived"; sed 's/^/      /' "$TMP/mutants.out"
  fi
fi

if [[ "$FAILED" -ne 0 ]]; then
  echo "attention-budget contract: FAILED"
  exit 1
fi
echo "attention-budget contract: OK"
