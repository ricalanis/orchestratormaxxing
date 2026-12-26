#!/usr/bin/env bash
# Deterministic fixtures only; never calls bin/oll or a live model.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
source "$ROOT/tests/lib/precondition.sh"
harness_need_cmd python3
SCRATCH="$(mktemp -d)"
trap 'rm -rf "$SCRATCH"' EXIT
TOOL="$ROOT/bin/tool-use-eval"

# C1: the selftest must not touch any subprocess or transport.
python3 - "$TOOL" <<'PY'
import runpy
import sys
from unittest.mock import patch
ns = runpy.run_path(sys.argv[1], run_name="contract")
with patch("subprocess.run", side_effect=AssertionError("selftest spawned a process")):
    assert ns["main"](["--selftest"]) == 0
PY
echo "tool-use-eval C1 PASS: offline selftest"

# C2: source provenance, kinds, count and required tool coverage are frozen data.
python3 - "$ROOT" "$TOOL" <<'PY'
import json
import pathlib
import runpy
import sys
root = pathlib.Path(sys.argv[1])
ns = runpy.run_path(sys.argv[2], run_name="contract")
cases = ns["load_cases"]((root / "evals/tool-use/cases.json").read_bytes())
fleet = (root / "install-fleet.sh").is_file()
assert len(cases) == (12 if fleet else 11)
assert sum(case["kind"] == "control" for case in cases) == (4 if fleet else 3)
required = {"harness-verify", "loop-queue", "model-eval", "model-bench", "token-ledger", "mem-audit", "mut", "delegate-ledger", "context-tax", "tool-use-eval"}
if fleet:
    required.add("design-eval")
    reports = {json.loads(line)["id"] for line in (root / "knowledge/loop-queue.jsonl").read_text().splitlines() if line.strip()}
else:
    reports = {"reported"}
assert {c["id"] for c in cases if c["source"] in reports} == {"verify-gate", "queue-held-out-proposal", "mutation-changed-lines"}
inventory = {row["name"] for row in ns["tool_inventory"](root)}
for case in cases:
    source = case["source"]
    assert source and case["kind"] in ("case", "control")
    assert source == "control" or source in reports or (source.startswith("knowledge/") and (root / source).is_file())
    assert case["expect"]["tool"] in inventory
assert required == {c["expect"]["tool"] for c in cases}
print(f"tool-use-eval C2 PASS: {len(cases)} sourced cases, controls and tool coverage")
PY

# C3: inject an unknown tool in a temp cases copy; the real CLI reports FAIL.
# This executable fixture is a transport stub, not a model call.
cat > "$SCRATCH/fixture-oll" <<'PY'
#!/usr/bin/env python3
import hashlib
import json
import os
import pathlib
import sys
assert sys.argv[1:3] == ["--model", "fixture-model"]
out = pathlib.Path(os.environ["FIXTURE_OUT"])
header = json.loads((out / "results.json").read_text())
raw = pathlib.Path(os.environ["FIXTURE_CASES"]).read_bytes()
assert header["hash"] == hashlib.sha256(raw + b"fixture-model" + str(header["n"]).encode()).hexdigest()
assert header["status"] == "preregistered"
case = json.loads(raw)[0]
assert case["prompt"] in sys.argv[3]
assert "LIVE TOOL INVENTORY:" in sys.argv[3]
assert "context-tax - context-tax -" in sys.argv[3]
assert sys.stdin.read() == ""
log = pathlib.Path(os.environ["FIXTURE_LOG"])
calls = log.read_text().count("call\n") if log.exists() else 0
with log.open("a") as handle:
    handle.write("call\n")
if os.environ.get("FIXTURE_FAIL") == "all" or (os.environ.get("FIXTURE_FAIL") == "alternate" and calls % 2):
    print("not parseable")
else:
    args = {name: True for name in case["expect"]["required_args"]}
    print("preface ```json\n" + json.dumps({"tool": case["expect"]["tool"], "args": args}) + "\n```")
print("[fixture-model | in 10 / out 2 tok]", file=sys.stderr)
PY
chmod +x "$SCRATCH/fixture-oll"
python3 - "$ROOT" "$SCRATCH" <<'PY'
import json
import pathlib
import sys
root, scratch = map(pathlib.Path, sys.argv[1:])
case = json.loads((root / "evals/tool-use/cases.json").read_text())[0]
case["expect"]["tool"] = "unknown-contract-tool"
(scratch / "unknown.json").write_text(json.dumps([case]))
case["expect"]["tool"] = "context-tax"
case["expect"]["required_args"] = ["--json"]
(scratch / "known.json").write_text(json.dumps([case]))
PY
rc=0
TOOL_USE_EVAL_OLL="$SCRATCH/fixture-oll" FIXTURE_CASES="$SCRATCH/unknown.json" \
  FIXTURE_OUT="$SCRATCH/unknown" FIXTURE_LOG="$SCRATCH/unknown.calls" \
  "$TOOL" --repo "$ROOT" --cases "$SCRATCH/unknown.json" --out "$SCRATCH/unknown" \
  --model fixture-model --n 1 --json > "$SCRATCH/unknown.stdout" || rc=$?
[[ "$rc" -eq 1 ]]
python3 - "$SCRATCH/unknown/results.json" <<'PY'
import json
import sys
report = json.load(open(sys.argv[1]))
assert report["status"] == "complete" and report["pass"] is False
assert report["cases"][0]["samples"][0]["reason"] == "unknown tool"
PY
echo "tool-use-eval C3 PASS: unknown tool FAIL, no crash"

# C4: exercise actual subprocess transport with a stub, pre-registration,
# ceil(n/2) at even n, tolerant parsing, counters, and same-model regression.
python3 - "$ROOT" "$SCRATCH" "$TOOL" <<'PY'
import json
import os
import pathlib
import subprocess
import sys
root, scratch, tool = map(pathlib.Path, sys.argv[1:])
case_file = scratch / "known.json"
def run(name, baseline=None, fail="alternate"):
    out = scratch / name
    env = dict(os.environ, TOOL_USE_EVAL_OLL=str(scratch / "fixture-oll"),
               FIXTURE_CASES=str(case_file), FIXTURE_OUT=str(out),
               FIXTURE_LOG=str(scratch / (name + ".calls")), FIXTURE_FAIL=fail)
    argv = [str(tool), "--repo", str(root), "--cases", str(case_file), "--out", str(out),
            "--model", "fixture-model", "--n", "2", "--only", "verify-gate", "--json"]
    if baseline:
        argv += ["--baseline", str(scratch / baseline)]
    result = subprocess.run(argv, capture_output=True, text=True, env=env)
    assert not result.stderr, result.stderr
    report = json.loads(result.stdout)
    assert report == json.loads((out / "results.json").read_text())
    assert (out / "summary.md").is_file()
    assert report["cost_proxy"] == {"prompt_tokens": 20, "completion_tokens": 4, "reported_samples": 2}
    return result, report
result, report = run("baseline")
assert result.returncode == 0 and report["cases"][0]["passes"] == 1
result, report = run("same", "baseline")
assert result.returncode == 0 and report["cases"][0]["delta"] == 0
result, report = run("regression", "baseline", "all")
assert result.returncode == 1 and report["regressions"] == ["verify-gate"]
assert report["cases"][0]["delta"] == -1
PY
echo "tool-use-eval C4 PASS: transport fixture, hash, majority, counters, baseline regression"

# C5: a listing inventory through the Claude transport, against a stub `claude`.
# The stub is a real subprocess: it checks the isolation flags, reads the system
# prompt FILE the tool wrote, takes the request on stdin and answers in the CLI's
# JSON result shape. It picks the first listed tool whose description contains the
# word after "about:" in the request, so swapping the listing changes the answer
# the same way a description rewrite would.
cat > "$SCRATCH/fixture-claude" <<'STUB'
#!/usr/bin/env python3
import json
import os
import pathlib
import sys
argv = sys.argv[1:]
assert argv[0] == "-p" and argv[argv.index("--model") + 1] == "fixture-model", argv
for flag in ("--safe-mode", "--no-chrome", "--no-session-persistence"):
    assert flag in argv, f"missing isolation flag {flag}"
assert argv[argv.index("--tools") + 1] == "" and argv[argv.index("--output-format") + 1] == "json"
assert os.environ.get("ORCHESTRATORMAXXING_HARNESS_CHILD") == "1"
system = pathlib.Path(argv[argv.index("--system-prompt-file") + 1]).read_text(encoding="utf-8")
head, _, body = system.partition("LISTING (one JSON object per line):\n")
assert "inputSchema" in head and body, "system prompt does not carry the listing"
rows = [json.loads(line) for line in body.splitlines()]
request = sys.stdin.read()
assert request.startswith("OPERATOR REQUEST:\n")
word = request.split("about:")[1].split()[0]
pick = next((row for row in rows if word in row["description"]), rows[0])
args = {key: ("es" if key == "lang" else True)
        for key in pick.get("inputSchema", {}).get("properties", {})}
print(json.dumps({"result": json.dumps({"tool": pick["name"], "args": args}), "is_error": False,
                  "usage": {"input_tokens": 3, "cache_creation_input_tokens": 0,
                            "cache_read_input_tokens": 97, "output_tokens": 5}}))
STUB
chmod +x "$SCRATCH/fixture-claude"
python3 - "$SCRATCH" "$TOOL" <<'PY'
import json
import os
import pathlib
import subprocess
import sys
scratch, tool = map(pathlib.Path, sys.argv[1:])
schema = {"type": "object", "properties": {"lang": {"type": "string"}}}
old = [{"name": "get_deal", "description": "One deal with its ledger.", "inputSchema": schema},
       {"name": "get_chain", "description": "A deal and its sub-deals: the chain.", "inputSchema": schema},
       {"name": "wrap", "description": "Persist the session log."}]
new = [dict(old[0]), dict(old[1], description="A deal and its sub-deals."), dict(old[2])]
(scratch / "old.json").write_text(json.dumps(old, ensure_ascii=False))
(scratch / "new.json").write_text(json.dumps(new, ensure_ascii=False))
case = lambda cid, word, tool_name, **extra: {
    "id": cid, "source": "control", "kind": "case", "prompt": f"about: {word} please",
    "expect": {"tool": tool_name, "required_args": [], "forbidden_args": [], **extra}}
cases = [case("ledger", "ledger", "get_deal", required_args=["lang"], required_values={"lang": "es"}),
         case("chain", "chain", "get_chain"),
         case("log", "log", "wrap"),
         case("either", "ledger", "get_chain", also_ok=["get_deal"])]
(scratch / "listing-cases.json").write_text(json.dumps(cases))
def run(name, listing, *extra):
    out = scratch / name
    env = dict(os.environ, TOOL_USE_EVAL_CLAUDE=str(scratch / "fixture-claude"))
    env.pop("TOOL_USE_EVAL_OLL", None)
    argv = [str(tool), "--repo", str(scratch), "--cases", str(scratch / "listing-cases.json"),
            "--inventory-json", str(scratch / listing), "--provider", "claude",
            "--model", "fixture-model", "--n", "1", "--jobs", "3", "--out", str(out), "--json", *extra]
    result = subprocess.run(argv, capture_output=True, text=True, env=env)
    assert not result.stderr, result.stderr
    return result, json.loads(result.stdout)
result, report = run("listing-old", "old.json")
assert result.returncode == 0 and report["pass"] is True, report
assert [row["id"] for row in report["cases"]] == ["ledger", "chain", "log", "either"]
assert report["cost_proxy"] == {"prompt_tokens": 400, "completion_tokens": 20, "reported_samples": 4}
assert report["inventory"] == old
# The rewrite dropped the one word "chain" keyed on: same cases, new listing, one regression.
result, report = run("listing-new", "new.json", "--baseline", str(scratch / "listing-old"))
assert result.returncode == 1 and report["regressions"] == ["chain"], report
assert {row["id"]: row["delta"] for row in report["cases"]} == {"ledger": 0, "chain": -1, "log": 0, "either": 0}
assert report["cases"][1]["samples"][0]["reason"] == "wrong tool"
# A wrong VALUE on the golden tool fails even when the key is present.
cases[0]["expect"]["required_values"] = {"lang": "en"}
(scratch / "listing-cases.json").write_text(json.dumps(cases))
result, report = run("listing-value", "old.json")
assert result.returncode == 1 and "wrong_value=['lang']" in report["cases"][0]["samples"][0]["reason"]
# A listing with a duplicate name is refused before any call or output directory.
(scratch / "dupe.json").write_text(json.dumps(old + [old[0]]))
env = dict(os.environ, TOOL_USE_EVAL_CLAUDE="/nonexistent/claude")
result = subprocess.run([str(tool), "--repo", str(scratch), "--cases", str(scratch / "listing-cases.json"),
                         "--inventory-json", str(scratch / "dupe.json"), "--provider", "claude",
                         "--model", "fixture-model", "--out", str(scratch / "dupe")],
                        capture_output=True, text=True, env=env)
assert result.returncode == 2 and "duplicate inventory name" in result.stderr
assert not (scratch / "dupe").exists()
PY
echo "tool-use-eval C5 PASS: listing inventory, Claude transport stub, values, paired regression"
echo "tool-use-eval: C1-C5 PASS (no model calls)"
