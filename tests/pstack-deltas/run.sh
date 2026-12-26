#!/usr/bin/env bash
# Contract: the three pstack behaviors (proof rungs, proven-first triage, ketchup, correct) stay in
# the skills, inside their byte budgets. Offline: reads repo files only, calls no model or agent.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
python3 - "$ROOT" <<'PY'
import json, os, re, sys
root = sys.argv[1]
bad = []

def read(rel):
    p = os.path.join(root, rel)
    if not os.path.isfile(p):
        bad.append(f"missing {rel}")
        return ""
    return open(p, encoding="utf-8").read()

def words(text, ws, rel):
    flat = " ".join(text.lower().split())
    for w in ws:
        if re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", flat) is None:
            bad.append(f"{rel}: missing '{w}'")

rungs = ["asserted", "cited", "walked", "ran", "unproven"]
spec = {
    "skills/verify/SKILL.md": (1900, rungs),
    "skills/review/SKILL.md": (1750, rungs),
    "skills/review-triage/SKILL.md": (3350, ["proven", "unproven"]),
    "skills/ketchup/SKILL.md": (1400, []),
    "skills/correct/SKILL.md": (1300, []),
}
for rel, (budget, ws) in spec.items():
    text = read(rel)
    size = len(text.encode("utf-8"))
    if text and size > budget:
        bad.append(f"{rel}: {size} bytes > {budget}")
    words(text, ws, rel)

for name in ("ketchup", "correct"):
    rel = f"skills/{name}/SKILL.md"
    credit = f"Credit: condensed from the {name} skill in cursor/plugins pstack (MIT)."
    if credit not in read(rel).splitlines():
        bad.append(f"{rel}: missing credit line")

entries = {e["name"]: e for e in json.loads(read("skills/external-stack.json") or '{"skills":[]}')["skills"]}
for name in ("ketchup", "correct"):
    e = entries.get(name)
    if e is None:
        bad.append(f"manifest: missing {name}")
    elif not e.get("targets"):
        bad.append(f"manifest {name}: must carry targets")

for b in bad:
    print("FAIL", b, file=sys.stderr)
sys.exit(1 if bad else 0)
PY
echo "pstack-deltas contract: ok"
