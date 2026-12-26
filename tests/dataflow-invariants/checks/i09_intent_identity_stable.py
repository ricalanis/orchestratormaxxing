#!/usr/bin/env python3
"""I09 — harness state.

Flow: hermes-watch reads live dashboard signals -> one intent per tripped
watcher -> `intent-queue add` -> id = hash(kind + text) -> dedupe against
open items, refuse re-adding a dismissed one ("dismiss is sticky").

The watchers put the live reading in the text (a rate, a ratio, hours waited),
so the same standing condition hashed to a new id whenever the number moved and
one slow cycle became one open row per reading.

Not asserted here: what a dismissal should mean once the reading changes. Today
a dismissed intent returns with the next reading; how long a "no" should hold
is the operator's decision (see the findings document).

No network: the dashboard read is replaced by canned readings; the enqueue is
the real `intent-queue` CLI in a separate process against a real file.
"""
import importlib.machinery
import importlib.util
import os
import sys

import dfi

ID = "I09"
INVARIANT = "one standing business condition is one open intent: a new reading of the same condition does not add another"

qdir = dfi.SBX / "intents"
qdir.mkdir()
os.environ["INTENT_QUEUE_DIR"] = str(qdir)
os.environ.pop("INTENT_QUEUE_TS", None)
IQ = dfi.tool("intent-queue")

loader = importlib.machinery.SourceFileLoader("dfi_hermes_watch", dfi.tool("hermes-watch"))
spec = importlib.util.spec_from_loader("dfi_hermes_watch", loader)
watch = importlib.util.module_from_spec(spec)
loader.exec_module(watch)


def reading(rate_done, ratio, wip, oldest, cycle="Cycle FX-1"):
    return {
        "/api/velocity": {"cycles": [{"status": "active", "name": cycle,
                                      "committed": 100, "velocity": rate_done}]},
        "/api/growth/cltv-cac": {"totals": {"ratio": ratio}},
        "/api/review-queue": {"wip": wip, "wait_hours": {"oldest_open_hours": oldest},
                              "rework_events": 1},
    }


def tick(data):
    watch._get = lambda base, path, timeout=8: data.get(path)
    sys.argv = ["hermes-watch", "--url", "http://fixture.invalid"]
    out = sys.stdout
    sys.stdout = open(os.devnull, "w")
    try:
        watch.main()
    except SystemExit:
        pass
    finally:
        sys.stdout.close()
        sys.stdout = out


def items(kind=None, status=None):
    rows = dfi.jsonl(qdir / "intent-queue.jsonl")
    return [r for r in rows if (kind is None or r["kind"] == kind)
            and (status is None or r["status"] == status)]


problems = []

tick(reading(55, 2.1, 6, 10.5))
first = items(status="open")
if sorted(r["kind"] for r in first) != ["cltv-cac-low", "review-wip-high", "velocity-gap"]:
    problems.append(f"fixture: expected three tripped watchers, got {[r['kind'] for r in first]}")
    dfi.finish(ID, INVARIANT, problems)

# Same three conditions an hour later; only the readings moved.
tick(reading(52, 2.3, 7, 11.5))
for kind in ("velocity-gap", "cltv-cac-low", "review-wip-high"):
    n = len(items(kind, "open"))
    if n != 1:
        problems.append(f"{kind}: {n} open intents for one standing condition "
                        f"({[r['intent'][:48] for r in items(kind, 'open')]})")

# A round that claimed the intent is working on it: still one row, not a second.
cc = items("cltv-cac-low")[0]["id"]
c = dfi.run(["python3", IQ, "claim", cc])
if c.returncode != 0:
    problems.append(f"fixture: claim failed: {c.stderr.strip()[-200:]}")
tick(reading(52, 2.6, 7, 11.5))
if len(items("cltv-cac-low")) != 1:
    problems.append(f"a claimed cltv-cac-low intent was duplicated by a new reading "
                    f"({len(items('cltv-cac-low'))} rows)")

# A different subject is a different intent: the next cycle must not be swallowed,
# and neither must a cycle whose name merely starts with an open one's.
tick(reading(40, 2.6, 1, 0.5, cycle="Cycle FX-2"))
if len(items("velocity-gap", "open")) != 2:
    problems.append(f"after a second cycle tripped: {len(items('velocity-gap', 'open'))} "
                    "open velocity-gap intents, expected 2 (one per cycle)")
tick(reading(40, 2.6, 1, 0.5, cycle="Cycle FX-10"))
if len(items("velocity-gap", "open")) != 3:
    problems.append(f"cycle 'Cycle FX-10' was taken for 'Cycle FX-1': "
                    f"{len(items('velocity-gap', 'open'))} open velocity-gap intents, expected 3")

# Once the operator resolves an intent, the condition coming back is news again.
rw = items("review-wip-high", "open")[0]["id"]
r = dfi.run(["python3", IQ, "resolve", rw, "--note", "handled"])
if r.returncode != 0:
    problems.append(f"fixture: resolve failed: {r.stderr.strip()[-200:]}")
tick(reading(40, 2.6, 9, 20.5, cycle="Cycle FX-10"))
if not items("review-wip-high", "open"):
    problems.append("a resolved review-wip-high condition that returned was not raised again")

# A queue the watcher cannot read must not swallow a signal. (The other two
# readings repeat texts already in the queue, so only the new cycle is new.)
stub = dfi.SBX / "stub" / "intent-queue"       # `list` fails, everything else is the real tool
stub.parent.mkdir()
stub.write_text("#!/usr/bin/env python3\n"
                "import os, sys\n"
                "if sys.argv[1:2] == ['list']:\n"
                "    sys.exit(1)\n"
                f"os.execv(sys.executable, [sys.executable, {IQ!r}] + sys.argv[1:])\n")
watch._intent_queue_bin = lambda: str(stub)
# (a tree that predates standing_intents never reads the queue at all)
if hasattr(watch, "standing_intents") and watch.standing_intents() is not None:
    problems.append("fixture: the stub queue reads as readable")
before = len(items())
tick(reading(40, 2.1, 9, 20.5, cycle="Cycle FX-3"))
if len(items()) != before + 1:
    problems.append(f"with an unreadable queue the new cycle's intent was not enqueued "
                    f"({len(items()) - before} added, expected 1)")

dfi.finish(ID, INVARIANT, problems)
