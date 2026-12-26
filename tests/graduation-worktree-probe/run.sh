#!/usr/bin/env bash
# Contract: a pre-commit harness-verify must see a tenant literal inside the change
# about to be committed (lq-c3cc7128).
#
# Round 2026-09-25 #8 verified 0 errors before AND after, then its commit red the
# graduation gate: the HEAD-only check cannot see an uncommitted (here: brand-new,
# untracked) file. Crosses the real boundary: a real git repo, the real
# bin/core-export, only gitleaks faked. No network.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SCRATCH="$(mktemp -d)"; trap 'rm -rf "$SCRATCH"' EXIT
FAKE_BIN="$SCRATCH/fakebin"; mkdir -p "$FAKE_BIN"
printf '#!/bin/sh\nexit 0\n' > "$FAKE_BIN/gitleaks"; chmod +x "$FAKE_BIN/gitleaks"
export PATH="$FAKE_BIN:$PATH"

SRC="$SCRATCH/src"; mkdir -p "$SRC/bin" "$SRC/tests" "$SRC/deploy"
cd "$SRC"
git init -q -b main . && git config user.email t@t && git config user.name t
printf '#!/bin/sh\necho core\n' > bin/tool
printf 'x\n' > tests/keep
printf '.results/\n' > .gitignore
printf '[allowlist]\n' > .gitleaks.toml
cat > deploy/graduation.manifest <<'MF'
include bin
include tests
block Secret-Host-9
gitleaks-config .gitleaks.toml
MF
git add -A && git commit -qm fixture

python3 - "$ROOT" "$SRC" <<'PY'
import os, runpy, subprocess, sys
root, src = sys.argv[1], sys.argv[2]
hv = runpy.run_path(os.path.join(root, "bin", "harness-verify"))
assert "graduation_gate_findings" in hv, "C0 FAIL: no module-level graduation_gate_findings"
f = lambda: hv["graduation_gate_findings"](src, os.path.join(root, "bin"))
def sh(*a): subprocess.run(a, cwd=src, check=True, capture_output=True)
def write(rel, text):
    with open(os.path.join(src, rel), "w") as fh: fh.write(text)

# C1: clean tree, clean HEAD -> nothing.
assert f() == [], f"C1 FAIL: {f()!r}"

# C2: dirty but clean change -> nothing (no false warn on ordinary work).
write("tests/ok.sh", "echo fine\n")
assert f() == [], f"C2 FAIL: {f()!r}"

# C3: the 2026-09-25 #8 shape — a NEW untracked file carries a blocked literal.
write("tests/new.sh", "host=Secret-Host-9\n")
r = f()
assert len(r) == 1 and r[0][0] == "warn" and "UNCOMMITTED" in r[0][2], f"C3 FAIL: {r!r}"

# C4: same literal in a modified TRACKED file (untracked one removed) -> still warned.
os.unlink(os.path.join(src, "tests/new.sh"))
write("tests/keep", "Secret-Host-9\n")
r = f()
assert len(r) == 1 and r[0][0] == "warn" and "UNCOMMITTED" in r[0][2], f"C4 FAIL: {r!r}"

# C5: ignored scratch never counts (.gitignore honoured).
sh("git", "checkout", "--", "tests/keep")
os.makedirs(os.path.join(src, ".results"), exist_ok=True)
write(".results/scratch", "Secret-Host-9\n")
assert f() == [], f"C5 FAIL: {f()!r}"

# C6: once committed it is an ERROR at HEAD, and exactly one row (no duplicate worktree warn).
write("tests/new.sh", "host=Secret-Host-9\n")
sh("git", "add", "tests/new.sh"); sh("git", "commit", "-qm", "leak")
write("tests/more.sh", "Secret-Host-9\n")
r = f()
assert len(r) == 1 and r[0][0] == "error" and "red at HEAD" in r[0][2], f"C6 FAIL: {r!r}"
print("graduation-worktree-probe: C0-C6 ok")
PY
