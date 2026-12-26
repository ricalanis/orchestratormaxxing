#!/usr/bin/env python3
"""I07 — harness state.

Flow: `/wrap-up` -> `session-log changelog "<text>"` -> read docs/changelog.md
-> prepend the entry -> atomic replace. Several agent sessions end at the same
moment in one project (this cleanup ran six), and each one reports "+ changelog".

Real boundary: two separate processes, one file, forced interleaving.
"""
import os
import subprocess
import sys

import dfi

ID = "I07"
INVARIANT = "every changelog entry session-log accepts is in docs/changelog.md afterwards, also when two sessions wrap up together"

docs = dfi.SBX / "docs"
docs.mkdir()
forced = os.path.join(os.path.dirname(dfi.__file__), "forced.py")
env = dict(os.environ, SESSION_LOG_DIR=str(docs), SESSION_LOG_TS="2026-12-24 10:00")

seed = subprocess.run([sys.executable, dfi.tool("session-log"), "changelog", "seed entry",
                       "--tag", "seed"], capture_output=True, text=True, env=env, cwd=str(dfi.SBX))
problems = []
if seed.returncode != 0:
    problems.append(f"fixture: seed entry failed: {seed.stderr.strip()[-200:]}")


def writer(me, peer, text):
    return subprocess.Popen(
        [sys.executable, forced, dfi.tool("session-log"), "atomic_write", me, peer, "1.5", "--",
         "changelog", text, "--tag", me],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=str(dfi.SBX))


procs = [writer("a", "b", "entry from session alpha"), writer("b", "a", "entry from session beta")]
outs = [p.communicate(timeout=20) for p in procs]
ok = sum(1 for p in procs if p.returncode == 0)
for p, (out, err) in zip(procs, outs):
    if p.returncode != 0:
        problems.append(f"writer exited {p.returncode}: {(err or out).strip()[-200:]}")

text = (docs / "changelog.md").read_text() if (docs / "changelog.md").is_file() else ""
kept = [t for t in ("seed entry", "entry from session alpha", "entry from session beta") if t in text]
headings = sum(1 for line in text.splitlines() if line.startswith("## "))
if ok == 2 and len(kept) != 3:
    problems.append(f"2 entries accepted, but the changelog holds only {kept} — "
                    "one session's record of its work is gone")
if headings != 1 + ok:
    problems.append(f"{headings} entries in the file, expected {1 + ok}")

dfi.finish(ID, INVARIANT, problems)
