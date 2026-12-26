#!/usr/bin/env python3
"""I08 — harness state.

Flow: loop-tick watch -> _releasable_reds() snapshot of OPEN machine-enqueued
reds -> a second harness-verify run (minutes) -> `loop-queue resolve <id>`.
Meanwhile a round (another process) may `loop-queue claim` the same item.

The watcher's own rule (loop-tick, _releasable_reds docstring): "a CLAIMED item
belongs to a round in flight; releasing it under that round would make its
ratchet unresolvable".

Real boundary: the claim is a separate `loop-queue` process against the real
queue file, issued while the watcher is between its snapshot and its resolve.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import shutil

import dfi

ID = "I08"
INVARIANT = "the watcher never resolves a queue item that a round claimed while the watcher was confirming"

repo = dfi.git_repo()
(repo / "bin").mkdir()
shutil.copy2(dfi.tool("loop-queue"), repo / "bin" / "loop-queue")
os.environ.update(LOOP_QUEUE_HOST="host-fx", LOOP_QUEUE_DIR=str(repo / "knowledge"),
                  LOOP_QUEUE_CLAIMANT="round-fx")
os.environ.pop("LOOP_QUEUE_TS", None)
os.chdir(repo)                      # loop-tick resolves its tools from the git root of cwd
LQ = str(repo / "bin" / "loop-queue")

loader = importlib.machinery.SourceFileLoader("dfi_loop_tick", dfi.tool("loop-tick"))
spec = importlib.util.spec_from_loader("dfi_loop_tick", loader)
tick = importlib.util.module_from_spec(spec)
loader.exec_module(tick)

flaw = tick.RED_FLAW_PREFIX + "bin/fixture-tool: behavioral contract missing"
problems = []
add = dfi.run(["python3", LQ, "add", flaw, "--layer", "V", "--source", "harness-verify"], cwd=repo)
queue = repo / "knowledge" / "loop-queue.jsonl"
items = dfi.jsonl(queue)
if add.returncode != 0 or len(items) != 1:
    problems.append(f"fixture: add failed ({add.returncode}): {add.stderr.strip()[-200:]}")
    dfi.finish(ID, INVARIANT, problems)
iid = items[0]["id"]
if [it["id"] for it in tick._releasable_reds()] != [iid]:
    problems.append("fixture: the item is not a release candidate, the check would prove nothing")
    dfi.finish(ID, INVARIANT, problems)

claim = {}


def confirming_run():
    """Stands in for the second harness-verify run: the red is absent again, and
    while it ran a round claimed the item."""
    claim["proc"] = dfi.run(["python3", LQ, "claim", iid], cwd=repo)
    return set()


released = tick._release_fixed_reds(set(), confirming_run)
after = dfi.jsonl(queue)[0]

if claim.get("proc") is None or claim["proc"].returncode != 0:
    problems.append("fixture: the concurrent claim did not succeed")
if after["status"] != "claimed":
    problems.append(f"item {iid} is {after['status']!r} after the watcher ran; the round that "
                    f"claimed it now works on an item the queue calls resolved "
                    f"(note: {str(after.get('note'))[:60]!r})")
if released != 0:
    problems.append(f"watcher reports {released} item(s) released")

# The release half must still work when nobody claims (otherwise the queue only grows).
add2 = dfi.run(["python3", LQ, "add", tick.RED_FLAW_PREFIX + "bin/other-tool: gone",
                "--layer", "V", "--source", "harness-verify"], cwd=repo)
if add2.returncode == 0:
    n = tick._release_fixed_reds(set(), lambda: set())
    statuses = sorted(it["status"] for it in dfi.jsonl(queue))
    if n != 1 or statuses.count("resolved") < 1:
        problems.append(f"an unclaimed fixed red was not released (released={n}, {statuses})")

# ── the swap itself, through the CLI ─────────────────────────────────────────
def status(item_id):
    return next(it["status"] for it in dfi.jsonl(queue) if it["id"] == item_id)


r = dfi.run(["python3", LQ, "resolve", iid, "--if-status", "open", "--note", "x"], cwd=repo)
if r.returncode != 1 or "left unchanged" not in r.stderr or status(iid) != "claimed":
    problems.append(f"`resolve --if-status open` on a claimed item: exit {r.returncode}, "
                    f"status {status(iid)!r}, stderr {r.stderr.strip()[-80:]!r} "
                    "(expected exit 1, 'left unchanged', still claimed)")
# A round resolves the item it claimed: plain resolve must stay unconditional.
r = dfi.run(["python3", LQ, "resolve", iid, "--note", "fixed by the round"], cwd=repo)
if r.returncode != 0 or status(iid) != "resolved":
    problems.append(f"plain `resolve` no longer closes a claimed item (exit {r.returncode})")

# ── a loop-queue that predates --if-status must not go quiet ─────────────────
add3 = dfi.run(["python3", LQ, "add", tick.RED_FLAW_PREFIX + "bin/third-tool: gone",
                "--layer", "V", "--source", "harness-verify"], cwd=repo)
third = next((it["id"] for it in dfi.jsonl(queue) if "third-tool" in it["flaw"]), None)
real = repo / "bin" / "loop-queue.real"
os.replace(LQ, real)
(repo / "bin" / "loop-queue").write_text(
    "#!/usr/bin/env python3\n"
    "import os, sys\n"
    "if '--if-status' in sys.argv:\n"
    "    sys.stderr.write('loop-queue: error: unrecognized arguments: --if-status open\\n')\n"
    "    sys.exit(2)\n"
    f"os.execv(sys.executable, [sys.executable, {str(real)!r}] + sys.argv[1:])\n")
os.chmod(repo / "bin" / "loop-queue", 0o755)
said = io.StringIO()
with contextlib.redirect_stderr(said):
    n = tick._release_fixed_reds(set(), lambda: set())
if add3.returncode != 0 or third is None:
    problems.append("fixture: third item was not added")
elif n != 0 or status(third) != "open":
    problems.append(f"with an older loop-queue the watcher released {n} item(s) "
                    f"(status {status(third)!r}); it must release nothing")
elif "--if-status" not in said.getvalue() or "not released" not in said.getvalue():
    problems.append("with an older loop-queue the watcher stopped releasing without saying so: "
                    f"{said.getvalue().strip()[-120:]!r}")

dfi.finish(ID, INVARIANT, problems)
