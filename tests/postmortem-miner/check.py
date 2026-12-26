#!/usr/bin/env python3
"""Assertions for the postmortem-mine contract.

Usage:
  check.py <tool> <fixture-dir> <scratch-dir> <real-tool>
  check.py --write-mutant <NAME> <real-tool> <dest>

The thresholds (recall >= 0.90, precision >= 0.90 at --min-count 3) come from
expected.json, which build_fixture.py writes from values fixed in the thread's
plan before the miner existed. Named mutants break the clustering on purpose;
the contract fails unless each of them fails the thresholds.
"""
import ast
import json
import pathlib
import subprocess
import sys

ANCHOR = "return event.signature  # MUTATION-ANCHOR cluster-key"
MUTANTS = {
    # Every event becomes its own cluster: nothing repeats, recall collapses.
    "MUT_UNIQUE_SIGNATURE": 'return event.signature + "#" + event.ref',
    # Every event of one kind is "the same fix": precision collapses.
    "MUT_MERGE_ALL": "return event.kind",
}
FORBIDDEN_IMPORTS = {"socket", "urllib", "http", "ssl", "ftplib", "smtplib",
                     "requests", "asyncio", "xmlrpc", "httpx", "aiohttp"}
FORBIDDEN_STRINGS = ("anthropic", "openai", "ollama", "provider-ask", "claude -p",
                     "codex exec", "curl ", "https://", "http://")


def write_mutant(name: str, real_tool: pathlib.Path, dest: pathlib.Path) -> None:
    source = real_tool.read_text(encoding="utf-8")
    if source.count(ANCHOR) != 1:
        raise SystemExit(f"FAIL: mutation anchor found {source.count(ANCHOR)} times in {real_tool}, want 1")
    dest.write_text(source.replace(ANCHOR, MUTANTS[name]), encoding="utf-8")
    dest.chmod(0o755)


def run(tool, *args, python_flags=()):
    cmd = [sys.executable, *python_flags, str(tool), *args]
    return subprocess.run(cmd, capture_output=True, text=True)


def mine_args(fx: pathlib.Path, *extra):
    return ["mine", "--repo", str(fx / "repo"), "--transcripts", str(fx / "transcripts"),
            "--json", "--refs", "0", *extra]


def score(tool, fx: pathlib.Path, expected: dict):
    """Returns (recall, precision, emitted signatures, parsed report or None)."""
    result = run(tool, *mine_args(fx))
    if result.returncode != 0:
        return 0.0, 0.0, set(), None, result
    report = json.loads(result.stdout)
    emitted = {c["signature"] for c in report["clusters"] if c["count"] >= 3}
    planted = set(expected["planted"])
    recall = len(emitted & planted) / len(planted)
    precision = len(emitted & planted) / len(emitted) if emitted else 0.0
    return recall, precision, emitted, report, result


def main() -> int:
    if sys.argv[1] == "--write-mutant":
        write_mutant(sys.argv[2], pathlib.Path(sys.argv[3]), pathlib.Path(sys.argv[4]))
        return 0

    tool, fx, scratch, real_tool = (pathlib.Path(a) for a in sys.argv[1:5])
    expected = json.loads((fx / "expected.json").read_text(encoding="utf-8"))
    failures = []

    def check(label, ok, detail=""):
        if ok:
            print(f"postmortem-miner {label} PASS")
        else:
            print(f"postmortem-miner {label} FAIL {detail}".rstrip())
            failures.append(label)

    # C1 determinism: same inputs, byte-identical output, JSON and text.
    a = run(tool, *mine_args(fx))
    b = run(tool, *mine_args(fx))
    check("C1 mine exits 0", a.returncode == 0, a.stderr[-400:])
    check("C1 json byte-identical across two runs", a.stdout == b.stdout and a.stdout != "")
    ta = run(tool, "mine", "--repo", str(fx / "repo"), "--transcripts", str(fx / "transcripts"))
    tb = run(tool, "mine", "--repo", str(fx / "repo"), "--transcripts", str(fx / "transcripts"))
    check("C1 text byte-identical across two runs", ta.returncode == 0 and ta.stdout == tb.stdout and ta.stdout != "")

    # C2 the pre-registered thresholds.
    recall, precision, emitted, report, _ = score(tool, fx, expected)
    planted = set(expected["planted"])
    want = expected["thresholds"]
    check(f"C2 recall {recall:.3f} >= {want['recall']}", recall >= want["recall"],
          f"missing: {sorted(planted - emitted)}")
    check(f"C2 precision {precision:.3f} >= {want['precision']}", precision >= want["precision"],
          f"unplanted: {sorted(emitted - planted)}")
    if report is None:
        print("postmortem-miner: no report, stopping")
        return 1

    # C3 each decoy stays out, by name.
    leaked = sorted(set(expected["decoys"]) & emitted)
    check("C3 no decoy is emitted", not leaked, f"decoys emitted: {leaked}")
    by_sig = {c["signature"]: c for c in report["clusters"]}
    shape_ok = all(
        isinstance(c.get("count"), int) and c.get("first_seen") and c.get("last_seen")
        and c.get("refs") and c.get("spread", 0) >= 2 and c["first_seen"] <= c["last_seen"]
        and c.get("refs_total") == c["count"] == len(c["refs"])
        for c in report["clusters"])
    check("C3 every cluster has count, spread >= 2, first and last seen, one ref per event", shape_ok)
    order = [(0 if c["strength"] == "strong" else 1, -c["count"]) for c in report["clusters"]]
    check("C3 strong clusters first, then by count", order == sorted(order))
    weak = {c["signature"] for c in report["clusters"] if c["strength"] == "weak"}
    check("C3 transcript clusters are weak, the rest strong",
          weak == {s for s in emitted if s.startswith("tx:")}, f"weak: {sorted(weak)}")

    # C4 privacy: no message text, no path outside the repository.
    blobs = a.stdout + ta.stdout
    hits = [s for s in expected["sentinels"] if s in blobs]
    check("C4 no sentinel text in any output", not hits, f"leaked: {hits}")
    refs = [r for c in report["clusters"] if c["signature"].startswith("tx:") for r in c["refs"]]
    check("C4 transcript refs are file:line", bool(refs) and all(
        r.rsplit(":", 1)[0].endswith(".jsonl") and r.rsplit(":", 1)[1].isdigit() for r in refs), str(refs[:3]))
    low = run(tool, *mine_args(fx, "--min-count", "1", "--min-spread", "1"))
    low_report = json.loads(low.stdout) if low.returncode == 0 else {"clusters": []}
    outside = [c["signature"] for c in low_report["clusters"] if c["signature"].startswith("tx:reopened:outside:")]
    check("C4 a path outside the repository is hashed, never printed",
          len(outside) == 1 and not any(s in low.stdout for s in expected["sentinels"]), str(outside))

    # C5 annotations on git clusters.
    ann_ok, ann_detail = True, []
    for sig, exp in expected["annotations"].items():
        c = by_sig.get(sig, {})
        for key, value in exp.items():
            if key.endswith("_min"):
                good = c.get(key[:-4], -1) >= value
            else:
                good = c.get(key) == value
            if not good:
                ann_ok = False
                ann_detail.append(f"{sig}.{key}: got {c.get(key[:-4] if key.endswith('_min') else key)}, want {value}")
    check("C5 counts, touches and the 48 h annotation", ann_ok, "; ".join(ann_detail))
    share = run(tool, *mine_args(fx, "--rank", "share"))
    share_sigs = [c["signature"] for c in json.loads(share.stdout)["clusters"]] if share.returncode == 0 else []
    check("C5 --rank share puts 4 fixes in 5 touches above 6 in 17",
          "git:fix:src/alpha.py" in share_sigs and "git:fix:lib/delta.sh" in share_sigs
          and share_sigs.index("git:fix:src/alpha.py") < share_sigs.index("git:fix:lib/delta.sh"))

    # C6 --until mines the state as of a date.
    until = expected["until"]
    cut = run(tool, *mine_args(fx, "--until", until["date"]))
    cut_by = {c["signature"]: c for c in json.loads(cut.stdout)["clusters"]} if cut.returncode == 0 else {}
    check("C6 --until drops later events",
          cut_by.get("git:fix:src/alpha.py", {}).get("count") == until["git:fix:src/alpha.py"]
          and not any(s.startswith("tx:") for s in cut_by)
          and all(c["last_seen"] < until["date"] for c in cut_by.values()))

    # C7 mutable queue fields never change the output (the queue is rewritten in place).
    queue = fx / "repo" / "knowledge" / "loop-queue.jsonl"
    original = queue.read_text(encoding="utf-8")
    rows = [json.loads(line) for line in original.splitlines() if line.strip()]
    for row in rows:
        row["status"] = "resolved"
        row["recurred"] = True
        row["reopen_count"] = 7
        row["note"] = "edited later"
    queue.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    edited = run(tool, *mine_args(fx))
    queue.write_text(original, encoding="utf-8")
    check("C7 status, recurred and reopen_count are not read", edited.stdout == a.stdout)

    # C8 standard library only, no network or model call.
    source = real_tool.read_text(encoding="utf-8")
    imported = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported |= {n.name.split(".")[0] for n in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    foreign = sorted(m for m in imported if m not in sys.stdlib_module_names)
    check("C8 imports are standard library", not foreign, str(foreign))
    check("C8 no network module imported", not (imported & FORBIDDEN_IMPORTS), str(sorted(imported & FORBIDDEN_IMPORTS)))
    found = [s for s in FORBIDDEN_STRINGS if s in source]
    check("C8 no provider, model or URL string in the source", not found, str(found))
    check("C8 one subprocess call site, and it runs git", source.count("subprocess.run(") == 1 and '["git"' in source)
    isolated = run(tool, *mine_args(fx), python_flags=("-I", "-S"))
    check("C8 runs under python -I -S with identical output", isolated.returncode == 0 and isolated.stdout == a.stdout,
          isolated.stderr[-300:])

    # C9 malformed input is counted, not fatal.
    stats = report["stats"]
    check("C9 a torn transcript line and a torn ledger row are counted",
          stats.get("transcript_bad_lines", 0) >= 1 and stats.get("ledger_bad_rows", 0) >= 1, json.dumps(stats))
    check("C9 bookkeeping and sweep commits are counted as excluded",
          stats.get("sweep_commits_excluded", 0) == 3 and stats.get("bookkeeping_touches_excluded", 0) >= 3,
          json.dumps(stats))
    missing = run(tool, "mine", "--repo", str(scratch / "does-not-exist"), "--json")
    check("C9 a missing repository is exit 1 with a message", missing.returncode == 1 and missing.stderr.strip() != "")

    # C10 the holdout on real git, with exact answers.
    hold = expected["holdout"]
    common = ["holdout", "--repo", str(fx / "repo"), "--cutoff", hold["cutoff"], "--json",
              "--null-draws", "200", "--roll-step", "10", "--roll-window", "15", "--roll-start", "20"]
    g1 = run(tool, *common, "--no-queue", "--no-ledger")
    g2 = run(tool, *common, "--no-queue", "--no-ledger")
    check("C10 holdout exits 0 and is byte-identical across two runs",
          g1.returncode == 0 and g1.stdout == g2.stdout and g1.stdout != "", g1.stderr[-400:])
    if g1.returncode == 0:
        h = json.loads(g1.stdout)
        got = (h["primary"]["k"], h["primary"]["recurred"])
        check("C10 git-only holdout: 6 clusters before the cut-off, 4 recurred",
              got == (hold["git_only"]["k"], hold["git_only"]["recurred"]), str(got))
        null = h["git"]["null"]["count_ranking_recurred"]
        check("C10 the random-label null is reported",
              null["observed"] == 4 and 0 <= null["null_mean"] <= 6 and 0 < null["p"] <= 1, json.dumps(null))
        churn = h["git"]["churn_ranking"]
        check("C10 the churn ranking and the base rate are reported",
              churn["k"] >= 1 and "rate" in churn and h["git"]["base_rate"]["paths_with_pre_fix"] >= 6)
        roll = h["git"]["rolling"]
        cr = roll["count_ranking"]
        check("C10 rolling origins give minimum <= median <= maximum",
              roll["origins"] >= 2 and cr["min"] <= cr["median"] <= cr["max"], json.dumps(roll))
        check("C10 a 30-day horizon row is reported", h["horizon_30d"]["recurred"] <= h["primary"]["recurred"])
        check("C10 the holdout output carries no sentinel", not any(s in g1.stdout for s in expected["sentinels"]))
    full = run(tool, *common)
    if full.returncode == 0:
        h = json.loads(full.stdout)
        got = (h["primary"]["k"], h["primary"]["recurred"])
        check("C10 all-source holdout: 8 clusters before the cut-off, 5 recurred",
              got == (hold["all_sources"]["k"], hold["all_sources"]["recurred"]), str(got))
    else:
        check("C10 all-source holdout exits 0", False, full.stderr[-400:])

    # C11 proof of red: each named mutant must fail the thresholds.
    for name in MUTANTS:
        mutant = scratch / f"postmortem-mine.{name}"
        write_mutant(name, real_tool, mutant)
        m_recall, m_precision, _, _, m_result = score(mutant, fx, expected)
        ran = m_result.returncode == 0
        failed = m_recall < want["recall"] or m_precision < want["precision"]
        check(f"C11 {name} runs and fails the thresholds (recall {m_recall:.2f}, precision {m_precision:.2f})",
              ran and failed, m_result.stderr[-300:])

    if failures:
        print(f"postmortem-miner: {len(failures)} check(s) failed")
        return 1
    print("postmortem-miner: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
