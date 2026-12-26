#!/usr/bin/env python3
"""agent-clients-watch — contract for the deployed T3 drift check.

Hermetic: the checker is runpy-loaded from bin/harness-verify and driven with an injected HOME
and runner. C6 crosses a real subprocess boundary (a real executable on disk, no injected runner).

  C1  agent-clients not deployed          -> silent (machine without the clients stays green)
  C2  --check exit 0                      -> no issues
  C3  --check exit 1 with DRIFT lines     -> exactly one ERROR naming every drift key
  C4  --check exit 2 (unparseable)        -> WARN, never error ("couldn't measure" != "failed")
  C5  runner times out / crashes          -> WARN, never error
  C6  real executable printing a DRIFT    -> ERROR via the real subprocess path
"""
import os
import runpy
import stat
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FAILS = []

_mod = runpy.run_path(os.path.join(ROOT, "bin", "harness-verify"), run_name="__contract__")
check = _mod["agent_clients_drift_ok"]


def expect(label, cond, detail=""):
    if cond:
        print(f"  ok  {label}")
    else:
        FAILS.append(f"{label}: {detail}")


def deployed_home():
    home = tempfile.mkdtemp(prefix="ac-watch.")
    os.makedirs(os.path.join(home, ".local", "bin"))
    tool = os.path.join(home, ".local", "bin", "agent-clients")
    with open(tool, "w") as fh:
        fh.write("#!/bin/sh\nexit 0\n")
    os.chmod(tool, 0o755)
    return home, tool


def runner_returning(rc, stderr=""):
    def run(argv, timeout):
        assert argv[-1] == "--check", argv
        return rc, stderr
    return run


def errors(issues):
    return [i for i in issues if i[0] == "error"]


def warns(issues):
    return [i for i in issues if i[0] == "warn"]


# C1
empty = tempfile.mkdtemp(prefix="ac-watch-empty.")
called = []
issues = check(ROOT, home=empty, runner=lambda argv, timeout: called.append(argv) or (0, ""))
expect("C1 not deployed -> silent, nothing run", issues == [] and called == [], f"{issues} {called}")

# C2
home, _ = deployed_home()
issues = check(ROOT, home=home, runner=runner_returning(0))
expect("C2 --check 0 -> no issues", issues == [], issues)

# C3
issues = check(ROOT, home=home, runner=runner_returning(1, "DRIFT host\nDRIFT 0.1.0\nDRIFT port\n"))
errs = errors(issues)
expect("C3 drift -> exactly one error", len(errs) == 1 and not warns(issues), issues)
if errs:
    msg = errs[0][2]
    expect("C3 error names every drift key", all(k in msg for k in ("host", "0.1.0", "port")), msg)

# C4
issues = check(ROOT, home=home, runner=runner_returning(2, "ERROR unreadable client lock"))
expect("C4 exit 2 -> warn only", not errors(issues) and len(warns(issues)) == 1, issues)


# C5
def boom(argv, timeout):
    raise subprocess.TimeoutExpired(argv, timeout)


issues = check(ROOT, home=home, runner=boom)
expect("C5 timeout -> warn only", not errors(issues) and len(warns(issues)) == 1, issues)

# C6 real subprocess crossing
home6, tool6 = deployed_home()
with open(tool6, "w") as fh:
    fh.write('#!/bin/sh\n[ "$1" = "--check" ] || exit 9\necho "DRIFT port" >&2\nexit 1\n')
os.chmod(tool6, stat.S_IRWXU)
issues = check(ROOT, home=home6)
expect("C6 real executable -> error naming port",
       len(errors(issues)) == 1 and "port" in errors(issues)[0][2], issues)

if FAILS:
    for f in FAILS:
        print(f"agent-clients-watch: FAIL {f}", file=sys.stderr)
    sys.exit(1)
print("agent-clients-watch: 6/6 PASS")
