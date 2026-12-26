#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
PASS=0

ok() {
  PASS=$((PASS + 1))
  printf 'ok %d - %s\n' "$PASS" "$1"
}

fail() {
  printf 'not ok %d - %s\n' "$((PASS + 1))" "$1" >&2
  exit 1
}

# C1: the production manifest is the exact standardized stack, every external
# source is immutable, and the corrected JCarterJohnson URL is canonical.
python3 - "$ROOT/skills/external-stack.json" <<'PY' || fail "production manifest invariant"
import json, re, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
expected = {
    "anti-slop-design", "humanizer", "creator", "filler", "improver",
    "reviewer", "hallmark", "unslop-ui", "avoid-ai-design",
    "orchestration-practices", "research-prompt", "agent-guard",
    "decisions", "next-decision", "review-triage",
    "cheap-delegate", "fanout", "gauntlet", "i-have-adhd",
    "ideas", "self-improve", "astraplan", "wrap-up",
    "worktree",
    "verify", "review", "ketchup", "correct", "model-check",
    "no-slop",
}
assert {item["name"] for item in data["skills"]} == expected
assert all(re.fullmatch(r"[0-9a-f]{40}", item["commit"]) for item in data["skills"])
workflow = {
    "cheap-delegate", "fanout", "gauntlet", "i-have-adhd",
    "ideas", "self-improve", "astraplan", "wrap-up",
    "worktree",
}
for item in data["skills"]:
    if item["name"] == "review":
        # Claude is left out: gstack ships its own `review` skill there, and a
        # same-name unmanaged skill aborts the whole sync.
        assert item["targets"] == ["Codex", "OpenCode", "Omp", "Hermes", "Warp"], item
    elif item["name"] not in workflow:
        assert item["targets"] == ["Claude", "Codex", "OpenCode", "Omp", "Hermes", "Warp"], item
    else:
        portable = item['name'] in {'cheap-delegate', 'wrap-up', 'i-have-adhd', 'ideas'}
        assert item["targets"] == ["OpenCode", "Omp", "Hermes"] + (["Warp"] if portable else []), item
# The private fleet stack (never graduated) carries exactly the client-anchored and
# Hermes-bound skills; the two manifests are disjoint.
import os
fleet_p = os.path.join(os.path.dirname(sys.argv[1]), "fleet-stack.json")
if os.path.exists(fleet_p):
    fleet = json.load(open(fleet_p, encoding="utf-8"))
    fleet_names = {item["name"] for item in fleet["skills"]}
    assert fleet_names == {"propuesta", "opportunity-to-project", "fleet-service",
                           "open-design", "plan-to-repo", "product-manager", "graduate",
                           "coder-workspace"}, fleet_names
    assert not (fleet_names & expected)
    for item in fleet["skills"]:
        if item["name"] == "plan-to-repo":
            assert item["targets"] == ["OpenCode", "Omp"], item
        elif item["name"] in {"fleet-service", "open-design", "product-manager", "graduate",
                              "coder-workspace"}:
            assert item["targets"] == ["OpenCode", "Omp", "Hermes"], item
        else:
            assert "targets" not in item, item
unslop = next(item for item in data["skills"] if item["name"] == "unslop-ui")
assert unslop["repo"] == "https://github.com/JCarterJohnson/vibecoded-design-tells.git"

# New upstream versions invoke these files at runtime. A correct digest of an
# incomplete selection would still leave a broken installed skill.
by_name = {s["name"]: s for s in data["skills"]}
for name, required in {
    "hallmark": ["scripts/theme.mjs", "scripts/photos.json", "scripts/sloplint.mjs",
                 "scripts/sloplint-render.mjs", "references/flow.md"],
    "avoid-ai-design": ["scripts/detect.mjs", "references/ai-tells-catalog.md"],
    "decisions": ["agents/openai.yaml"],
}.items():
    for path in required:
        assert any(path == inc or path.startswith(inc + "/")
                   for inc in by_name[name]["include"]), (name, path)

# Exercise the portable single-line subset even on stdlib-only hosts. Parse
# the complete documents as YAML as well where the parser is installed.
from pathlib import Path
root = Path(sys.argv[1]).resolve().parents[1]
try:
    import yaml
except ImportError:
    yaml = None
owned = [*root.glob("skills/*/SKILL.md"), *root.glob("plugins/*/skills/*/SKILL.md")]
assert owned
for path in owned + list(root.glob(".claude/commands/*.md")):
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n") and "\n---\n" in text[4:], path
    header = text[4:].split("\n---\n", 1)[0]
    if yaml:
        assert isinstance(yaml.safe_load(header)["description"], str), path
    if path.name != "SKILL.md":
        continue
    name = path.parent.name
    assert len(name) <= 64 and re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name), path
    assert f"name: {name}" in header.splitlines(), path
    desc, = re.findall(r"^description: (.+)$", header, re.M)
    assert ": " not in desc or desc.startswith(("'", '"')), path
    assert 0 < len(desc.strip(chr(34) + chr(39)).strip()) <= 1024, path
    assert not set("<>") & set(desc), path
PY
ok "production manifest pins the general and orchestratormaxxing workflow stacks"

# Build a tiny pinned upstream and a repo-local router fixture. No network is
# allowed in this contract; --source is the deterministic source injection.
FIXTURE_REPO="$TMP/upstream"
mkdir -p "$FIXTURE_REPO/skill" "$TMP/harness/bin" "$TMP/harness/skills/anti-slop-design"
printf '%s\n' '---' 'name: sample' 'description: fixture' '---' '# Sample' > "$FIXTURE_REPO/skill/SKILL.md"
git -C "$FIXTURE_REPO" init -q
git -C "$FIXTURE_REPO" config user.email test@example.invalid
git -C "$FIXTURE_REPO" config user.name test
git -C "$FIXTURE_REPO" add skill/SKILL.md
git -C "$FIXTURE_REPO" commit -qm fixture
FIXTURE_COMMIT="$(git -C "$FIXTURE_REPO" rev-parse HEAD)"
cp "$ROOT/bin/sync-agent-skills" "$TMP/harness/bin/sync-agent-skills"
cp "$ROOT/skills/anti-slop-design/SKILL.md" "$TMP/harness/skills/anti-slop-design/SKILL.md"

python3 - "$TMP/manifest.json" "$FIXTURE_REPO" "$FIXTURE_COMMIT" "$TMP/harness" <<'PY'
import hashlib, json, pathlib, sys
manifest, source, commit, harness = sys.argv[1:]
def digest(root):
    root = pathlib.Path(root)
    out = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root).as_posix()
        out.update(rel.encode()); out.update(b"\0")
        out.update(hashlib.sha256(path.read_bytes()).hexdigest().encode()); out.update(b"\n")
    return out.hexdigest()
data = {
    "schema_version": 1,
    "skills": [
        {"name": "anti-slop-design", "repo": "local://orchestratormaxxing", "commit": "0" * 40,
         "path": "skills/anti-slop-design", "include": ["SKILL.md"], "license": "MIT",
         "tree_sha256": digest(pathlib.Path(harness) / "skills/anti-slop-design")},
        {"name": "sample", "repo": "fixture://upstream", "commit": commit,
         "path": "skill", "include": ["SKILL.md"], "license": "MIT",
         "tree_sha256": digest(pathlib.Path(source) / "skill")},
        {"name": "open-hermes", "repo": "fixture://upstream", "commit": commit,
         "path": "skill", "include": ["SKILL.md"], "license": "MIT",
         "targets": ["OpenCode", "Hermes"],
         "tree_sha256": digest(pathlib.Path(source) / "skill")},
        {"name": "warp-only", "repo": "fixture://upstream", "commit": commit,
         "path": "skill", "include": ["SKILL.md"], "license": "MIT",
         "targets": ["Warp"], "tree_sha256": digest(pathlib.Path(source) / "skill")},
    ],
}
pathlib.Path(manifest).write_text(json.dumps(data), encoding="utf-8")
PY

run_sync() {
  local task_home="$1"
  shift
  HOME="$task_home" CODEX_HOME="$task_home/custom-codex" XDG_CONFIG_HOME="$task_home/.config" \
    "$TMP/harness/bin/sync-agent-skills" \
      --manifest "$TMP/manifest.json" \
      --source "fixture://upstream=$FIXTURE_REPO" "$@"
}

# C2: one invocation installs both payloads into all four native roots and
# respects CODEX_HOME instead of hard-coding ~/.codex.
HOME1="$TMP/home-four"
mkdir -p "$HOME1/.hermes" "$HOME1/.claude"
: > "$HOME1/.hermes/kanban.db"
printf 'preserve me\n' > "$HOME1/.claude/CLAUDE.md"
run_sync "$HOME1" > "$TMP/install.out"
for root in "$HOME1/.claude/skills" "$HOME1/custom-codex/skills" \
            "$HOME1/.config/opencode/skills" "$HOME1/.hermes/skills"; do
  test -f "$root/sample/SKILL.md" || fail "four-host install"
  test -f "$root/anti-slop-design/.orchestratormaxxing-source.json" || fail "four-host provenance"
done
test ! -e "$HOME1/.claude/skills/open-hermes" || fail "target filter leaked into Claude"
test ! -e "$HOME1/custom-codex/skills/open-hermes" || fail "target filter leaked into Codex"
test -f "$HOME1/.config/opencode/skills/open-hermes/SKILL.md" || fail "OpenCode target missing"
test -f "$HOME1/.hermes/skills/open-hermes/SKILL.md" || fail "Hermes target missing"
ok "one sync installs atomically to Claude, Codex, OpenCode, and Hermes"

# C3: absent production kanban.db means Hermes is untouched while the other
# three hosts still install. This prevents collisions with unrelated apps.
HOME2="$TMP/home-no-hermes"
run_sync "$HOME2" > "$TMP/no-hermes.out"
test ! -e "$HOME2/.agents" || fail "Warp absent must not create shared footprint"
test -f "$HOME2/.claude/skills/sample/SKILL.md" || fail "three-host install"
test ! -e "$HOME2/.hermes/skills/sample" || fail "Hermes production gate"
grep -q 'Hermes skipped' "$TMP/no-hermes.out" || fail "Hermes skip report"
ok "Hermes requires its real kanban.db production marker"

# C3b: documented CLI-only presence enables explicit Warp skills; implicit
# targets and host-specific skills stay out, collisions abort before any write.
HOME_WARP="$TMP/home-warp"
if [ "$(uname -s)" = Darwin ]; then
  mkdir -p "$HOME_WARP/.warp_cli"; : > "$HOME_WARP/.warp_cli/settings.toml"
else
  mkdir -p "$HOME_WARP/.config/warp-terminal/cli"; : > "$HOME_WARP/.config/warp-terminal/cli/settings.toml"
fi
run_sync "$HOME_WARP" > "$TMP/warp.out"
test -f "$HOME_WARP/.agents/skills/warp-only/.orchestratormaxxing-source.json" || fail "explicit Warp skill missing"
test ! -e "$HOME_WARP/.agents/skills/sample" || fail "implicit target leaked into Warp"
test ! -e "$HOME_WARP/.agents/skills/open-hermes" || fail "host workflow leaked into Warp"
cp "$HOME_WARP/.agents/AGENTS.md" "$TMP/warp-rules"
run_sync "$HOME_WARP" > "$TMP/warp-repeat.out"
cmp "$TMP/warp-rules" "$HOME_WARP/.agents/AGENTS.md" || fail "Warp rules not idempotent"
rm "$HOME_WARP/.agents/skills/warp-only/.orchestratormaxxing-source.json"
printf 'user owned\n' > "$HOME_WARP/.agents/skills/warp-only/SKILL.md"
if run_sync "$HOME_WARP" > "$TMP/warp-collision.out" 2>&1; then fail "unmanaged Warp collision accepted"; fi
grep -q 'user owned' "$HOME_WARP/.agents/skills/warp-only/SKILL.md" || fail "unmanaged Warp content lost"
ok "Warp CLI presence, explicit selection, idempotence and collision refusal"

# C3c: omp (oh-my-pi) is live iff ~/.omp/agent exists. Live: default-target and
# explicitly-Omp skills land in its native ~/.omp/agent/skills with provenance and
# the anti-slop doctrine reaches ~/.omp/agent/AGENTS.md idempotently; a skill whose
# explicit targets omit Omp stays out. Absent (C3's HOME2): no ~/.omp footprint.
test ! -e "$HOME2/.omp" || fail "omp absent must not create ~/.omp"
HOME_OMP="$TMP/home-omp"
mkdir -p "$HOME_OMP/.omp/agent"
run_sync "$HOME_OMP" > "$TMP/omp.out"
test -f "$HOME_OMP/.omp/agent/skills/sample/.orchestratormaxxing-source.json" || fail "omp default-target skill missing"
test -f "$HOME_OMP/.omp/agent/skills/anti-slop-design/SKILL.md" || fail "omp router skill missing"
test ! -e "$HOME_OMP/.omp/agent/skills/open-hermes" || fail "OpenCode+Hermes-only skill leaked into omp"
test ! -e "$HOME_OMP/.omp/agent/skills/warp-only" || fail "Warp-only skill leaked into omp"
grep -q 'Omp' "$TMP/omp.out" || fail "omp target not reported"
cp "$HOME_OMP/.omp/agent/AGENTS.md" "$TMP/omp-rules"
run_sync "$HOME_OMP" > "$TMP/omp-repeat.out"
cmp "$TMP/omp-rules" "$HOME_OMP/.omp/agent/AGENTS.md" || fail "omp doctrine not idempotent"
ok "omp presence gate, native skill root, explicit-target exclusion, idempotent doctrine"

# C4: an unmanaged same-name skill aborts during preflight before any sibling
# target is written; the installer never destroys user-owned skill content.
HOME3="$TMP/home-collision"
mkdir -p "$HOME3/custom-codex/skills/sample"
printf 'user owned\n' > "$HOME3/custom-codex/skills/sample/SKILL.md"
if run_sync "$HOME3" > "$TMP/collision.out" 2>&1; then
  fail "unmanaged collision refusal"
fi
grep -q 'refusing to replace unmanaged Codex skill' "$TMP/collision.out" || fail "collision diagnostic"
test ! -e "$HOME3/.claude/skills/sample" || fail "collision preflight atomicity"
grep -q 'user owned' "$HOME3/custom-codex/skills/sample/SKILL.md" || fail "collision preservation"
ok "unmanaged collisions fail closed before the first write"

# C5: a dirty or substituted upstream cannot pass merely by retaining the
# pinned Git HEAD; the selected payload hash must also match.
printf '\ndrift\n' >> "$FIXTURE_REPO/skill/SKILL.md"
HOME4="$TMP/home-drift"
if run_sync "$HOME4" > "$TMP/drift.out" 2>&1; then
  fail "payload hash gate"
fi
grep -q 'payload hash mismatch for sample' "$TMP/drift.out" || fail "hash mismatch diagnostic"
test ! -e "$HOME4/.claude/skills/sample" || fail "hash preflight atomicity"
ok "payload drift is rejected before installation"
git -C "$FIXTURE_REPO" checkout -q -- skill/SKILL.md

# C6: all four hosts receive an idempotent always-on generation rule without
# erasing existing instructions; OpenCode's coding prompt also refreshes
# existing installer-owned agents as a second native surface.
for rules in "$HOME1/.claude/CLAUDE.md" "$HOME1/custom-codex/AGENTS.md" \
             "$HOME1/.config/opencode/AGENTS.md" "$HOME1/.hermes/AGENTS.md"; do
  grep -q 'Automatic anti-slop UI generation' "$rules" || fail "global generation trigger"
  test "$(grep -c 'orchestratormaxxing:anti-slop-design:begin' "$rules")" -eq 1 || fail "idempotent doctrine marker"
done
grep -q 'preserve me' "$HOME1/.claude/CLAUDE.md" || fail "existing doctrine preservation"
run_sync "$HOME1" > "$TMP/reinstall.out"
test "$(grep -c 'orchestratormaxxing:anti-slop-design:begin' "$HOME1/.claude/CLAUDE.md")" -eq 1 || fail "doctrine reinstall idempotency"
grep -q 'PRE_ANTI_SLOP_PROMPT,' "$ROOT/install.sh" || fail "OpenCode prompt migration"
grep -q 'load the anti-slop-design skill automatically' "$ROOT/install.sh" || fail "OpenCode generation trigger"
ok "generation-time routing is wired into every host"

# C7: the deployed command lives in ~/.local/bin, outside the repository.  An
# explicit local:// source must remain authoritative after relocation; deriving
# the router source from the executable path breaks every real install.sh run.
RELOCATED="$TMP/relocated/bin"
mkdir -p "$RELOCATED"
cp "$ROOT/bin/sync-agent-skills" "$RELOCATED/sync-agent-skills"
chmod +x "$RELOCATED/sync-agent-skills"
HOME5="$TMP/home-relocated"
HOME="$HOME5" CODEX_HOME="$HOME5/custom-codex" \
  "$RELOCATED/sync-agent-skills" \
    --manifest "$TMP/manifest.json" \
    --source "local://orchestratormaxxing=$TMP/harness" \
    --source "fixture://upstream=$FIXTURE_REPO" \
    --no-hermes > "$TMP/relocated.out" \
  || fail "relocated command local source override"
test -f "$HOME5/.claude/skills/anti-slop-design/SKILL.md" \
  || fail "relocated command local payload"
ok "relocated command honors the explicit repo-local source"

printf '1..%d\n' "$PASS"
