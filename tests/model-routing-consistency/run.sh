#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

python3 - "$ROOT" <<'PY'
import pathlib
import re
import runpy
import sys

root = pathlib.Path(sys.argv[1])
read = lambda rel: (root / rel).read_text(encoding="utf-8")

# The two upgrades changed the model suffix. A family-version comparison
# alone misses both. Include instructions, examples and agent sidecars.
skill_roots = ("skills", "orchestrator/skills", "plugins/orchestratormaxxing/skills")
stale = re.compile(r"\b(?:kimi-k3|minimax-m3)(?![\w-]|\.\d)|\bsolplan\b|\$orchestratormaxxing:memory\b")
for folder in skill_roots:
    for skill in (root / folder).glob("*/SKILL.md"):
        for file in skill.parent.rglob("*"):
            if file.suffix not in {".md", ".py", ".sh", ".yaml", ".toml", ".json"}:
                continue
            match = stale.search(file.read_text(encoding="utf-8"))
            assert not match, f"{file.relative_to(root)} still routes to {match.group()}"

# Planning stays in Claude or Codex.
fable = read(".claude/agents/fable-planner.md")
assert not (root / ".codex/agents/sol-planner.toml").exists()
assert "model: fable" in fable
astra = read(".codex/agents/astra-planner.toml")
assert 'model = "gpt-6.3-astra"' in astra and 'sandbox_mode = "read-only"' in astra
for planner in (".claude/commands/fableplan.md", ".claude/agents/fable-planner.md"):
    assert "codex exec -s read-only -m gpt-6.3-astra" in read(planner), planner
    assert "model_reasoning_effort=max" in read(planner), planner
assert 'model_reasoning_effort = "max"' in astra

oll = runpy.run_path(str(root / "bin/oll"))
flash = "deepseek-v4.1-flash:1214"
ember = "opencode-go/muse-ember-1.1"
assert oll["DEFAULT_MODEL"] == ember
assert oll["OLLAMA_DEFAULT_MODEL"] == oll["REASONING_MODEL"] == oll["LONG_HORIZON_MODEL"] == flash
assert oll["NORMAL_WORKER_MODELS"] == (ember, flash)
assert set(oll["LEGACY_MODEL_REPLACEMENTS"].values()) == {flash}
assert set(oll["STATEFUL_ROUTES"]) == {
    "volume", "reasoning", "bounded-code", "long-horizon", "long-context", "general"}
for rel in (".claude/commands", "plugins/orchestratormaxxing/skills", "opencode"):
    for file in (root / rel).rglob("*.md"):
        text = file.read_text()
        for old in ("--profile planning", "kimiplan", "/oplan", "oplanner", "kimi-k2.7-code",
                    "glm-5.4", "minimax-m3.1-flash"):
            assert old not in text, f"{file.relative_to(root)} still selects {old}"
        assert not re.search(r"deepseek-v4\.1-flash(?!:1214\b)", text), file

cheap = read("knowledge/delegation-playbook.md") + read(".claude/commands/cheap-delegate.md") + read("plugins/orchestratormaxxing/skills/cheap-delegate/SKILL.md")
fanout = read(".claude/commands/fanout.md") + read("plugins/orchestratormaxxing/skills/fanout/SKILL.md")
assert cheap.lower().count("one bounded execution task") >= 3
assert cheap.lower().count("http 500") >= 3
assert cheap.lower().count("infra") >= 3
assert fanout.lower().count("at least two") >= 2
assert fanout.lower().count("after planning") >= 2

# Every harness that may ask Ollama to write workspace code must name the
# stateful o boundary; ollama-worker remains response-only by construction.
stateful_surfaces = [
    ".claude/commands/cheap-delegate.md",
    ".claude/commands/fanout.md",
    ".claude/commands/gauntlet.md",
    ".claude/commands/self-improve.md",
    "plugins/orchestratormaxxing/skills/cheap-delegate/SKILL.md",
    "plugins/orchestratormaxxing/skills/fanout/SKILL.md",
    "plugins/orchestratormaxxing/skills/gauntlet/SKILL.md",
    "plugins/orchestratormaxxing/skills/self-improve/SKILL.md",
]
for rel in stateful_surfaces:
    body = read(rel)
    assert "o delegate" in body and "--profile" in body, f"{rel} bypasses stateful routing"
    assert "o close" in body, f"{rel} does not close stateful workers"
for rel in (".claude/agents/ollama-worker.md", ".codex/agents/ollama-worker.toml"):
    body = read(rel).lower()
    assert "response-only" in body, f"{rel} can impersonate a workspace writer"
    assert "never edit" in body or "never write" in body, f"{rel} lacks a write boundary"

active = "\n".join([
    read("README.md"), read("CLAUDE.md"), read("AGENTS.md"),
    read("knowledge/provider-routing.md"), read("knowledge/delegation-playbook.md"),
])
for document in (active, cheap, fanout):
    assert ember in document and flash in document
    assert not re.search(r"(?i)reserve .{0,25}kimi-k3\.1-pro.{0,28}long-horizon", document)
assert "30 days" in read("knowledge/provider-routing.md")
PY

printf 'model-routing-consistency: PASS\n'
