#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
HOME_DIR="$TMP/home"
# Exercise the fixture's Warp settings and workflows even on XDG-configured hosts.
unset XDG_CONFIG_HOME XDG_DATA_HOME
STUBS="$TMP/stubs"
mkdir -p "$HOME_DIR/.codex" "$HOME_DIR/.claude" "$HOME_DIR/.config/opencode" "$STUBS"
PYTHON3_BIN="$(command -v python3)"
ln -s "$PYTHON3_BIN" "$STUBS/python3"

fail() { printf 'warp-agent-install contract: %s\n' "$*" >&2; exit 1; }

cat > "$HOME_DIR/.codex/config.toml" <<'TOML'
model = "keep-me"

[tui]
notification_condition = "never" # preserve this comment
raw_output_mode = true

[unrelated]
value = 42
TOML
cat > "$HOME_DIR/.claude/settings.json" <<'JSON'
{
  "unrelated": {"keep": true},
  "hooks": {
    "SessionStart": [
      {"hooks": [{"type": "command", "command": "printf unrelated"},
                  {"type": "command", "command": "memoryctl brief --max-bytes 12000 2>/dev/null; true"},
                  {"type": "command", "command": "session-log tail 2>/dev/null; true"}]},
      {"hooks": [{"type": "command", "command": "bash /old/repo/orchestrator/hooks/tmux-stamp.sh"}]}
    ],
    "Stop": [{"hooks": [{"type": "command", "command": "python3 /old/repo/orchestrator/hooks/orch-notify.py"}]},
             {"hooks": [{"type": "command", "command": "mem-audit; true"},
                        {"type": "command", "command": "printf stop-unrelated"}]}],
    "Notification": [{"matcher": "*", "hooks": [{"type": "command", "command": "python3 /old/repo/orchestrator/hooks/orch-notify.py"}]}],
    "PreCompact": [{"hooks": [{"type": "command", "command": "python3 /old/repo/orchestrator/hooks/orch-notify.py"}]}]
  }
}
JSON
cat > "$HOME_DIR/.codex/hooks.json" <<'JSON'
{
  "keep_top_level": true,
  "hooks": {
    "SessionStart": [
      {"hooks": [{"type": "command", "command": "printf codex-unrelated"}]},
      {"hooks": [{"type": "command", "command": "o=\"$(loop-tick --gate --quiet)\"; true"}]},
      {"hooks": [
        {"type": "command", "command": "session-log tail 2>/dev/null; true"},
        {"type": "command", "command": "printf mixed-unrelated"}
      ]},
      {"hooks": [{"type": "command", "command": "warp-agent-event claude session_start; true"}]}
    ],
    "Stop": [
      {"hooks": [{"type": "command", "command": "mem-audit; true"}]},
      {"hooks": [{"type": "command", "command": "printf codex-stop-unrelated"}]}
    ]
  }
}
JSON
printf 'set-option -g status on\n' > "$HOME_DIR/.tmux.conf"
: > "$HOME_DIR/.bashrc"
: > "$HOME_DIR/.zshrc"

cat > "$STUBS/codex" <<'SH'
#!/bin/sh
case "$*" in
  'plugin marketplace list --json')
    printf '{"marketplaces":[{"root":"%s"}]}\n' "$STUB_REPO" ;;
  'plugin list --json --marketplace personal')
    printf '{"installed":[{"pluginId":"orchestratormaxxing@personal","installed":true,"enabled":true,"version":"%s"}]}\n' "$STUB_VERSION" ;;
  *) printf '{}\n' ;;
esac
SH
# harness-precondition: tmux stubbed — a fake tmux, never the real binary (C9, tests/harness-skip-protocol)
cat > "$STUBS/tmux" <<'SH'
#!/bin/sh
case "$1" in list-sessions) exit 1 ;; *) exit 0 ;; esac
SH
cat > "$STUBS/systemctl" <<'SH'
#!/bin/sh
case "$*" in *is-enabled*) exit 1 ;; *) exit 0 ;; esac
SH
cat > "$STUBS/launchctl" <<'SH'
#!/bin/sh
printf '%s\n' "$*" >> "$STUB_LAUNCHCTL_LOG"
case "$1" in
  list)
    printf '%s\n' '- 0 com.orchestratormaxxing.loop'
    ;;
  print)
    # Emulates a LOADED agent. install.sh re-syncs only an agent whose plist path is the
    # file it just wrote under $HOME (ownership guard), so the path we report decides
    # whether bootout/bootstrap may happen: STUB_LAUNCHCTL_HOME is the fixture home by
    # default and is pointed at a foreign home in the negative case below.
    case "${2:-}" in
      gui/*/com.orchestratormaxxing.loop|gui/*/com.orchestratormaxxing.cogload-nightly|gui/*/com.orchestratormaxxing.cogload-catchup)
        _label="${2##*/}"
        printf '\tpath = %s/Library/LaunchAgents/%s.plist\n\tstate = not running\n' "${STUB_LAUNCHCTL_HOME:?}" "$_label"
        exit 0
        ;;
      *) exit 1 ;;
    esac
    ;;
  bootout|bootstrap) exit 0 ;;
  *) exit 1 ;;
esac
SH
chmod +x "$STUBS/codex" "$STUBS/tmux" "$STUBS/systemctl" "$STUBS/launchctl"

# install.sh reloads already-armed schedulers on Darwin.  The contract must
# never let its disposable HOME reach the operator's real launchd domain.
test -x "$STUBS/launchctl" \
  || fail 'launchctl must be fixture-isolated before install.sh runs'

export STUB_REPO="$ROOT"
export STUB_VERSION
export STUB_LAUNCHCTL_LOG="$TMP/launchctl.log"
export STUB_LAUNCHCTL_HOME="$HOME_DIR"
# Disposable installations exercise task skills without provisioning a host.
export TASK_KIT_OFFLINE=1
STUB_VERSION="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' \
  "$ROOT/plugins/orchestratormaxxing/.codex-plugin/plugin.json")"

run_install() {
  HOME="$HOME_DIR" CODEX_HOME="$HOME_DIR/.codex" \
    ORCHESTRATORMAXXING_SKIP_EXTERNAL_SKILLS=1 \
    PATH="$STUBS:/usr/bin:/bin" bash "$ROOT/install.sh" >"$TMP/install.out" 2>"$TMP/install.err" || {
      tail -n 30 "$TMP/install.err" >&2
      fail 'install.sh failed in disposable home'
    }
}

# Upgrade old owned copies and a direct bridge without touching native data.
legacy="$HOME_DIR/.claude/projects/$(printf '%s' "$ROOT" | tr / -)/memory"
oc="$HOME_DIR/.config/opencode/plugins/orchestratormaxxing-memory.js"
omp="$HOME_DIR/.omp/agent/hooks/pre/orchestratormaxxing-memory.ts"
mkdir -p "$(dirname "$legacy")" "$(dirname "$oc")" "$(dirname "$omp")"
ln -s "$ROOT/.agents/memory" "$legacy"
mkdir -p "$HOME_DIR/.config/opencode/skills/solplan" "$HOME_DIR/.claude/skills/memory" "$HOME_DIR/.codex/agents"
mkdir -p "$HOME_DIR/.config/opencode/agents" "$HOME_DIR/.config/opencode/skills/kimiplanglmbuild"
echo custom > "$HOME_DIR/.config/opencode/agents/kimiplan.md"
echo '{"name":"kimiplanglmbuild","repo":"local://orchestratormaxxing","path":"plugins/orchestratormaxxing/skills/kimiplanglmbuild","managed_by":"orchestratormaxxing/bin/sync-agent-skills"}' > "$HOME_DIR/.config/opencode/skills/kimiplanglmbuild/.orchestratormaxxing-source.json"
echo custom > "$HOME_DIR/.claude/skills/memory/SKILL.md"
echo '{"name":"solplan","repo":"local://orchestratormaxxing","path":"plugins/orchestratormaxxing/skills/solplan","managed_by":"orchestratormaxxing/bin/sync-agent-skills"}' > "$HOME_DIR/.config/opencode/skills/solplan/.orchestratormaxxing-source.json"
printf '%s\n' 'name = "sol-planner"' 'description = "Read-only GPT-6.2 Sol planner at Ultra reasoning with bounded delegation"' > "$HOME_DIR/.codex/agents/sol-planner.toml"
echo '// orchestratormaxxing — OpenCode governed-memory parity plugin.' > "$oc"
echo '// orchestratormaxxing — oh-my-pi (omp) governed-memory parity hook.' > "$omp"
run_install
[[ ! -L "$legacy" && ! -e "$oc" && ! -e "$omp" ]] || fail 'legacy memory adapters still active'
mkdir "$legacy"
echo native > "$legacy/keep"
if [ "$(uname -s)" = Linux ] && [ -f "$ROOT/deploy/task-kit-fleet.timer" ]; then
  for unit in task-kit-fleet.timer task-kit-fleet.service; do
    cmp "$ROOT/deploy/$unit" "$HOME_DIR/.config/systemd/user/$unit" || fail "missing $unit"
  done
fi
test ! -f "$HOME_DIR/.agents/AGENTS.md" || fail 'Warp-less install created global Warp rules'
case "$(uname -s)" in
  Darwin) WARP_FIXTURE="$HOME_DIR/.warp_cli/settings.toml" ;;
  *) WARP_FIXTURE="$HOME_DIR/.config/warp-terminal/cli/settings.toml" ;;
esac
mkdir -p "$(dirname "$WARP_FIXTURE")" "$HOME_DIR/.agents"
printf '[agents.execution_profiles.default]\ncommand_denylist = []\n' > "$WARP_FIXTURE"
printf 'keep my shared rules\n' > "$HOME_DIR/.agents/AGENTS.md"
run_install
grep -q 'keep my shared rules' "$HOME_DIR/.agents/AGENTS.md" || fail 'Warp global rules lost user text'
grep -q 'Warp routing:' "$HOME_DIR/.agents/AGENTS.md" || fail 'Warp routing missing'
grep -q 'Frontier orchestrator workers' "$HOME_DIR/.agents/AGENTS.md" || fail 'Warp doctrine missing'
cp "$HOME_DIR/.agents/AGENTS.md" "$TMP/warp-global-rules"
run_install
cmp "$TMP/warp-global-rules" "$HOME_DIR/.agents/AGENTS.md" || fail 'Warp rules reinstall not idempotent'
# Claude-only working rules. Leaks are checked first so that a leak fails as a leak.
for other in "$HOME_DIR/.codex/AGENTS.md" "$HOME_DIR/.config/opencode/AGENTS.md" \
  "$HOME_DIR/.agents/AGENTS.md" "$HOME_DIR/.config/orchestratormaxxing/warp-global-rules.md"; do
  [ -f "$other" ] || fail "expected global file missing: $other"
  ! grep -qE 'Claude working rules|Run the full suite once' "$other" || fail "Claude-only rules leaked into $other"
done
[ "$(grep -c 'Claude working rules' "$HOME_DIR/.claude/CLAUDE.md")" = 1 ] \
  || fail 'Claude working rules missing or duplicated in the Claude global file'
test -f "$HOME_DIR/.codex/agents/astra-planner.toml" || fail 'Astra planner not deployed'
mkdir -p "$TMP/first"
for path in \
  "$HOME_DIR/.codex/config.toml" \
  "$HOME_DIR/.codex/hooks.json" \
  "$HOME_DIR/.claude/settings.json" \
  "$HOME_DIR/.claude/CLAUDE.md" \
  "$HOME_DIR/.tmux.conf" \
  "$HOME_DIR/.bashrc" \
  "$HOME_DIR/.zshrc"; do
  sha256sum "$path"
  cp "$path" "$TMP/first/$(basename "$path").snapshot"
done > "$TMP/first.sha"
run_install
for path in \
  "$HOME_DIR/.codex/config.toml" \
  "$HOME_DIR/.codex/hooks.json" \
  "$HOME_DIR/.claude/settings.json" \
  "$HOME_DIR/.claude/CLAUDE.md" \
  "$HOME_DIR/.tmux.conf" \
  "$HOME_DIR/.bashrc" \
  "$HOME_DIR/.zshrc"; do
  sha256sum "$path"
done > "$TMP/second.sha"
if ! cmp -s "$TMP/first.sha" "$TMP/second.sha"; then
  for path in \
    "$HOME_DIR/.codex/config.toml" \
    "$HOME_DIR/.codex/hooks.json" \
    "$HOME_DIR/.claude/settings.json" \
    "$HOME_DIR/.claude/CLAUDE.md" \
    "$HOME_DIR/.tmux.conf" \
    "$HOME_DIR/.bashrc" \
    "$HOME_DIR/.zshrc"; do
    diff -u "$TMP/first/$(basename "$path").snapshot" "$path" || true
  done >&2
  fail 'second install changed managed configuration'
fi

if [ "$(uname -s)" = Darwin ]; then
  for label in com.orchestratormaxxing.loop \
               com.orchestratormaxxing.cogload-nightly \
               com.orchestratormaxxing.cogload-catchup; do
    grep -Fq "bootout gui/$(id -u)/$label" "$STUB_LAUNCHCTL_LOG" \
      || fail "Darwin install did not exercise bootout for $label"
    grep -Fq "bootstrap gui/$(id -u) $HOME_DIR/Library/LaunchAgents/$label.plist" \
      "$STUB_LAUNCHCTL_LOG" \
      || fail "Darwin install did not exercise fixture bootstrap for $label"
  done
  if grep -Fq "$HOME/Library/LaunchAgents" "$STUB_LAUNCHCTL_LOG"; then
    fail 'disposable install touched the operator LaunchAgents path'
  fi
  # Ownership guard (negative): the loaded agents belong to ANOTHER home → the installer
  # must write its plists but never bootout/bootstrap them (a fixture, a proof, or a second
  # account must not hijack the real agents). Proven red against the pre-guard installer.
  : > "$STUB_LAUNCHCTL_LOG"
  STUB_LAUNCHCTL_HOME="/Users/someone-else" HOME="$HOME_DIR" CODEX_HOME="$HOME_DIR/.codex" \
    PATH="$STUBS:$PATH" ORCHESTRATORMAXXING_SKIP_EXTERNAL_SKILLS=1 bash "$ROOT/install.sh" >/dev/null 2>&1 || true
  if grep -Eq "bootout|bootstrap" "$STUB_LAUNCHCTL_LOG"; then
    fail "install re-armed a launch agent owned by another home: $(grep -E 'bootout|bootstrap' "$STUB_LAUNCHCTL_LOG" | head -2)"
  fi
  grep -Fq "another home" "$TMP/install-foreign.log" 2>/dev/null || true
fi

python3 - "$HOME_DIR" "$ROOT" <<'PY'
import json, pathlib, sys, tomllib
home = pathlib.Path(sys.argv[1])
cfg_text = (home / ".codex/config.toml").read_text()
cfg = tomllib.loads(cfg_text)
assert cfg["model"] == "keep-me"
assert cfg["unrelated"]["value"] == 42
assert cfg["tui"]["notification_condition"] == "always"
assert "raw_output_mode" not in cfg["tui"]
assert "# preserve this comment" in cfg_text

settings = json.loads((home / ".claude/settings.json").read_text())
assert settings["unrelated"] == {"keep": True}
commands = [
    hook.get("command", "")
    for groups in settings["hooks"].values()
    for group in groups
    for hook in group.get("hooks", [])
]
assert commands.count('printf unrelated') == 1
assert commands.count("printf stop-unrelated") == 1
assert (home / ".claude/skills/memory/SKILL.md").read_text().strip() == "custom"
assert not (home / ".config/opencode/skills/solplan").exists()
assert not (home / ".codex/agents/sol-planner.toml").exists()
planner = tomllib.loads((home / ".codex/agents/astra-planner.toml").read_text())
assert (planner["model"], planner["model_reasoning_effort"]) == ("gpt-6.3-astra", "max")
assert not (home / ".config/opencode/skills/kimiplanglmbuild").exists()
assert (home / ".config/opencode/agents/kimiplan.md").read_text().strip() == "custom"
assert not list((home / ".claude/commands").glob("kimiplan*"))
oc = json.loads((home / ".config/opencode/opencode.json").read_text())
assert oc["agent"]["plan"]["disable"] is True
assert oc["agent"]["deepseekv4-coder"]["model"] == "ollama-cloud/deepseek-v4.1-flash:1214"
assert not any(tool in c for c in commands for tool in ("memoryctl", "mem-audit", "session-log"))
assert not (home / ".config/opencode/plugins/orchestratormaxxing-memory.js").exists()
assert not (home / ".omp/agent/hooks/pre/orchestratormaxxing-memory.ts").exists()
native = home / ".claude/projects" / str(pathlib.Path(sys.argv[2]).resolve()).replace("/", "-") / "memory"
assert (native / "keep").read_text().strip() == "native"
assert "Code as memory" in (home / ".codex/AGENTS.md").read_text()
assert not any("orchestrator/hooks/orch-notify.py" in c or
               "orchestrator/hooks/tmux-stamp.sh" in c for c in commands), commands
for event in ("session_start", "prompt_submit", "stop", "permission_request"):
    matches = [c for c in commands if "warp-agent-event" in c and f"claude {event}" in c]
    assert len(matches) == 1, (event, matches)
recovery = [c for c in commands if "warp-agent-recovery" in c and "register-agent claude" in c]
assert len(recovery) == 1, recovery
watchers = [c for c in commands if "loop-tick" in c]
assert len(watchers) == 1 and "--kick" in watchers[0] and "--gate" not in watchers[0], watchers

codex_hooks = json.loads((home / ".codex/hooks.json").read_text())
assert codex_hooks["keep_top_level"] is True
codex_commands = [
    hook.get("command", "")
    for groups in codex_hooks["hooks"].values()
    for group in groups
    for hook in group.get("hooks", [])
]
assert sorted(codex_commands) == sorted([
    "printf codex-unrelated", "printf mixed-unrelated", "printf codex-stop-unrelated"
]), codex_commands
backup = home / ".codex/hooks.json.pre-orchestratormaxxing-plugin"
assert backup.is_file(), "legacy Codex hooks were removed without a recoverable backup"
backup_commands = [
    hook.get("command", "")
    for groups in json.loads(backup.read_text())["hooks"].values()
    for group in groups
    for hook in group.get("hooks", [])
]
assert any("loop-tick --gate" in c for c in backup_commands), backup_commands

plugin_hooks = json.loads((pathlib.Path(sys.argv[2]) / "plugins/orchestratormaxxing/hooks/hooks.json").read_text())
plugin_watchers = [
    hook.get("command", "")
    for group in plugin_hooks["hooks"]["SessionStart"]
    for hook in group.get("hooks", [])
    if "loop-tick" in hook.get("command", "") or "codex-session-start" in hook.get("command", "")
]
assert len(plugin_watchers) == 1, plugin_watchers
assert any("--kick" in c or "codex-session-start" in c for c in plugin_watchers), plugin_watchers
assert not any("--gate" in c for c in plugin_watchers), plugin_watchers

# C10: codex plugin ships the new formatter hook, and agent-guard remains wired.
plugin_commands = [
    hook.get("command", "")
    for groups in plugin_hooks["hooks"].values()
    for group in groups
    for hook in group.get("hooks", [])
]
codex_session_start = [c for c in plugin_commands if "codex-session-start" in c]
assert len(codex_session_start) == 1, codex_session_start
assert any('agent-guard" pre' in c for c in plugin_commands)
assert any('agent-guard" post' in c for c in plugin_commands)

tmux = (home / ".tmux.conf").read_text()
assert tmux.count("# >>> orchestratormaxxing:tmux >>>") == 1
assert "set-option -g status on" in tmux
managed_tmux = (pathlib.Path(sys.argv[2]) / "shell/tmux.conf").read_text()
assert "set-option -s set-clipboard external" in managed_tmux
for rc in (home / ".bashrc", home / ".zshrc"):
    text = rc.read_text()
    assert text.count("# >>> orchestratormaxxing:c-command >>>") == 1
    assert text.count("warp-recovery.sh") == 2

root = pathlib.Path(sys.argv[2])
names = ["warp-agent-event", "warp-agent-recovery", "codex-stop-hook", "tmux-send", "o",
         "agent-done-notify", "attention-budget", "hermes-watch", "intent-queue", "model-priors"]
if (root / "install-fleet.sh").is_file():
    names += ["gpu-agent", "harness-remote", "worker-path-bench"]
    score = home / ".local/share/orchestratormaxxing/worker-path-bench/score.py"
    assert score.read_bytes() == (root / "experiments/worker-path-bench/score.py").read_bytes()
else:
    assert not (home / ".local/bin/worker-path-bench").exists()
for name in names:
    deployed = home / ".local/bin" / name
    assert deployed.is_file() and deployed.stat().st_mode & 0o111, name
    assert deployed.read_bytes() == (root / "bin" / name).read_bytes(), name
priors = home / ".config/orchestratormaxxing/model-priors.json"
assert priors.read_bytes() == (root / "knowledge/model-priors.json").read_bytes()

for name in ("warp-recovery.sh", "claude-c.sh", "codex-g.sh", "opencode-o.sh"):
    deployed = home / ".config/orchestratormaxxing" / name
    source = pathlib.Path(sys.argv[2]) / "shell" / name
    assert deployed.read_bytes() == source.read_bytes(), name
assert "CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1" in (
    home / ".config/orchestratormaxxing/claude-c.sh").read_text()
installed_c = (home / ".config/orchestratormaxxing/claude-c.sh").read_text()
installed_g = (home / ".config/orchestratormaxxing/codex-g.sh").read_text()
assert "linux_normal_screen" in installed_c
assert "codex_tui_args+=(--no-alt-screen)" in installed_g
assert '"$(uname -s 2>/dev/null)" == "Linux"' in installed_c
assert '"$(uname -s 2>/dev/null)" == "Linux"' in installed_g

plugin = home / ".config/opencode/plugins/orchestratormaxxing-notify.js"
assert plugin.is_file()
plugin_text = plugin.read_text()
assert "warp-agent-recovery register-agent opencode" in plugin_text
PY

for shell_bin in bash zsh; do
  command -v "$shell_bin" >/dev/null 2>&1 || continue
  rc="$HOME_DIR/.$shell_bin"rc
  shell_flags=(--no-rcs)
  type_check='whence -w c-ubuntu | grep function >/dev/null; whence -w g-ubuntu | grep function >/dev/null; whence -w o-ubuntu | grep function >/dev/null'
  [ "$shell_bin" != bash ] || shell_flags=(--noprofile --norc)
  [ "$shell_bin" != bash ] || type_check='test "$(type -t c-ubuntu)" = function; test "$(type -t g-ubuntu)" = function; test "$(type -t o-ubuntu)" = function'
  HOME="$HOME_DIR" PATH="$HOME_DIR/.local/bin:$STUBS:/usr/bin:/bin" \
    "$shell_bin" "${shell_flags[@]}" -c '. "$1"; eval "$2"' \
    shell "$rc" "$type_check" || fail "$shell_bin did not load c-ubuntu/g-ubuntu/o-ubuntu from the installed rc block"
done

printf 'warp-agent-install contract: PASS\n'
