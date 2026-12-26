#!/usr/bin/env python3
"""I11 — outward actions.

Flow: `core-export --push|--pr` -> select + strip + gate a private temp tree ->
copy it to the shared `.results/core-export/tree` -> sync_and_push/sync_and_pr
read that shared directory -> commit and push to the public repository.

Any second export that is not `--check` (the loop cron graduates after every
green sync; an operator runs `core-export --worktree` to look at a result)
replaces the same shared directory. Publishing is irreversible.

Real boundary: two real core-export processes, a real bare git remote, real
pushes. The second run is placed between the first run's copy and its publish.
"""
import os
import subprocess
import sys
import time

import dfi

ID = "I11"
INVARIANT = "core-export publishes exactly the tree its own run gated, whatever another export writes meanwhile"

home = dfi.SBX / "home"
(home / ".gitconfig").write_text("[user]\n\temail = dfi@example.invalid\n\tname = dfi\n"
                                 "[commit]\n\tgpgsign = false\n[init]\n\tdefaultBranch = main\n")
src, pub, co = dfi.SBX / "src", dfi.SBX / "pub.git", dfi.SBX / "co"
(src / "bin").mkdir(parents=True)
(src / "deploy").mkdir()
(src / "bin" / "tool").write_text("echo committed-v1\n")
(src / "deploy" / "graduation.manifest").write_text("include bin\nblock zzforbiddenzz\n")
problems = []
for argv, cwd in ((["git", "init", "-q", "-b", "main", "."], src),
                  (["git", "add", "-A"], src),
                  (["git", "commit", "-qm", "v1"], src),
                  (["git", "init", "-q", "--bare", "-b", "main", str(pub)], dfi.SBX)):
    r = dfi.run(argv, cwd=cwd)
    if r.returncode != 0:
        problems.append(f"fixture: {' '.join(argv)}: {r.stderr.strip()[-200:]}")
if problems:
    dfi.finish(ID, INVARIANT, problems)

CE = dfi.tool("core-export")
forced = os.path.join(os.path.dirname(dfi.__file__), "forced.py")

# Run A: gates the committed tree and is about to publish it.
a = subprocess.Popen(
    [sys.executable, forced, CE, "sync_and_push", "a", "b", "15", "--",
     "--repo", str(src), "--push", "--remote", str(pub), "--repo-dir", str(co),
     "--allow-no-gitleaks"],
    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=dict(os.environ))
deadline = time.monotonic() + 15
while not (dfi.SBX / "at.a").exists() and a.poll() is None and time.monotonic() < deadline:
    time.sleep(0.02)
if not (dfi.SBX / "at.a").exists():
    out, err = a.communicate(timeout=10)
    problems.append(f"fixture: run A never reached its publish step: {(err or out).strip()[-300:]}")
    dfi.finish(ID, INVARIANT, problems)

# Run B: someone looks at an export of the working tree, which holds an uncommitted edit.
with open(src / "bin" / "tool", "a") as fh:
    fh.write("echo UNCOMMITTED-local-experiment\n")
b = dfi.run([sys.executable, CE, "--repo", str(src), "--worktree", "--allow-no-gitleaks"])
if b.returncode != 0:
    problems.append(f"fixture: run B failed: {b.stderr.strip()[-200:]}")
(dfi.SBX / "at.b").touch()
out, err = a.communicate(timeout=30)
if a.returncode != 0:
    problems.append(f"run A failed (exit {a.returncode}): {(err or out).strip()[-300:]}")

published = dfi.run(["git", "--git-dir", str(pub), "show", "main:bin/tool"])
if published.returncode != 0:
    problems.append(f"nothing was published: {published.stderr.strip()[-200:]}")
elif published.stdout != "echo committed-v1\n":
    problems.append("run A gated the committed tree but published "
                    f"{published.stdout.strip().splitlines()!r} — content it never gated, "
                    "pushed to the public repository")

dfi.finish(ID, INVARIANT, problems)
