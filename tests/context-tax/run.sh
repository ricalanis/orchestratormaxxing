#!/usr/bin/env bash
# Offline context measurement contract. No model/transport calls.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
source "$ROOT/tests/lib/precondition.sh"
harness_need_cmd python3
SCRATCH="$(mktemp -d)"
trap 'rm -rf "$SCRATCH"' EXIT
TOOL="$ROOT/bin/context-tax"

# C1: stdout is byte-identical, independent of time or traversal ordering.
"$TOOL" --repo "$ROOT" > "$SCRATCH/first"
"$TOOL" --repo "$ROOT" > "$SCRATCH/second"
cmp "$SCRATCH/first" "$SCRATCH/second"
echo "context-tax C1 PASS: byte-identical stdout"

# C2: a real CLI check refuses a lowered layer budget in a disposable repo.
python3 - "$ROOT" "$SCRATCH/repo" <<'PY'
import json
import pathlib
import sys
root, dest = map(pathlib.Path, sys.argv[1:])
(dest / "harness").mkdir(parents=True)
(dest / "CLAUDE.md").write_text("Measured doctrine\n", encoding="ascii")
budget = json.loads((root / "harness/context-budget.json").read_text())
budget["layers"]["doctrine"]["est_tokens"] = 0
(dest / "harness/context-budget.json").write_text(json.dumps(budget))
PY
rc=0
"$TOOL" --repo "$SCRATCH/repo" --check > "$SCRATCH/check.out" 2> "$SCRATCH/check.err" || rc=$?
[[ "$rc" -eq 1 ]]
grep -F 'budget exceeded: doctrine:' "$SCRATCH/check.err" > /dev/null
echo "context-tax C2 PASS: lowered budget rejected (exit 1)"

# C3: JSON sums; total budget is independently enforced; snapshots contain no clock.
"$TOOL" --repo "$SCRATCH/repo" --json --write > "$SCRATCH/report.json"
python3 - "$TOOL" "$SCRATCH/repo" "$SCRATCH/report.json" <<'PY'
import json
import pathlib
import subprocess
import sys
tool, repo, report_file = sys.argv[1:]
report = json.loads(pathlib.Path(report_file).read_text())
assert report["estimate"] == "estimate (chars/4)"
assert len(report["layers"]) == 7
for key in ("files", "chars", "est_tokens"):
    assert sum(layer[key] for layer in report["layers"]) == report["total"][key]
for layer in report["layers"]:
    assert layer["est_tokens"] == (layer["chars"] + 3) // 4
snapshots = list((pathlib.Path(repo) / ".results/context-tax").glob("*.json"))
assert len(snapshots) == 1
assert snapshots[0].read_bytes() == pathlib.Path(report_file).read_bytes()
path = pathlib.Path(repo) / "harness/context-budget.json"
budget = json.loads(path.read_text())
budget["layers"]["doctrine"]["est_tokens"] = 1000
budget["total"]["est_tokens"] = 0
path.write_text(json.dumps(budget))
result = subprocess.run([tool, "--repo", repo, "--check"], capture_output=True, text=True)
assert result.returncode == 1 and "budget exceeded: TOTAL:" in result.stderr
PY
echo "context-tax C3 PASS: JSON totals, snapshot and total budget"

# C4: the three prompt surfaces are counted from fixtures with known byte sizes, a cap on any
# of them is enforced with the offender named, and "could not measure" is never zero.
python3 - "$TOOL" "$SCRATCH/surf" <<'PY'
import json
import pathlib
import subprocess
import sys
tool, dest = sys.argv[1], pathlib.Path(sys.argv[2])
for rel, text in {
    "CLAUDE.md": "doctrine\n",
    "orchestrator/mcp_server.py": (
        'SCHEMA = {"type": "object"}\n'
        'TOOLS = [\n'
        '    {"name": "alpha", "description": "abcdefghijk",\n'
        '     "inputSchema": {"type": "object", "properties": {\n'
        '         "x": {"type": "string", "description": "xyz"}}}},\n'
        '    {"name": "beta", "description": "ñandú " "run",\n'
        '     "inputSchema": {"type": "object", "properties": {}}},\n'
        '    {"name": "delta", "description": "dd",\n'
        '     "inputSchema": {**SCHEMA, "properties": {\n'
        '         "y": {"type": "string", "description": "yy"}}}},\n'
        ']\n'
        'TOOLS.extend([{"name": "gamma", "description": "to be replaced", "inputSchema": SCHEMA}])\n'
        'for _tool in TOOLS:\n'
        '    if _tool["name"] == "gamma":\n'
        '        _tool["description"] = "override!"\n'),
    "skills/one/SKILL.md": '---\nname: one\ndescription: "quoted text"\n---\nbody\n',
    ".claude/commands/two.md": "---\ndescription: plain words here\n---\nbody\n",
    ".codex/agents/three.toml": 'name = "three"\ndescription = "toml agent"\n',
    ".claude/commands/nodesc.md": "---\n# a comment may open the block\nargument-hint: x\n---\nbody\n",
    ".claude/agents/empty.md": '---\nname: empty\ndescription: ""\n---\nbody\n',
    "skills/folded/SKILL.md": "---\nname: folded\ndescription: >\n  folded text\n  second line\n---\nbody\n",
}.items():
    path = dest / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def run(*flags):
    return subprocess.run([tool, "--repo", str(dest), *flags], capture_output=True, text=True)


def budget(**surfaces):
    report = json.loads(run("--json").stdout)
    payload = {"unit": report["estimate"],
               "layers": {row["layer"]: {"_why": "fixture", "est_tokens": row["est_tokens"]}
                          for row in report["layers"]},
               "total": {"_why": "fixture", "est_tokens": report["total"]["est_tokens"]},
               "surfaces": surfaces}
    (dest / "harness").mkdir(exist_ok=True)
    (dest / "harness/context-budget.json").write_text(json.dumps(payload))
    return run("--check")


surfaces = json.loads(run("--json").stdout)["surfaces"]
mcp = surfaces["mcp_orchestrator"]
# alpha 11 + beta 11 (two 2-byte letters, pieces joined) + gamma's override 9 + delta 2;
# parameters 3 + 2. gamma's schema is a name and delta's has a `**spread`: two dynamic schemas.
# alpha and beta tie on size; the name breaks the tie, so the reported offender is stable.
assert (mcp["state"], mcp["tools"], mcp["tool_description_bytes"], mcp["param_description_bytes"],
        mcp["description_bytes"]) == ("ok", 4, 33, 5, 38), mcp
assert (mcp["max_tool"], mcp["max_tool_description_bytes"], mcp["dynamic_schemas"]) == (
    "beta", 11, 2), mcp
text = surfaces["descriptions"]
# A file with no description, or an empty quoted one, is a file that carries zero bytes.
# A folded description counts every line of its text and not the `>` marker.
assert (text["state"], text["files"], text["bytes"], text["max_bytes"], text["max_path"]) == (
    "ok", 6, 11 + 16 + 10 + 23, 23, "skills/folded/SKILL.md"), text
assert surfaces["session_start"] == {"state": "absent", "listing_bytes": 0, "bounded": False,
                                     "command": ""}, surfaces["session_start"]

exact = {"mcp_orchestrator": {"_why": "f", "description_bytes": 38, "max_tool_description_bytes": 11},
         "descriptions": {"_why": "f", "bytes": 60, "max_bytes": 23},
         "session_start": {"_why": "f", "listing_bytes": 0}}
ok = budget(**exact)
assert ok.returncode == 0, ok.stderr
for surface, key, limit, expect in (
        ("mcp_orchestrator", "description_bytes", 37,
         "mcp_orchestrator.description_bytes: 38 > 37 (bytes)"),
        ("mcp_orchestrator", "max_tool_description_bytes", 10,
         "mcp_orchestrator.max_tool_description_bytes: 11 > 10 (bytes) at beta"),
        ("descriptions", "bytes", 59, "descriptions.bytes: 60 > 59 (bytes)"),
        ("descriptions", "max_bytes", 22,
         "descriptions.max_bytes: 23 > 22 (bytes) at skills/folded/SKILL.md")):
    lowered = json.loads(json.dumps(exact))
    lowered[surface][key] = limit
    result = budget(**lowered)
    assert result.returncode == 1 and expect in result.stderr, (surface, key, result.stderr)

unexplained = budget(descriptions={"bytes": 99999})
assert unexplained.returncode == 1 \
    and "invalid surface budget entry: descriptions" in unexplained.stderr, unexplained.stderr
# A cap on a field the surface does not report (a typo), a string or a negative number is an
# error. Skipping it would leave a cap that is never enforced.
for key, limit in (("byts", 10), ("bytes", "60"), ("bytes", -1)):
    typo = budget(descriptions={"_why": "f", key: limit})
    assert typo.returncode == 1 \
        and f"invalid surface budget entry: descriptions.{key}" in typo.stderr, (key, typo.stderr)

# A server that does not parse, or parses and holds no tool, is unmeasured: never zero.
for source in ("TOOLS = [\n", "TOOLS = []\n"):
    (dest / "orchestrator/mcp_server.py").write_text(source, encoding="utf-8")
    state = json.loads(run("--json").stdout)["surfaces"]["mcp_orchestrator"]["state"]
    broken = budget(**exact)
    assert state == "unknown" and broken.returncode == 1 \
        and "mcp_orchestrator: unmeasured" in broken.stderr, (source, state, broken.stderr)

# A repo that ships none of it reports every surface absent, with zeros.
bare = dest.parent / "bare"
bare.mkdir()
(bare / "CLAUDE.md").write_text("doctrine\n", encoding="utf-8")
absent = json.loads(subprocess.run([tool, "--repo", str(bare), "--json"], capture_output=True,
                                   text=True, check=True).stdout)["surfaces"]
assert absent == {
    "mcp_orchestrator": {"state": "absent", "tools": 0, "description_bytes": 0,
                         "tool_description_bytes": 0, "param_description_bytes": 0,
                         "max_tool_description_bytes": 0, "max_tool": "", "dynamic_schemas": 0,
                         "names_sha256": ""},
    "descriptions": {"state": "absent", "files": 0, "bytes": 0, "max_bytes": 0, "max_path": ""},
    "session_start": {"state": "absent", "listing_bytes": 0, "bounded": False, "command": ""},
}, absent
PY
echo "context-tax C4 PASS: surfaces counted, caps enforced by name, unmeasured is not zero"

# C5: this repository meets its three surface caps. Every cap that is exceeded is printed, so
# one run shows all of them. The caps must exist: deleting one is a failure, not a pass.
python3 - "$TOOL" "$ROOT" <<'PY'
import json
import pathlib
import subprocess
import sys
tool, root = sys.argv[1], pathlib.Path(sys.argv[2])
required = {"mcp_orchestrator": ("description_bytes", "max_tool_description_bytes"),
            "descriptions": ("bytes", "max_bytes"),
            "session_start": ("listing_bytes",)}
caps = json.loads((root / "harness/context-budget.json").read_text()).get("surfaces", {})
failures = [f"cap missing from harness/context-budget.json: {name}.{key}"
            for name, keys in required.items() for key in keys
            if type(caps.get(name, {}).get(key)) is not int]
report = json.loads(subprocess.run([tool, "--repo", str(root), "--json"], capture_output=True,
                                   text=True, check=True).stdout)["surfaces"]
for name in required:
    if report[name]["state"] != "ok":
        failures.append(f"{name}: state {report[name]['state']}")
if not report["session_start"].get("bounded"):
    failures.append("session_start: loop-queue has no bounded listing "
                    f"({report['session_start'].get('command')!r} prints "
                    f"{report['session_start'].get('listing_bytes')} bytes)")
check = subprocess.run([tool, "--repo", str(root), "--check"], capture_output=True, text=True)
for line in check.stderr.splitlines():
    if "budget exceeded: " not in line:
        if "invalid surface budget entry" in line:
            failures.append(line)
        continue
    detail = line.split("budget exceeded: ", 1)[1]
    if detail.split(":")[0].split(".")[0] in required:      # layer overruns are not C5's subject
        failures.append(detail)
for failure in failures:
    print(f"context-tax C5 FAIL: {failure}", file=sys.stderr)
sys.exit(1 if failures else 0)
PY
echo "context-tax C5 PASS: MCP, description and session-start surfaces are inside their caps"

# C6: the session-start cap holds for a worst-case queue through the real loop-queue, and a
# tree whose loop-queue has no bounded view fails it.
mkdir -p "$SCRATCH/queue/bin" "$SCRATCH/queue/knowledge" "$SCRATCH/queue/harness"
cp "$ROOT/bin/loop-queue" "$SCRATCH/queue/bin/loop-queue"
printf 'doctrine\n' > "$SCRATCH/queue/CLAUDE.md"
LONG="$(printf 'long diagnosis text %.0s' $(seq 1 150))"
for i in $(seq 1 14); do
  LOOP_QUEUE_DIR="$SCRATCH/queue/knowledge" ORCHESTRATORMAXXING_HARNESS_CHILD=1 \
    python3 "$SCRATCH/queue/bin/loop-queue" add "flaw $i $LONG" --layer V --source manual > /dev/null
done
python3 - "$TOOL" "$ROOT" "$SCRATCH/queue" <<'PY'
import json
import os
import pathlib
import subprocess
import sys
tool, root, dest = sys.argv[1], pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3])
cap = json.loads((root / "harness/context-budget.json").read_text())["surfaces"]["session_start"]


def measure():
    report = json.loads(subprocess.run([tool, "--repo", str(dest), "--json"], capture_output=True,
                                       text=True, check=True).stdout)
    payload = {"unit": report["estimate"],
               "layers": {row["layer"]: {"_why": "f", "est_tokens": row["est_tokens"]}
                          for row in report["layers"]},
               "total": {"_why": "f", "est_tokens": report["total"]["est_tokens"]},
               "surfaces": {"session_start": cap}}
    (dest / "harness/context-budget.json").write_text(json.dumps(payload))
    check = subprocess.run([tool, "--repo", str(dest), "--check"], capture_output=True, text=True)
    return report["surfaces"]["session_start"], check


env = dict(os.environ, LOOP_QUEUE_DIR=str(dest / "knowledge"), ORCHESTRATORMAXXING_HARNESS_CHILD="1")
full = subprocess.run([sys.executable, str(dest / "bin/loop-queue"), "list"], env=env,
                      capture_output=True, check=True).stdout
assert len(full) > 10 * cap["listing_bytes"], f"fixture is not a worst case: {len(full)} bytes"
surface, check = measure()
assert surface["state"] == "ok" and surface["bounded"] is True, surface
assert 0 < surface["listing_bytes"] <= cap["listing_bytes"], surface
assert check.returncode == 0, check.stderr

# The pre-change tool: `list --brief` is an unknown flag (argparse exit 2), `list` prints it all.
real = dest / "bin/loop-queue.real"
(dest / "bin/loop-queue").rename(real)
(dest / "bin/loop-queue").write_text(
    "import os, sys\n"
    "if '--brief' in sys.argv:\n"
    "    sys.exit(2)\n"
    f"os.execv(sys.executable, [sys.executable, {str(real)!r}, *sys.argv[1:]])\n")
surface, check = measure()
assert surface["bounded"] is False and surface["listing_bytes"] > 10 * cap["listing_bytes"], surface
assert check.returncode == 1 and (f"session_start.listing_bytes: {surface['listing_bytes']} > "
                                  f"{cap['listing_bytes']} (bytes)") in check.stderr, check.stderr

# A loop-queue whose bounded view fails for another reason is unmeasured. Falling back to the
# plain listing there would turn "it failed" into a plausible number.
for failing in ("if '--brief' in sys.argv:\n    sys.exit(3)\n", "sys.exit(3)\n"):
    (dest / "bin/loop-queue").write_text(
        "import os, sys\n" + failing
        + f"os.execv(sys.executable, [sys.executable, {str(real)!r}, *sys.argv[1:]])\n")
    surface, check = measure()
    assert surface["state"] == "unknown" and "listing_bytes" not in surface, surface
    assert check.returncode == 1 and "session_start: unmeasured" in check.stderr, check.stderr
PY
echo "context-tax C6 PASS: session-start listing bounded on a worst-case queue; unbounded or failing tool fails"
echo "context-tax: C1-C6 PASS"
