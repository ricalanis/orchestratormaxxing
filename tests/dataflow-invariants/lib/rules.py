"""Shared shape of the candidate-rule checks under rules/.

A rule check answers one question: does today's code violate this candidate
business rule? It is not a regression test. The operator decides which rules
hold; a check only records what the code does today, and run.sh fails when
that recorded status stops being true (open-rules.json).

Every fixture runs in its own child process with its own scratch SQLite file,
because dashboard.db resolves the database path once, at import:

  control    the rule is trivially satisfied. The figure the real code path
             returns must equal the value the check computes from the rows it
             seeded. A control that fails means the check itself is wrong, so
             it is an error and never a verdict.
  violation  the smallest scenario that exercises the finding. Same
             comparison. A rule may have several.

A fixture is a function that returns a list of `measure(what, observed,
expected)`. `observed` comes from the real code path or from a row it wrote;
`expected` is computed by the check from what it seeded.

Exit codes are kept apart from a Python crash (which exits 1) on purpose:

   0  the rule held in every violating scenario        -> not_reproduced
  10  at least one scenario printed `RULE Rnn VIOLATED` -> reproduced
  20  no scenario could be measured                    -> not_testable
   3  a control failed or a fixture could not be built -> error
"""
import json
import os
import subprocess
import sys
import traceback
from pathlib import Path

HOLDS, VIOLATED, NOT_TESTABLE, ERROR = 0, 10, 20, 3


class FixtureError(Exception):
    """The scenario could not be built. Never a reproduction."""


class NotTestable(Exception):
    """The rule cannot be measured here; the message says what the code does instead."""


def measure(what: str, observed, expected) -> dict:
    return {"what": what, "observed": observed, "expected": expected}


def same(a, b) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) < 1e-6
    return a == b


def show(v) -> str:
    if isinstance(v, float) and v == int(v):
        v = int(v)
    if isinstance(v, (dict, list, tuple)):
        return json.dumps(v, sort_keys=True, ensure_ascii=False, default=str)
    return str(v)


def need(cond, why: str) -> None:
    """A fixture precondition. Failing it is a fixture error, not a verdict."""
    if not cond:
        raise FixtureError(why)


def scratch(name: str = "kanban.db"):
    """This fixture's scratch database, built by the project's own schema chain."""
    import dfi
    path = dfi.orch_db(name)
    dfi.orch_migrate()
    return path


def _child(fn) -> None:
    try:
        measures = fn()
    except NotTestable as e:
        print("NOT_TESTABLE " + json.dumps(str(e)))
        sys.exit(NOT_TESTABLE)
    except FixtureError as e:
        print("FIXTURE_ERROR " + json.dumps(str(e)))
        sys.exit(ERROR)
    if not isinstance(measures, list) or not measures:
        print("FIXTURE_ERROR " + json.dumps("the fixture returned no measure"))
        sys.exit(ERROR)
    print("FIXTURE " + json.dumps(measures, default=str))
    sys.exit(0)


def _spawn(script: str, name: str) -> dict:
    """Run one fixture in a child with a private box inside this check's sandbox."""
    box = Path(os.environ["DFI_SBX"]) / f"fx-{name}"
    (box / "home").mkdir(parents=True, exist_ok=True)
    (box / "tmp").mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update(DFI_SBX=str(box), HOME=str(box / "home"), TMPDIR=str(box / "tmp"))
    try:
        r = subprocess.run([sys.executable, script, "--fixture", name], env=env,
                           capture_output=True, text=True,
                           timeout=float(os.environ.get("DFI_FIXTURE_TIMEOUT", "20")))
    except subprocess.TimeoutExpired:
        return {"kind": "error", "detail": "fixture timed out"}
    out = r.stdout.strip().splitlines()
    last = out[-1] if out else ""
    if r.returncode == 0 and last.startswith("FIXTURE "):
        return {"kind": "measures", "measures": json.loads(last[len("FIXTURE "):])}
    if r.returncode == NOT_TESTABLE and last.startswith("NOT_TESTABLE "):
        return {"kind": "not_testable", "detail": json.loads(last[len("NOT_TESTABLE "):])}
    if r.returncode == ERROR and last.startswith("FIXTURE_ERROR "):
        return {"kind": "error", "detail": json.loads(last[len("FIXTURE_ERROR "):])}
    tail = (r.stderr.strip() or r.stdout.strip())[-600:]
    return {"kind": "error", "detail": f"fixture crashed (exit {r.returncode}): {tail}"}


def main(rule_id: str, statement: str, control, violations: dict) -> None:
    """Entry point of a rule file.

    `control` is a fixture function; `violations` maps a scenario name to one.
    """
    fixtures = {"control": control, **violations}
    if len(sys.argv) == 3 and sys.argv[1] == "--fixture":
        fn = fixtures.get(sys.argv[2])
        if fn is None:
            print("FIXTURE_ERROR " + json.dumps(f"no fixture named {sys.argv[2]!r}"))
            sys.exit(ERROR)
        _child(fn)

    script = os.path.abspath(sys.argv[0])
    result = {"rule": rule_id, "statement": statement, "status": None,
              "control": [], "scenarios": []}

    def finish(status: str, code: int, note: str = "") -> None:
        result["status"] = status
        if note:
            result["note"] = note
        print(f"RULE {rule_id} RESULT " + json.dumps(result, sort_keys=True, default=str))
        sys.exit(code)

    try:
        got = _spawn(script, "control")
        if got["kind"] != "measures":
            print(f"RULE {rule_id} CONTROL ERROR: {got['detail']}")
            finish("error", ERROR, f"control: {got['detail']}")
        result["control"] = got["measures"]
        for m in got["measures"]:
            if not same(m["observed"], m["expected"]):
                print(f"RULE {rule_id} CONTROL FAILED: observed {show(m['observed'])}, "
                      f"expected {show(m['expected'])} — {m['what']}")
                finish("error", ERROR, "the control fixture does not pass, so the check "
                                       "would be red whatever the code does")
            print(f"RULE {rule_id} CONTROL ok: observed {show(m['observed'])}, "
                  f"expected {show(m['expected'])} — {m['what']}")

        for name in violations:
            got = _spawn(script, name)
            if got["kind"] == "error":
                print(f"RULE {rule_id} FIXTURE ERROR [{name}]: {got['detail']}")
                finish("error", ERROR, f"{name}: {got['detail']}")
            if got["kind"] == "not_testable":
                print(f"RULE {rule_id} NOT TESTABLE [{name}]: {got['detail']}")
                result["scenarios"].append({"name": name, "status": "not_testable",
                                            "detail": got["detail"], "measures": []})
                continue
            violated = False
            for m in got["measures"]:
                if same(m["observed"], m["expected"]):
                    print(f"RULE {rule_id} HOLDS: observed {show(m['observed'])}, "
                          f"expected {show(m['expected'])} — [{name}] {m['what']}")
                else:
                    violated = True
                    print(f"RULE {rule_id} VIOLATED: observed {show(m['observed'])}, "
                          f"expected {show(m['expected'])} — [{name}] {m['what']}")
            result["scenarios"].append({"name": name,
                                        "status": "violated" if violated else "holds",
                                        "measures": got["measures"]})
    except SystemExit:
        raise
    except Exception:  # the parent must never turn its own crash into a verdict
        traceback.print_exc()
        sys.exit(ERROR)

    states = [s["status"] for s in result["scenarios"]]
    if "violated" in states:
        finish("reproduced", VIOLATED)
    if "holds" in states:
        finish("not_reproduced", HOLDS)
    finish("not_testable", NOT_TESTABLE)
