#!/usr/bin/env bash
# Contract: bin/mut --isolate PREVENTS a mutant's write into the repo instead of
# only reporting it afterwards (lq-9ada1420, follow-up to the debris guard).
#   C1  without --isolate the escaping mutant lands a file (the fixture really escapes)
#   C2  with --isolate the same mutant writes nothing and no DEBRIS is reported
#   C3  verdict parity: a pure contract scores identically isolated and not
#   C4  a contract that needs repo writes is REFUSED (exit 2) — never a false 1.0
#   C5  src outside a git worktree is refused (exit 2), source untouched
#   C6  no bwrap on PATH is refused (exit 2) — never silently run unisolated
#   C7  an isolated timeout (hit in the baseline run) leaves no contract process alive
#   C8  a bwrap that exists but is DENIED (probe fails) is refused, not trusted
#   C9  linked worktree: the git common dir OUTSIDE the top level is read-only too
#   C10 a contract that writes /dev/null is NOT refused: the sandbox keeps host devices (lq-c65d27e3)
# C5, C6 and C8 run everywhere. The other cases require bwrap on Linux.
set -euo pipefail

repo="$(cd "$(dirname "$0")/../.." && pwd)"
MUT="${MUT_UNDER_TEST:-$repo/bin/mut}"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
fail() { echo "mut-isolate: $*"; exit 1; }

gitrepo="$scratch/repo"; sandbox="$scratch/sandbox"
mkdir -p "$gitrepo" "$sandbox"
git -C "$gitrepo" init -q
cat > "$gitrepo/tool.py" <<'PY'
import os
import sys


def outdir():
    env = os.environ.get("TOOL_OUT")
    if env:
        return env
    return os.path.dirname(os.path.abspath(__file__))


def main():
    with open(os.path.join(outdir(), "artifact.txt"), "w") as fh:
        fh.write("snapshot\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
PY
cat > "$gitrepo/pure.py" <<'PY'
def f(x):
    return x > 2
PY
git -C "$gitrepo" add . && git -C "$gitrepo" -c user.email=t@t -c user.name=t commit -qm base
hash_of() { shasum "$1" | cut -d' ' -f1; }
tool_hash="$(hash_of "$gitrepo/tool.py")"
# `return env -> pass` makes outdir() fall back to the repo dir: a deterministic escape.
escape_cmd="rm -f '$sandbox/artifact.txt'; TOOL_OUT='$sandbox' python3 '$gitrepo/tool.py' && test -f '$sandbox/artifact.txt'"
pure_cmd="python3 -c \"import sys; sys.path.insert(0,'$gitrepo'); import pure; assert pure.f(3) and not pure.f(1)\""

# C5 — not a git worktree: refused before anything is touched
mkdir -p "$scratch/nogit"; cp "$gitrepo/pure.py" "$scratch/nogit/pure.py"
set +e; "$MUT" --src "$scratch/nogit/pure.py" --test "true" --isolate >/dev/null 2>"$scratch/c5.err"; rc=$?; set -e
[ "$rc" -eq 2 ] || fail "C5: non-git src with --isolate exited $rc, expected 2"
# exit 2 alone is also argparse's usage error: pin the refusal's reason, not its code
grep -q "not in one" "$scratch/c5.err" || { cat "$scratch/c5.err"; fail "C5: exit 2 was not the git-worktree refusal"; }
[ ! -e "$scratch/nogit/pure.py.mut-orig" ] || fail "C5: refusal left a backup behind"

# C6 — bwrap missing: PATH carries git only (python3 invoked by absolute path)
mkdir -p "$scratch/bin"; ln -s "$(command -v git)" "$scratch/bin/git"
py="$(command -v python3)"
set +e; PATH="$scratch/bin" "$py" "$MUT" --src "$gitrepo/pure.py" --test "true" --isolate >"$scratch/c6.out" 2>&1; rc=$?; set -e
[ "$rc" -eq 2 ] || { cat "$scratch/c6.out"; fail "C6: missing bwrap exited $rc, expected 2 (ran unisolated?)"; }
grep -q "refusing rather than running unisolated" "$scratch/c6.out" || { cat "$scratch/c6.out"; fail "C6: exit 2 was not the bwrap refusal"; }
[ "$(git -C "$gitrepo" status --porcelain)" = "" ] || fail "C6: refusal changed the worktree"

# C8 — bwrap present but user namespaces denied: the probe, not the PATH lookup, decides
mkdir -p "$scratch/denied"; printf '#!/bin/sh\nexit 1\n' > "$scratch/denied/bwrap"; chmod +x "$scratch/denied/bwrap"
ln -s "$(command -v git)" "$scratch/denied/git"
set +e; PATH="$scratch/denied" "$py" "$MUT" --src "$gitrepo/pure.py" --test "true" --isolate >"$scratch/c8.out" 2>&1; rc=$?; set -e
[ "$rc" -eq 2 ] && grep -q "refusing rather than running unisolated" "$scratch/c8.out" \
  || { cat "$scratch/c8.out"; fail "C8: a denied bwrap exited $rc without the refusal (trusted a failing probe?)"; }

. "$repo/tests/lib/precondition.sh"
harness_need_cmd bwrap "mut-isolate (C5, C6, C8 passed): bwrap"
bwrap --bind / / --ro-bind "$gitrepo" "$gitrepo" /bin/sh -c true >/dev/null 2>&1 \
  || fail "installed bwrap failed the isolation probe"

# C1 — control: unisolated, the escape really lands (else C2 proves nothing)
out="$("$MUT" --src "$gitrepo/tool.py" --test "$escape_cmd" --threshold 0 2>/dev/null)"
[ -f "$gitrepo/artifact.txt" ] || { echo "$out"; fail "C1: fixture no longer escapes — C2 would be vacuous"; }
rm -f "$gitrepo/artifact.txt"

# C2 — isolated: nothing lands, nothing reported, source restored
out="$("$MUT" --src "$gitrepo/tool.py" --test "$escape_cmd" --threshold 0 --isolate 2>"$scratch/c2.err")" \
  || { cat "$scratch/c2.err"; fail "C2: isolated run failed to measure"; }
[ ! -e "$gitrepo/artifact.txt" ] || fail "C2: mutant wrote into the repo despite --isolate"
grep -q "DEBRIS" <<<"$out" && { echo "$out"; fail "C2: isolated run still produced debris"; }
grep -q "^# isolation: bwrap ro:$gitrepo" <<<"$out" || { echo "$out"; fail "C2: isolation not declared in output"; }
[ "$(hash_of "$gitrepo/tool.py")" = "$tool_hash" ] || fail "C2: source not restored"

# C3 — verdict parity on a contract that writes nothing
plain="$("$MUT" --src "$gitrepo/pure.py" --test "$pure_cmd" --threshold 0 --json 2>/dev/null)"
iso="$("$MUT" --src "$gitrepo/pure.py" --test "$pure_cmd" --threshold 0 --json --isolate 2>/dev/null)"
sel() { python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["valid"], d["killed"], d["survived"], [s["line"] for s in d["survivors"]])'; }
p="$(sel <<<"$plain")"; i="$(sel <<<"$iso")"
[ "$p" = "$i" ] || fail "C3: isolation changed verdicts (plain: $p · isolated: $i)"
python3 -c 'import json,sys; assert json.load(sys.stdin)["isolation"] == "off"' <<<"$plain" || fail "C3: unisolated JSON does not say isolation off"
python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["isolation"].startswith("bwrap ro:"), d["isolation"]' <<<"$iso" \
  || fail "C3: JSON does not report isolation"
[ "$(python3 -c 'import json,sys; print(json.load(sys.stdin)["killed"])' <<<"$iso")" -ge 1 ] \
  || fail "C3: isolated run killed nothing — sandbox not running the contract"

# C4 — a contract that needs a repo write: baseline refusal, not a false green
set +e
"$MUT" --src "$gitrepo/pure.py" --test "touch '$gitrepo/.needs-write' && $pure_cmd" --isolate >/dev/null 2>"$scratch/c4.err"; rc=$?
set -e
[ "$rc" -eq 2 ] || { cat "$scratch/c4.err"; fail "C4: repo-writing contract exited $rc under --isolate, expected 2"; }
grep -q "UNMUTATED contract" "$scratch/c4.err" || { cat "$scratch/c4.err"; fail "C4: refusal does not name the baseline"; }
[ ! -e "$gitrepo/pure.py.mut-orig" ] && [ ! -e "$gitrepo/pure.py.mut-lock" ] || fail "C4: refusal left sidecars"
[ "$(git -C "$gitrepo" status --porcelain)" = "" ] || fail "C4: refusal left the worktree dirty"

# C7 — isolated timeout: every contract process is gone afterwards
marker="mut-isolate-sleeper-$$"
"$MUT" --src "$gitrepo/pure.py" --test "$pure_cmd && { python3 -c 'import time; time.sleep(30)' $marker >/dev/null 2>&1 & } ; python3 -c 'import time; time.sleep(30)' $marker" --threshold 0 --timeout 2 --isolate >/dev/null 2>&1 || true
sleep 0.5
if pgrep -f "$marker" >/dev/null; then pkill -f "$marker" || true; fail "C7: an isolated contract's child outlived the run"; fi

# C9 — linked worktree: its .git is a file; refs/objects live in the main repo's
# common dir, outside the top level. A contract writing there must not pass the baseline.
git -C "$gitrepo" worktree add -q --detach "$scratch/linked" >/dev/null 2>&1
common="$(git -C "$scratch/linked" rev-parse --path-format=absolute --git-common-dir)"
case "$common" in "$scratch/linked"/*) fail "C9: fixture common dir is inside the worktree — case is vacuous";; esac
set +e
"$MUT" --src "$scratch/linked/pure.py" --test "touch '$common/mut-escape' && $pure_cmd" --isolate >/dev/null 2>"$scratch/c9.err"; rc=$?
set -e
[ ! -e "$common/mut-escape" ] || fail "C9: contract wrote into the git common dir despite --isolate"
[ "$rc" -eq 2 ] || { cat "$scratch/c9.err"; fail "C9: gitdir-writing contract exited $rc under --isolate, expected 2"; }

# C10 — /dev/null stays writable inside the sandbox. `--bind / /` remounts nodev,
# so every redirect to /dev/null failed EACCES and a pristine contract that only
# silenced output was refused as "needs repo writes" (lq-c65d27e3).
set +e
"$MUT" --src "$gitrepo/pure.py" --test "$pure_cmd >/dev/null 2>&1 && echo quiet >/dev/null" --threshold 0 --json --isolate >"$scratch/c10.out" 2>"$scratch/c10.err"; rc=$?
set -e
[ "$rc" -eq 0 ] || { cat "$scratch/c10.err"; fail "C10: a /dev/null-writing contract exited $rc under --isolate, expected 0"; }
[ "$(sel <"$scratch/c10.out")" = "$p" ] || fail "C10: /dev/null-writing contract changed verdicts under isolation"

echo "mut-isolate contract: 10/10 PASS"
