#!/usr/bin/env python3
"""Turn the output of the rule checks into statuses and compare them with the record.

    rules_report.py <results-dir> <open-rules.json> [--only r03] [--json <out>]

run.sh runs every rules/rNN_*.py and leaves `<name>.out` and `<name>.rc` in
<results-dir>. This script derives one status per rule, prints one line per
rule, and exits 1 when a status is not the one open-rules.json records.

A status is taken from the exit code AND the check's own lines, never from one
of them alone:

  reproduced      exit 10, a `RULE Rnn VIOLATED:` line, and RESULT says reproduced
  not_reproduced  exit 0, a `RULE Rnn HOLDS:` line, and RESULT says not_reproduced
  not_testable    exit 20 and RESULT says not_testable
  error           anything else: a traceback, a timeout, a failed control

`error` is never a reproduction. It differs from every recorded status, so it
always fails the run and shows the check's output.
"""
import json
import re
import sys
from pathlib import Path

STATUSES = ("reproduced", "not_reproduced", "not_testable")


def derive(rule: str, rc: int, out: str):
    result = None
    for line in out.splitlines():
        if line.startswith(f"RULE {rule} RESULT "):
            try:
                result = json.loads(line[len(f"RULE {rule} RESULT "):])
            except ValueError:
                result = None
    said = (result or {}).get("status")
    has = lambda word: any(l.startswith(f"RULE {rule} {word}:") for l in out.splitlines())
    if rc == 10 and said == "reproduced" and has("VIOLATED"):
        return "reproduced", result
    if rc == 0 and said == "not_reproduced" and has("HOLDS") and not has("VIOLATED"):
        return "not_reproduced", result
    if rc == 20 and said == "not_testable" and not has("VIOLATED"):
        return "not_testable", result
    return "error", result


def main() -> int:
    args = sys.argv[1:]
    only, json_out = None, None
    if "--only" in args:
        i = args.index("--only"); only = args[i + 1].lower(); del args[i:i + 2]
    if "--json" in args:
        i = args.index("--json"); json_out = args[i + 1]; del args[i:i + 2]
    results_dir, open_path = Path(args[0]), Path(args[1])

    try:
        recorded = json.loads(open_path.read_text())["rules"]
        if not isinstance(recorded, dict):
            raise ValueError("'rules' is not an object")
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"RULES cannot be compared: {open_path.name} is unreadable ({e})")
        return 1

    observed, changed, report = {}, [], {}
    for rc_file in sorted(results_dir.glob("r[0-9]*.rc")):
        name = rc_file.name[:-3]
        rule = name.split("_")[0].upper()
        out = (results_dir / f"{name}.out").read_text(errors="replace")
        try:
            rc = int(rc_file.read_text().strip())
        except ValueError:
            rc = -1
        status, result = derive(rule, rc, out)
        if rc == 124:
            out += "\nTIMEOUT"
        observed[rule] = status
        want = (recorded.get(rule) or {}).get("observed_status")
        for line in out.splitlines():
            if re.match(rf"RULE {rule} (VIOLATED|HOLDS|NOT TESTABLE)", line):
                print("       " + line)
        if status == want:
            print(f"  rule {rule} {status}, as recorded")
        else:
            changed.append(rule)
            print(f"  RULE {rule} STATUS CHANGED: observed {status}, open-rules.json records "
                  f"{want or 'nothing'}")
            if status == "error":
                print("\n".join("       " + l for l in out.splitlines()[-25:]))
        report[rule] = {"status": status, "exit": rc, "check": f"rules/{name}.py",
                        "recorded": want, "result": result}

    # A rule the record lists but no check ran for is a difference too.
    if only is None:
        for rule in sorted(recorded):
            if rule not in observed:
                changed.append(rule)
                print(f"  RULE {rule} STATUS CHANGED: no check ran, open-rules.json records "
                      f"{recorded[rule].get('observed_status')}")

    if json_out:
        Path(json_out).write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")

    counts = {s: sum(1 for v in observed.values() if v == s) for s in STATUSES}
    print(f"RULES {len(observed)} checked: {counts['reproduced']} reproduced, "
          f"{counts['not_reproduced']} not reproduced, {counts['not_testable']} not testable"
          + (f"; {len(changed)} differ from open-rules.json: {' '.join(changed)}" if changed
             else "; all as recorded in open-rules.json"))
    return 1 if changed else 0


if __name__ == "__main__":
    sys.exit(main())
