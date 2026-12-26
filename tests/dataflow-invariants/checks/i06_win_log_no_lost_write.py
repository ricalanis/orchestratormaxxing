#!/usr/bin/env python3
"""I06 — harness state.

Flow: `win-log add` (the acceptance path of a delegation) -> load the JSONL ->
append -> atomic replace of knowledge/orchestration-wins.jsonl. `win-log match`
later ranks lanes from this file.

Real boundary: two separate processes, one file. The interleaving is forced
(lib/forced.py), not hoped for.
"""
import os
import subprocess
import sys

import dfi

ID = "I06"
INVARIANT = "every win-log add that exits 0 is in the file afterwards, also when two writers overlap"

store = dfi.SBX / "wins"
store.mkdir()
forced = os.path.join(os.path.dirname(dfi.__file__), "forced.py")
env = dict(os.environ, WIN_LOG_DIR=str(store))


def writer(me, peer, task_class):
    return subprocess.Popen(
        [sys.executable, forced, dfi.tool("win-log"), "save", me, peer, "1.5", "--",
         "add", "--class", task_class, "--shape", "single", "--workers", "worker-x",
         "--delivered"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=str(dfi.SBX))


procs = [writer("a", "b", "class-alpha"), writer("b", "a", "class-beta")]
outs = [p.communicate(timeout=20) for p in procs]

problems = []
ok = sum(1 for p in procs if p.returncode == 0)
for p, (out, err) in zip(procs, outs):
    if p.returncode != 0:
        problems.append(f"writer exited {p.returncode}: {(err or out).strip()[-200:]}")
rows = dfi.jsonl(store / "orchestration-wins.jsonl")
classes = sorted(r.get("task_class") for r in rows)
if len(rows) != ok:
    problems.append(f"{ok} adds reported success, {len(rows)} row(s) in the file "
                    f"({classes}) — a recorded win was silently erased")
if ok == 2 and classes != ["class-alpha", "class-beta"]:
    problems.append(f"file holds {classes}, expected both classes")

dfi.finish(ID, INVARIANT, problems)
