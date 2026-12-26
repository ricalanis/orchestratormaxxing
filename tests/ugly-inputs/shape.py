#!/usr/bin/env python3
"""shape.py — the corpus has the shape the contract asks for (check U2).

  - at least 8 surfaces, one or more in each of the 8 input categories
  - at least 120 cases, every one in the shared case format, on a known surface
  - every kind of ugliness in `ugly.KINDS` is represented at least once
  - every store-writing tool has a case where a second process appends to the
    real file on disk while the tool reads it
  - every entry of open-defects.json names a case that exists and a handoff
  - every received case carries its origin

Exit 0 when all hold, 1 otherwise. Reads files only.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ugly  # noqa: E402
from runner import load_cases, load_open  # noqa: E402
from surfaces import CATEGORIES, SURFACES  # noqa: E402

REQUIRED = ("surface", "argv", "stdin", "files", "expect", "origin")
EXPECT = ("exit", "no_traceback", "stdout_json", "store_unchanged_or_atomic", "max_seconds")
# Tools that write a store other processes also write.
STORE_WRITERS = ("bin/loop-queue", "bin/intent-queue", "bin/delegate-ledger", "bin/win-log",
                 "bin/memoryctl", "bin/session-log")


def main():
    problems = []
    synthetic = load_cases([os.path.join(HERE, "cases")])
    received_dir = os.path.join(HERE, "cases-received")
    received = load_cases([received_dir]) if os.path.isdir(received_dir) else []
    cases = synthetic + received
    ids = [c["id"] for c in cases]
    if len(set(ids)) != len(ids):
        problems.append("two cases share an id")
    for case in cases:
        missing = [k for k in REQUIRED if k not in case] + \
                  [f"expect.{k}" for k in EXPECT if k not in case.get("expect", {})]
        if missing:
            problems.append(f"{case['id']}: not in the shared format (missing {', '.join(missing)})")
        if case.get("surface") not in SURFACES:
            problems.append(f"{case['id']}: unknown surface {case.get('surface')!r}")
    for case in received:
        if case.get("origin") in (None, "", "synthetic"):
            problems.append(f"{case['id']}: a received case must carry its origin")
    surfaces = {c["surface"] for c in cases if c.get("surface") in SURFACES}
    categories = {SURFACES[s]["category"] for s in surfaces}
    if len(surfaces) < 8:
        problems.append(f"only {len(surfaces)} surfaces (need 8)")
    for category in CATEGORIES:
        if category not in categories:
            problems.append(f"no case for the input category {category}")
    if len(cases) < 120:
        problems.append(f"only {len(cases)} cases (need 120)")
    kinds = {k for c in cases for k in c.get("kinds", [])}
    for kind in ugly.KINDS:
        if kind not in kinds:
            problems.append(f"no case for the kind of ugliness {kind}")
    racing = {c["surface"] for c in cases if c.get("concurrent")}
    for surface in STORE_WRITERS:
        if surface not in racing:
            problems.append(f"{surface}: no case where a second process appends while it reads")
    known = set(ids)
    for cid, entry in sorted(load_open(os.path.join(HERE, "open-defects.json")).items()):
        if cid not in known:
            problems.append(f"open-defects.json names {cid}, which is not a case")
        if not (isinstance(entry, dict) and entry.get("handoff")):
            problems.append(f"open-defects.json: {cid} names no handoff")
    for problem in problems:
        print(f"shape: {problem}", file=sys.stderr)
    if not problems:
        print(f"shape: {len(cases)} cases ({len(received)} received) on {len(surfaces)} surfaces, "
              f"{len(categories)} categories, {len(kinds & set(ugly.KINDS))} kinds")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
