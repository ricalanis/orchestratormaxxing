#!/usr/bin/env python3
"""round-usage-ledger — contract for harness-agent-run's measured cost ledger.

Hermetic: CLAUDE_BIN points at stubs, HARNESS_RESULTS_DIR at a temp dir. The
ledger is ADVISORY by contract — the load-bearing assertions are that the
wrapper's exit code is ALWAYS the round's exit code (never the parser's), the
narrative always reaches stdout, and a row is written only when the payload
parses with all four token fields as integers.

  L1  well-formed payload → exactly one JSONL row, four int token fields,
      cost + turns recorded, narrative on stdout
  L2  garbage (non-JSON) output → NO row, raw output surfaced, exit unchanged
  L3  exit-code preservation: a failing round (rc=3) keeps rc=3 AND still
      records its usage row (a failed round's spend is still spend)
  L4–L6 headless lifecycle note + [round-lifecycle] detector + claim stamps (claude arm)
  L7  the codex arm gets a codex-worded note and the same detector, rc preserved

Red-first is structural: pre-change, harness-agent-run exec'd the host with no
--output-format json, so L1's row assertion fails against `git show HEAD:`.
"""
import json
import os
import stat
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOL = os.path.join(ROOT, "bin", "harness-agent-run")
FAILS = []

PAYLOAD = json.dumps({
    "type": "result", "subtype": "success", "result": "round narrative here",
    "total_cost_usd": 1.23, "num_turns": 7,
    "usage": {"input_tokens": 100, "output_tokens": 200,
              "cache_read_input_tokens": 3000, "cache_creation_input_tokens": 40},
})


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{(' — ' + detail) if detail and not ok else ''}")
    if not ok:
        FAILS.append(f"{name}: {detail}")


def make_stub(tmp, body):
    path = os.path.join(tmp, "claude-stub")
    with open(path, "w") as fh:
        fh.write("#!/usr/bin/env bash\n" + body + "\n")
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path


def run_tool(tmp, stub):
    env = dict(os.environ, HARNESS_HOST="claude", CLAUDE_BIN=stub, HARNESS_RESULTS_DIR=tmp,
               HARNESS_TIMEOUT_SECONDS="30")
    return subprocess.run(["bash", TOOL, "self-improve"], capture_output=True,
                          text=True, env=env, timeout=60)


def rows(tmp):
    p = os.path.join(tmp, "round-usage.jsonl")
    if not os.path.isfile(p):
        return []
    return [json.loads(l) for l in open(p) if l.strip()]


def l1_well_formed():
    tmp = tempfile.mkdtemp(prefix="rul-l1-")
    stub = make_stub(tmp, f"printf '%s' '{PAYLOAD}'")
    r = run_tool(tmp, stub)
    rws = rows(tmp)
    ok_row = (len(rws) == 1
              and all(isinstance(rws[0].get(k), int)
                      for k in ("input", "output", "cache_read", "cache_creation"))
              and rws[0]["cache_read"] == 3000 and rws[0]["cost_usd"] == 1.23
              and rws[0]["num_turns"] == 7 and rws[0]["rc"] == 0)
    check("L1 one well-formed row with four int token fields",
          r.returncode == 0 and ok_row, f"rc={r.returncode} rows={rws}")
    check("L1 narrative reaches stdout",
          "round narrative here" in r.stdout and "[round-usage]" in r.stdout,
          f"stdout={r.stdout[:120]}")


def l2_garbage():
    tmp = tempfile.mkdtemp(prefix="rul-l2-")
    stub = make_stub(tmp, "echo 'this is not json at all'")
    r = run_tool(tmp, stub)
    check("L2 garbage output → no row, raw surfaced, exit unchanged",
          r.returncode == 0 and rows(tmp) == [] and "not json at all" in r.stdout,
          f"rc={r.returncode} rows={rows(tmp)} stdout={r.stdout[:100]}")


def l3_exit_preserved():
    tmp = tempfile.mkdtemp(prefix="rul-l3-")
    stub = make_stub(tmp, f"printf '%s' '{PAYLOAD}'; exit 3")
    r = run_tool(tmp, stub)
    rws = rows(tmp)
    check("L3 failing round keeps rc=3 AND records its spend",
          r.returncode == 3 and len(rws) == 1 and rws[0]["rc"] == 3,
          f"rc={r.returncode} rows={rws}")


def l4_headless_note():
    # lq-a730dd2e: a headless `claude -p` round exits the moment its turn ends, so a
    # verifier it backgrounded never reports back and the claimed fix is left
    # uncommitted (round 5, 2026-09-10). The launcher is the one place that KNOWS the
    # round is headless, so the warning rides the invocation, not doctrine prose.
    tmp = tempfile.mkdtemp(prefix="rul-l4-")
    argv_file = os.path.join(tmp, "argv")
    stub = make_stub(tmp, f"printf '%s\\0' \"$@\" > '{argv_file}'; printf '%s' '{PAYLOAD}'")
    r = run_tool(tmp, stub)
    argv = open(argv_file).read().split("\0") if os.path.isfile(argv_file) else []
    note = ""
    if "--append-system-prompt" in argv:
        i = argv.index("--append-system-prompt")
        note = argv[i + 1] if i + 1 < len(argv) else ""
    low = note.lower()
    check("L4 headless round is told its process exits when the turn ends",
          r.returncode == 0 and "headless" in low and "exits" in low
          and "run_in_background" in note and "foreground" in low
          and "before ending your turn" in low,
          f"rc={r.returncode} note={note[:160]!r}")
    check("L4b the note tells a round resuming a claimed item to re-stamp it (lq-fd687a41)",
          "claim <id> --resume" in note, f"note={note[-200:]!r}")


def fixture_repo(prefix, claimed=False, claimed_at=None):
    tmp = tempfile.mkdtemp(prefix=prefix)
    os.makedirs(os.path.join(tmp, "knowledge"))
    os.makedirs(os.path.join(tmp, "bin"))
    subprocess.run(["cp", os.path.join(ROOT, "bin", "loop-queue"), os.path.join(tmp, "bin")], check=True)
    rows_ = [{"id": "lq-f1x70001", "ts": "2026-09-14T00:00:00Z", "layer": "L", "source": "manual",
              "flaw": "fixture flaw one", "status": "open", "round": None},
             {"id": "lq-f1x70002", "ts": "2026-09-14T00:00:00Z", "layer": "L", "source": "manual",
              "flaw": "fixture flaw two", "status": "claimed" if claimed else "open", "round": None,
              **({"claimed_at": claimed_at} if claimed_at else {})}]
    with open(os.path.join(tmp, "knowledge", "loop-queue.jsonl"), "w") as fh:
        fh.writelines(json.dumps(r) + "\n" for r in rows_)
    with open(os.path.join(tmp, "knowledge", "self-improve-log.md"), "w") as fh:
        fh.write("2026-09-13 | layer:L | earlier round\n")
    subprocess.run(["git", "init", "-q", tmp], check=True)
    return tmp


def run_in(repo, stub):
    env = dict(os.environ, HARNESS_HOST="claude", CLAUDE_BIN=stub, HARNESS_RESULTS_DIR=repo,
               HARNESS_TIMEOUT_SECONDS="30")
    return subprocess.run(["bash", TOOL, "self-improve"], capture_output=True,
                          text=True, env=env, timeout=60, cwd=repo)


def l5_lifecycle():
    # The note is prevention; this is the deterministic observation. A round that
    # CLAIMED an item and left no archive line ended mid-flight — both a completed
    # round (resolve) and a PROPOSED/rejected round (archive line) are distinguishable
    # from it. The report is advisory: rc stays the round's rc (loop-cron HALTs on rc).
    claim = f"./bin/loop-queue claim lq-f1x70001 >/dev/null; printf '%s' '{PAYLOAD}'"
    repo = fixture_repo("rul-l5a-")
    r = run_in(repo, make_stub(repo, claim))
    check("L5a claimed + no archive line → INCOMPLETE naming the item, rc unchanged",
          r.returncode == 0 and "[round-lifecycle] INCOMPLETE" in r.stdout
          and "lq-f1x70001" in r.stdout, f"rc={r.returncode} stdout={r.stdout[-300:]}")

    repo = fixture_repo("rul-l5b-")
    stub = make_stub(repo, claim.replace(
        "; printf", "; echo '2026-09-14 | PROPOSED | fixture' >> knowledge/self-improve-log.md; printf"))
    r = run_in(repo, stub)
    check("L5b claimed + archive line (PROPOSED) → ok, not INCOMPLETE",
          "[round-lifecycle] ok" in r.stdout and "INCOMPLETE" not in r.stdout,
          f"stdout={r.stdout[-300:]}")

    repo = fixture_repo("rul-l5e-")
    stub = make_stub(repo, claim.replace(
        "; printf", "; printf '%s' 'no trailing newline' >> knowledge/self-improve-log.md; printf", 1))
    r = run_in(repo, stub)
    check("L5e an archive append without a trailing newline still counts",
          "[round-lifecycle] ok" in r.stdout and "INCOMPLETE" not in r.stdout,
          f"stdout={r.stdout[-300:]}")

    repo = fixture_repo("rul-l5c-", claimed=True)
    r = run_in(repo, make_stub(repo, f"printf '%s' '{PAYLOAD}'"))
    check("L5c an item claimed BEFORE the round is not blamed on it",
          "[round-lifecycle] ok" in r.stdout and "INCOMPLETE" not in r.stdout,
          f"stdout={r.stdout[-300:]}")

    # lq-fd687a41: re-work on an item claimed BEFORE the round must be attributable. The
    # claim set does not change (claim is compare-and-swap), so the round re-stamps the
    # claim with `claim <id> --resume` and the detector compares id@claimed_at tokens.
    resume = f"./bin/loop-queue claim lq-f1x70002 --resume >/dev/null; printf '%s' '{PAYLOAD}'"
    repo = fixture_repo("rul-l5f-", claimed=True, claimed_at="2026-09-10T00:00:00Z")
    r = run_in(repo, make_stub(repo, resume))
    check("L5f resumed pre-claimed item + no archive line → INCOMPLETE naming it, rc unchanged",
          r.returncode == 0 and "[round-lifecycle] INCOMPLETE" in r.stdout
          and "lq-f1x70002" in r.stdout, f"rc={r.returncode} stdout={r.stdout[-300:]}")

    # the claims that motivated this (stale since July) predate the stamp: resuming one must
    # still be attributable, not only resuming a row claimed after the change.
    repo = fixture_repo("rul-l5i-", claimed=True)
    r = run_in(repo, make_stub(repo, resume))
    check("L5i resumed LEGACY (unstamped) claimed item + no archive line → INCOMPLETE naming it",
          "[round-lifecycle] INCOMPLETE" in r.stdout and "lq-f1x70002" in r.stdout,
          f"stdout={r.stdout[-300:]}")

    repo = fixture_repo("rul-l5g-", claimed=True, claimed_at="2026-09-10T00:00:00Z")
    stub = make_stub(repo, resume.replace(
        "; printf", "; echo '2026-09-14 | resumed | fixture' >> knowledge/self-improve-log.md; printf", 1))
    r = run_in(repo, stub)
    check("L5g resumed pre-claimed item + archive line → ok",
          "[round-lifecycle] ok" in r.stdout and "INCOMPLETE" not in r.stdout,
          f"stdout={r.stdout[-300:]}")

    repo = fixture_repo("rul-l5h-", claimed=True, claimed_at="2026-09-10T00:00:00Z")
    r = run_in(repo, make_stub(repo, f"printf '%s' '{PAYLOAD}'"))
    check("L5h a STAMPED pre-claimed item the round never touches is not blamed on it",
          "[round-lifecycle] ok" in r.stdout and "INCOMPLETE" not in r.stdout,
          f"stdout={r.stdout[-300:]}")

    repo = fixture_repo("rul-l5d-")
    stub = make_stub(repo, claim.replace("; printf", "; rm knowledge/self-improve-log.md; printf"))
    r = run_in(repo, stub)
    check("L5d unreadable archive → unknown, never ok (silence is not blindness)",
          r.returncode == 0 and "[round-lifecycle] unknown" in r.stdout
          and "[round-lifecycle] ok" not in r.stdout, f"rc={r.returncode} stdout={r.stdout[-300:]}")


def run_codex_in(repo, stub, wall="30"):
    env = dict(os.environ, HARNESS_HOST="codex", CODEX_BIN=stub, HARNESS_RESULTS_DIR=repo,
               HARNESS_TIMEOUT_SECONDS=wall)
    return subprocess.run(["bash", TOOL, "self-improve"], capture_output=True,
                          text=True, env=env, timeout=60, cwd=repo)


def l7_codex_arm():
    # lq-4952016f: `codex exec` abandons background work at turn end too (measured
    # 2026-09-14 on codex-cli 0.154.0: a job backgrounded with & never wrote its file after
    # exec returned). The Codex arm used to `exec` the host, so nothing could run after it:
    # no note, no observation. It now gets a codex-worded note and the SAME snapshot pair.
    claim = "./bin/loop-queue claim lq-f1x70001 >/dev/null"
    repo = fixture_repo("rul-l7a-")
    argv_file = os.path.join(repo, "argv")
    r = run_codex_in(repo, make_stub(repo, f"printf '%s\\0' \"$@\" > '{argv_file}'"))
    argv = open(argv_file).read().split("\0")[:-1] if os.path.isfile(argv_file) else []
    prompt = argv[-1] if argv else ""
    low = prompt.lower()
    check("L7a codex arm keeps its invocation and skill instruction",
          r.returncode == 0 and argv[:1] == ["exec"]
          and "--dangerously-bypass-approvals-and-sandbox" in argv
          and "--dangerously-bypass-hook-trust" in argv
          and "$orchestratormaxxing:self-improve" in prompt and "PROPOSED gate" in prompt,
          f"rc={r.returncode} argv={argv[:4]} prompt={prompt[:120]!r}")
    check("L7b codex round is told codex exec exits (killing running work) when the turn ends",
          "headless" in low and "codex exec" in low and "exits" in low and "foreground" in low
          and "before ending your turn" in low and "not measured" in low
          and "claim <id> --resume" in prompt and "run_in_background" not in prompt,
          f"prompt={prompt[-300:]!r}")

    repo = fixture_repo("rul-l7c-")
    r = run_codex_in(repo, make_stub(repo, claim + "; echo 'codex round narrative'"))
    check("L7c codex: claimed + no archive line → INCOMPLETE naming the item, rc unchanged",
          r.returncode == 0 and "[round-lifecycle] INCOMPLETE" in r.stdout
          and "lq-f1x70001" in r.stdout, f"rc={r.returncode} stdout={r.stdout[-300:]}")
    check("L7c2 codex: the round's own output still reaches stdout (not exec'd ≠ swallowed)",
          "codex round narrative" in r.stdout, f"stdout={r.stdout[-300:]}")

    repo = fixture_repo("rul-l7d-")
    r = run_codex_in(repo, make_stub(
        repo, claim + "; echo '2026-09-14 | PROPOSED | fixture' >> knowledge/self-improve-log.md"))
    check("L7d codex: claimed + archive line → ok",
          "[round-lifecycle] ok" in r.stdout and "INCOMPLETE" not in r.stdout,
          f"stdout={r.stdout[-300:]}")

    repo = fixture_repo("rul-l7e-", claimed=True, claimed_at="2026-09-10T00:00:00Z")
    r = run_codex_in(repo, make_stub(repo, "./bin/loop-queue claim lq-f1x70002 --resume >/dev/null; exit 3"))
    check("L7e codex: failing round keeps rc=3 AND is still observed (resumed item, INCOMPLETE)",
          r.returncode == 3 and "[round-lifecycle] INCOMPLETE" in r.stdout
          and "lq-f1x70002" in r.stdout, f"rc={r.returncode} stdout={r.stdout[-300:]}")

    repo = fixture_repo("rul-l7f-")
    r = run_codex_in(repo, make_stub(repo, claim + "; rm knowledge/self-improve-log.md"))
    check("L7f codex: unreadable archive → unknown, never ok",
          r.returncode == 0 and "[round-lifecycle] unknown" in r.stdout
          and "[round-lifecycle] ok" not in r.stdout, f"rc={r.returncode} stdout={r.stdout[-300:]}")

    # the wall-clock kill is the case the old `exec timeout …` handled by construction:
    # timeout's 124 must still be the launcher's rc, and the killed round is still observed.
    repo = fixture_repo("rul-l7g-")
    r = run_codex_in(repo, make_stub(repo, claim + "; sleep 20"), wall="1")
    check("L7g codex: wall-clock kill keeps timeout's rc=124 AND reports INCOMPLETE",
          r.returncode == 124 and "[round-lifecycle] INCOMPLETE" in r.stdout
          and "lq-f1x70001" in r.stdout, f"rc={r.returncode} stdout={r.stdout[-300:]}")


def lq(repo, *argv, ts=None):
    env = dict(os.environ)
    env.pop("LOOP_QUEUE_TS", None)
    if ts:
        env["LOOP_QUEUE_TS"] = ts
    return subprocess.run([sys.executable, os.path.join(repo, "bin", "loop-queue"), *argv],
                          capture_output=True, text=True, env=env, cwd=repo, timeout=30)


def row(repo, iid):
    r = lq(repo, "list", "--status", "all", "--json")
    return next((x for x in json.loads(r.stdout) if x["id"] == iid), None)


def l6_claim_stamp():
    # The stamp that makes L5f possible lives in loop-queue. Compare-and-swap must survive it:
    # --resume only takes an already-claimed item, a plain claim still only takes an open one.
    repo = fixture_repo("rul-l6a-", claimed=True, claimed_at="2026-09-10T00:00:00Z")
    r1 = lq(repo, "claim", "lq-f1x70001", "--resume", ts="2026-09-14T01:00:00Z")
    r2 = lq(repo, "claim", "lq-f1x70002", ts="2026-09-14T01:00:00Z")
    one, two = row(repo, "lq-f1x70001"), row(repo, "lq-f1x70002")
    check("L6a CAS kept: --resume refuses an open item, plain claim refuses a claimed one",
          r1.returncode == 1 and r2.returncode == 1 and one["status"] == "open"
          and "claimed_at" not in one and two["claimed_at"] == "2026-09-10T00:00:00Z"
          and all("not claimable" in r.stderr and "Traceback" not in r.stderr for r in (r1, r2)),
          f"rc={r1.returncode},{r2.returncode} one={one} two={two} err={r1.stderr[-120:]!r}")

    r1 = lq(repo, "claim", "lq-f1x70001", ts="2026-09-14T02:00:00Z")
    r2 = lq(repo, "claim", "lq-f1x70002", "--resume", ts="2026-09-14T03:00:00Z")
    one, two = row(repo, "lq-f1x70001"), row(repo, "lq-f1x70002")
    check("L6b claim stamps claimed_at, --resume re-stamps a claimed item",
          r1.returncode == 0 and r2.returncode == 0
          and "claimed" in r1.stdout and "resumed" in r2.stdout
          and one["status"] == "claimed" and one.get("claimed_at") == "2026-09-14T02:00:00Z"
          and two["status"] == "claimed" and two.get("claimed_at") == "2026-09-14T03:00:00Z",
          f"rc={r1.returncode},{r2.returncode} one={one} two={two}")

    # claimed_at is rewritten in place, so it must NOT participate in row identity: a git
    # line-merge keeping both the pre-claim and the claimed copy must still collapse to one row.
    repo = fixture_repo("rul-l6c-")
    p = os.path.join(repo, "knowledge", "loop-queue.jsonl")
    lines = open(p).read().splitlines()
    twin = json.loads(lines[1])
    twin.update(status="claimed", claimed_at="2026-09-14T04:00:00Z")
    with open(p, "a") as fh:
        fh.write(json.dumps(twin) + "\n")
    r = lq(repo, "list", "--status", "all", "--json")
    same = [x for x in json.loads(r.stdout or "[]") if x["id"] == "lq-f1x70002"]
    check("L6c a merge twin differing only in status+claimed_at collapses to one claimed row",
          len(same) == 1 and same[0]["status"] == "claimed", f"rows={same}")

    # Two machines each resumed the same item: both twins are claimed, only the stamp differs.
    # The OLDER one is first in file order, so a stable tie would keep a stamp no live round wrote.
    repo = fixture_repo("rul-l6d-", claimed=True, claimed_at="2026-09-10T00:00:00Z")
    p = os.path.join(repo, "knowledge", "loop-queue.jsonl")
    twin = json.loads(open(p).read().splitlines()[1])
    twin["claimed_at"] = "2026-09-14T05:00:00Z"
    with open(p, "a") as fh:
        fh.write(json.dumps(twin) + "\n")
    r = lq(repo, "list", "--status", "all", "--json")
    same = [x for x in json.loads(r.stdout or "[]") if x["id"] == "lq-f1x70002"]
    check("L6d claimed twins differing only in claimed_at collapse to the NEWER stamp",
          len(same) == 1 and same[0].get("claimed_at") == "2026-09-14T05:00:00Z", f"rows={same}")


if __name__ == "__main__":
    print("round-usage ledger:")
    l1_well_formed()
    l2_garbage()
    l3_exit_preserved()
    l4_headless_note()
    l5_lifecycle()
    l6_claim_stamp()
    l7_codex_arm()
    if FAILS:
        print(f"\n{len(FAILS)} FAILURE(S)")
        sys.exit(1)
    print("\nall round-usage-ledger contracts PASS")
