#!/usr/bin/env python3
"""selftest.py — the oracle can fail (check U4).

A check that has never failed proves nothing. This builds a throwaway checkout
whose `bin/loop-queue` misbehaves on purpose, one way per case, and runs the
real runner against it: each misbehaviour must be caught by exactly the check
that names it, and a well-behaved run must pass. Everything stays in TMPDIR.

Exit 0 when the oracle discriminates, 1 otherwise.
"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import runner  # noqa: E402

STORE = "knowledge/loop-queue.jsonl"
SEED = '{"id": "lq-1", "flaw": "a"}\n{"id": "lq-2", "flaw": "b"}\n'

# A stand-in tool: its first argument picks how it misbehaves.
FAKE_TOOL = r'''#!/usr/bin/env python3
import os, sys, time
mode = sys.argv[1]
store = os.path.join(os.environ["LOOP_QUEUE_DIR"], "loop-queue.jsonl")
if mode == "good":
    print('{"ok": true}')
elif mode == "raise":
    raise RuntimeError("boom")
elif mode == "exit":
    sys.exit(7)
elif mode == "silent-refusal":
    sys.exit(2)
elif mode == "nan":
    print('{"value": NaN}')
elif mode == "notjson":
    print("ok, done")
elif mode == "drop-all":
    print("[]")
elif mode == "tear":
    with open(store, "a") as fh:
        fh.write('{"id": "lq-3", "fl')
elif mode == "lose":
    with open(store, "w") as fh:
        fh.write('{"id": "lq-2", "flaw": "b"}\n')
elif mode == "escape-on-rewrite":
    with open(store, "w") as fh:
        fh.write('{"id": "lq-1", "flaw": "ni\\u00f1o"}\n{"id": "lq-2", "flaw": "b"}\n')
elif mode == "tempfile":
    open(store + ".tmp", "w").close()
elif mode == "touch-on-read":
    with open(store, "a") as fh:
        fh.write('{"id": "lq-3", "flaw": "c"}\n')
elif mode == "claim-added":
    pass
elif mode == "hang":
    time.sleep(60)
'''


def case(mode, expect_fail, **expect):
    base = {"exit": [0, 1, 2], "no_traceback": True, "stdout_json": False,
            "store_unchanged_or_atomic": True, "store": "atomic", "max_seconds": 5}
    base.update(expect)
    return {"id": f"selftest-{mode}", "surface": "bin/loop-queue", "argv": [mode], "stdin": "",
            "files": {STORE: SEED}, "expect": base, "origin": "synthetic",
            "kinds": [], "_want": expect_fail}


CASES = [
    case("good", None, stdout_json=True),
    case("raise", "traceback"),
    case("exit", "exit"),
    case("silent-refusal", "exit", stderr_has=["cannot read"]),
    case("nan", "json", stdout_json=True),
    case("notjson", "json", stdout_json=True),
    case("drop-all", "json", stdout_json=True, stdout_has=["lq-1", "lq-2"]),
    case("tear", "store"),
    case("lose", "store"),
    case("tempfile", "store"),
    case("escape-on-rewrite", "store", file_has={STORE: ["lq-2", "ni\u00f1o"]}),
    case("touch-on-read", "store", store="unchanged"),
    case("claim-added", "store", adds_records=1),
    case("hang", "time", max_seconds=0.5),
]


def main():
    work = tempfile.mkdtemp(prefix="ugly-selftest-")
    problems = []
    try:
        fake = os.path.join(work, "checkout")
        os.makedirs(os.path.join(fake, "bin"))
        tool = os.path.join(fake, "bin", "loop-queue")
        with open(tool, "w", encoding="utf-8") as fh:
            fh.write(FAKE_TOOL)
        os.chmod(tool, 0o755)
        results = runner.run_all(CASES, fake, jobs=4, workdir=os.path.join(work, "run"))
        for spec, res in zip(CASES, results):
            want, got = spec["_want"], sorted(res["failed"])
            if want is None and got:
                problems.append(f"{spec['id']}: a well-behaved run failed {got}")
            elif want is not None and want not in got:
                problems.append(f"{spec['id']}: the {want} check did not catch it (failed: {got or 'nothing'})")
            elif want is not None and want != "traceback" and "traceback" in got:
                problems.append(f"{spec['id']}: a traceback where none was raised")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    for problem in problems:
        print(f"selftest: {problem}", file=sys.stderr)
    if not problems:
        print(f"selftest: {len(CASES) - 1} misbehaviours caught by the check that names each, 1 clean run passed")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
