#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# `harness-verify` supplies this path. Markers are evidence about where observation
# stopped, not a causal claim; direct standalone runs remain silent and unchanged.
trace() {
  [ -n "${HARNESS_TRACE_FILE:-}" ] || return 0
  printf '%s %s\n' "$1" "$2" >> "$HARNESS_TRACE_FILE"
}
stage_begin() { trace BEGIN "$1"; }
stage_end() { trace END "$1"; }

mkdir -p "$tmp/home/.local/share/opencode"
printf '%s\n' '{"ollama-cloud":{"key":"must-not-be-read"}}' > "$tmp/home/.local/share/opencode/auth.json"

stage_begin policy-module
python3 - "$root/bin/oll" <<'PY'
import runpy, sys
mod = runpy.run_path(sys.argv[1])
assert mod["estimate_input_tokens"]("abcdef", 3) == 2
assert mod["estimate_input_tokens"]("abcdefg", 3) == 3
assert mod["input_limit"]() == 50000
flash = "deepseek-v4.1-flash:1214"
ember = "opencode-go/muse-ember-1.1"
assert mod["DEFAULT_MODEL"] == mod["select_model"]() == ember
assert mod["OLLAMA_DEFAULT_MODEL"] == mod["REASONING_MODEL"] == mod["select_model"](reasoning=True) == flash
assert mod["NORMAL_WORKER_MODELS"] == (ember, flash)
for agent, profile in {"ember-coder": "volume", "deepseekv4-coder": "reasoning",
                       "glm-coder": "reasoning", "kimi-k3-coder": "long-horizon",
                       "kimi-coder": "bounded-code", "qwen-coder": "general",
                       "minimax-coder": "long-context"}.items():
    volume = profile in ("volume", "general")
    expected = {"profile": profile, "agent": "ember-coder" if volume else "deepseekv4-coder",
                "model": ember if volume else flash}
    assert mod["resolve_stateful_route"](profile) == expected
    assert mod["resolve_stateful_agent"](agent) == expected
try:
    mod["resolve_stateful_agent"]("user-agent")
except KeyError:
    pass
else:
    raise AssertionError("custom agent resolved as harness-owned")
assert mod["LEGACY_MODEL_REPLACEMENTS"] == dict.fromkeys((
    "deepseek-v4-flash:0731", "qwen3.5:397b", "glm-4.7", "glm-5", "glm-5.1", "glm-5.2",
    "kimi-k2.5", "kimi-k2.6", "kimi-k2-thinking", "qwen3-coder-next",
    "qwen3-coder:480b", "qwen3-vl:235b"), flash)
PY
stage_end policy-module

stage_begin stateful-route-cli
route_json="$(HOME="$tmp/noauth" "$root/bin/oll" --route-profile long-horizon --json)"
[ "$route_json" = '{"agent":"deepseekv4-coder","model":"deepseek-v4.1-flash:1214","profile":"long-horizon"}' ]
python3 - "$route_json" <<'PY'
import json, sys
assert json.loads(sys.argv[1]) == {
    "profile": "long-horizon", "agent": "deepseekv4-coder", "model": "deepseek-v4.1-flash:1214"
}
PY
for agent in oplanner kimiplan; do
  if HOME="$tmp/noauth" "$root/bin/oll" --route-agent "$agent" --json >/dev/null 2>&1; then
    echo "retired planner resolved: $agent" >&2
    exit 1
  fi
done
[ "$(HOME="$tmp/noauth" "$root/bin/oll" --route-agent deepseekv4-coder)" = $'reasoning\tdeepseekv4-coder\tdeepseek-v4.1-flash:1214' ]
set +e
HOME="$tmp/noauth" "$root/bin/oll" --route-profile unknown >"$tmp/route-out" 2>"$tmp/route-err"
route_rc=$?
HOME="$tmp/noauth" "$root/bin/oll" --route-agent user-agent >"$tmp/agent-out" 2>"$tmp/agent-err"
agent_rc=$?
HOME="$tmp/noauth" "$root/bin/oll" prompt --route-profile volume >"$tmp/combo-out" 2>"$tmp/combo-err"
combo_rc=$?
HOME="$tmp/noauth" "$root/bin/oll" prompt --json >"$tmp/json-out" 2>"$tmp/json-err"
json_rc=$?
HOME="$tmp/noauth" "$root/bin/oll" --check-model kimi-k2.6 --json >"$tmp/check-old-out" 2>"$tmp/check-old-err"
check_old_rc=$?
set -e
[ "$route_rc" -eq 2 ]
grep -q 'unknown' "$tmp/route-err"
[ "$agent_rc" -eq 2 ]
grep -q 'not harness-owned' "$tmp/agent-err"
[ "$combo_rc" -eq 2 ]
grep -q 'cannot be combined' "$tmp/combo-err"
[ "$json_rc" -eq 2 ]
grep -q -- '--json is only valid' "$tmp/json-err"
[ "$check_old_rc" -eq 2 ]
grep -q "use 'deepseek-v4.1-flash:1214'" "$tmp/check-old-err"
[ ! -s "$tmp/check-old-out" ]
allowed_json="$(HOME="$tmp/noauth" "$root/bin/oll" --check-model kimi-k3 --json)"
python3 - "$allowed_json" <<'PY'
import json, sys
assert json.loads(sys.argv[1]) == {"model": "kimi-k3", "status": "allowed"}
PY
stage_end stateful-route-cli

stage_begin cli-model-selection
# Scratch HOME: main() resolves ~/.local/share/opencode/auth.json and the usage-ledger dir
# from HOME, so this stage must never see the live home.
HOME="$tmp/home" python3 - "$root/bin/oll" <<'PY'
import contextlib, io, json, runpy, sys
mod = runpy.run_path(sys.argv[1])

class Response:
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self):
        return json.dumps({"choices": [{"message": {"content": "ok"}}],
                           "usage": {"prompt_tokens": 1, "completion_tokens": 1}}).encode()

seen = []
def fake_urlopen(req, **kwargs):
    seen.append(json.loads(req.data)["model"])
    return Response()

# runpy.run_path returns a COPY of the module globals: patching `mod` never reaches
# main()'s namespace, so patch the namespace main() actually resolves load_key from.
mod["main"].__globals__["load_key"] = lambda: "fixture-key"
mod["urllib"].request.urlopen = fake_urlopen
mod["main"].__globals__["go_dispatch_status"] = lambda model: "available"
def fake_go(args, prompt):
    assert prompt == "hello"
    seen.append(args.model)
    return 0
mod["main"].__globals__["go_answer"] = fake_go
for argv in (["oll", "hello"], ["oll", "hello", "--reasoning"]):
    sys.argv = argv
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        assert mod["main"]() == 0
assert seen == ["opencode-go/muse-ember-1.1", "deepseek-v4.1-flash:1214"], seen
PY
# Exercise oll -> occ -> opencode-compat across real processes. Only the
# provider is fake. A prompt larger than one Linux argv item must reach stdin
# intact without loading the caller's workspace config or enabling tools.
cat >"$tmp/opencode" <<'PY'
#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
if sys.argv[1] == "models":
    print("opencode-go/muse-ember-1.1")
elif sys.argv[1] == "--version":
    print("1.18.35")
else:
    config = Path(os.environ["OPENCODE_CONFIG"])
    # TMPDIR can be a symlink on macOS. Compare the physical directories.
    assert config.parent.resolve() == Path.cwd() == Path(os.environ["XDG_CONFIG_HOME"]).resolve()
    assert os.environ["OPENCODE_DISABLE_CLAUDE_CODE"] == os.environ["OPENCODE_DISABLE_PROJECT_CONFIG"] == "1"
    assert "OPENCODE_CONFIG_CONTENT" not in os.environ
    cfg = json.loads(config.read_text())
    agent = cfg["agent"][sys.argv[sys.argv.index("--agent") + 1]]
    assert agent["model"] == "opencode-go/muse-ember-1.1"
    assert agent["permission"] == {"*": "deny"} and agent["tools"] == {"*": False}
    assert agent["prompt"] == "system fixture" and agent["temperature"] == 0.4
    assert cfg["provider"]["opencode-go"]["models"]["muse-ember-1.1"]["limit"]["output"] == 1024
    assert sys.stdin.read() == "test volume\n\n--- INPUT ---\n" + "é" * 80000
    assert "test volume" not in " ".join(sys.argv)
    Path(os.environ["MARKER"]).write_text(str(config))
    os.execv(sys.executable, [sys.executable, os.environ["FAKE"], *sys.argv[1:]])
PY
chmod +x "$tmp/opencode"
python3 -c 'print("é"*80000, end="")' | HOME="$tmp/noauth" OPENCODE_BIN="$tmp/opencode" \
  OPENCODE_CONFIG_CONTENT='{"agent":{"other":{}}}' FAKE="$root/tests/occ/fake-opencode.py" \
  MARKER="$tmp/marker" DELEGATE_SCORECARD_POLICY="$tmp/no-cohort" \
  "$root/bin/oll" "test volume" --system "system fixture" --temperature 0.4 --max-tokens 1024 >"$tmp/volume" 2>"$tmp/usage"
grep -qF "[opencode-go/muse-ember-1.1 | in ? / out ? tok]" "$tmp/usage"
[ -s "$tmp/marker" ]
[ ! -e "$(cat "$tmp/marker")" ]
[ "$(tr -d '\r' <"$tmp/volume")" = $'FINAL_ONE\nFINAL_TWO' ]
[ "$("$root/bin/oll" --ollama-default)" = deepseek-v4.1-flash:1214 ]
if HOME="$tmp/noauth" "$root/bin/provider-ask" ollama --model opencode-go/muse-ember-1.1 hello </dev/null 2>"$tmp/wrong-provider"; then
  echo "explicit Ollama request crossed providers" >&2
  exit 1
fi
grep -q 'requires an Ollama model id' "$tmp/wrong-provider"
stage_end cli-model-selection

stage_begin catalog-k3-policy
python3 - "$root/bin/oll-sync" <<'PY'
import json, runpy, sys
mod = runpy.run_path(sys.argv[1])
assert mod["EXCLUDE"] == set()
assert mod["ctx_for"]("kimi-k3") == (1_000_000, 32768)
assert mod["ctx_for"]("library/kimi-k3:latest") == (1_000_000, 32768)

payload = {"data": [
    {"id": "glm-5.4"},
    {"id": "kimi-k3"},
    {"id": "library/kimi-k3:latest"},
]}
class Response:
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self): return json.dumps(payload).encode()
def fake_urlopen(*args, **kwargs): return Response()
mod["urllib"].request.urlopen = fake_urlopen

assert mod["live_models"]("fixture-key") == ["glm-5.4", "kimi-k3", "library/kimi-k3:latest"]
# Known-bad old policy: the same plain + namespaced K3 rows disappear. This is
# the negative fixture proving the acceptance check discriminates the bug.
mod["EXCLUDE"].add("kimi-k3")
assert mod["live_models"]("fixture-key") == ["glm-5.4"]
PY
stage_end catalog-k3-policy

# Legacy normal-worker models fail before auth/network and name the replacement.
stage_begin legacy-model-gate
while read -r legacy replacement; do
  set +e
  HOME="$tmp/home" "$root/bin/oll" short --model "$legacy" >"$tmp/legacy-out" 2>"$tmp/legacy-err"
  legacy_rc=$?
  set -e
  [ "$legacy_rc" -eq 2 ]
  grep -q "$replacement" "$tmp/legacy-err"
  grep -q -- '--allow-legacy-model' "$tmp/legacy-err"
  ! grep -q 'must-not-be-read' "$tmp/legacy-err"
done <<'EOF'
glm-4.7 deepseek-v4.1-flash:1214
glm-5 deepseek-v4.1-flash:1214
glm-5.1 deepseek-v4.1-flash:1214
glm-5.2 deepseek-v4.1-flash:1214
kimi-k2.5 deepseek-v4.1-flash:1214
kimi-k2.6 deepseek-v4.1-flash:1214
kimi-k2-thinking deepseek-v4.1-flash:1214
qwen3-coder-next deepseek-v4.1-flash:1214
qwen3-coder:480b deepseek-v4.1-flash:1214
qwen3-vl:235b deepseek-v4.1-flash:1214
EOF
stage_end legacy-model-gate

# The override and arbitrary specialty/future IDs pass the policy gate, then fail
# at the deliberately missing auth fixture without reaching a network call.
stage_begin missing-auth-offline
mkdir -p "$tmp/noauth"
for args in '--model glm-5.1 --allow-legacy-model' '--model future-frontier-model --allow-legacy-model'; do
  set +e
  HOME="$tmp/noauth" "$root/bin/oll" short $args >"$tmp/pass-out" 2>"$tmp/pass-err"
  pass_rc=$?
  set -e
  [ "$pass_rc" -ne 2 ]
  grep -q 'ERROR reading' "$tmp/pass-err"
done
stage_end missing-auth-offline

stage_begin companion-defaults
python3 - "$root/bin/oll-council" "$root/bin/warp-ollama" <<'PY'
import runpy, sys
council = runpy.run_path(sys.argv[1])
warp = runpy.run_path(sys.argv[2])
assert council["DEFAULT_MODELS"][:2] == ["deepseek-v4.1-flash", "glm-5.4"]
assert "glm-5.1" not in council["DEFAULT_MODELS"]
assert "kimi-k3" in council["DEFAULT_MODELS"]
assert warp["RECOMMENDED"] == ["deepseek-v4.1-flash:1214"]
PY
stage_end companion-defaults

stage_begin council-legacy-gate
set +e
HOME="$tmp/home" "$root/bin/oll-council" short --models kimi-k2.5 >"$tmp/council-legacy" 2>"$tmp/council-legacy-err"
council_legacy_rc=$?
set -e
[ "$council_legacy_rc" -eq 2 ]
grep -q 'deepseek-v4.1-flash:1214' "$tmp/council-legacy-err"
stage_end council-legacy-gate

stage_begin input-limit-gate
set +e
HOME="$tmp/home" OLL_MAX_ESTIMATED_INPUT_TOKENS=2 \
  "$root/bin/oll" abcdefghi --model fake >"$tmp/out" 2>"$tmp/err"
rc=$?
set -e
[ "$rc" -eq 2 ]
grep -q 'estimated input' "$tmp/err"
! grep -q 'must-not-be-read' "$tmp/err"
stage_end input-limit-gate

stage_begin oversize-override
set +e
HOME="$tmp/noauth" OLL_MAX_ESTIMATED_INPUT_TOKENS=2 \
  "$root/bin/oll" abcdefghi --model fake --allow-oversize >"$tmp/out2" 2>"$tmp/err2"
override_rc=$?
set -e
[ "$override_rc" -ne 2 ]
grep -q 'oversize override' "$tmp/err2"
stage_end oversize-override

stage_begin council-provider-gates
set +e
HOME="$tmp/home" OLL_MAX_ESTIMATED_INPUT_TOKENS=2 \
  "$root/bin/oll-council" abcdefghi --models fake >"$tmp/council" 2>"$tmp/council-err"
council_rc=$?
HOME="$tmp/noauth" OLL_MAX_ESTIMATED_INPUT_TOKENS=2 \
  "$root/bin/oll-council" abcdefghi --models fake --allow-oversize >"$tmp/council2" 2>"$tmp/council-err2"
council_override_rc=$?
HOME="$tmp/home" OLL_MAX_ESTIMATED_INPUT_TOKENS=2 \
  "$root/bin/provider-ask" ollama abcdefghi >"$tmp/provider" 2>"$tmp/provider-err"
provider_rc=$?
HOME="$tmp/noauth" OLL_MAX_ESTIMATED_INPUT_TOKENS=2 OLL_ALLOW_OVERSIZE=1 \
  "$root/bin/provider-ask" ollama abcdefghi >"$tmp/provider2" 2>"$tmp/provider-err2"
provider_override_rc=$?
set -e

[ "$council_rc" -eq 2 ]
[ "$council_override_rc" -ne 2 ]
[ "$provider_rc" -eq 2 ]
[ "$provider_override_rc" -ne 2 ]
grep -q 'estimated input' "$tmp/council-err"
grep -q 'estimated input' "$tmp/provider-err"
grep -q 'oversize override' "$tmp/council-err2"
grep -q 'oversize override' "$tmp/provider-err2"
stage_end council-provider-gates

# provider-ask must degrade gracefully (reach oll's gate, never 127) even when
# no timeout binary is reachable on PATH — macOS has no /usr/bin/timeout, and
# launchd/sandboxed environments don't see /opt/homebrew/bin.
stage_begin minimal-path-provider
set +e
HOME="$tmp/home" PATH="/usr/bin:/bin" OLL_MAX_ESTIMATED_INPUT_TOKENS=2 \
  "$root/bin/provider-ask" ollama abcdefghi >"$tmp/notimeout" 2>"$tmp/notimeout-err"
notimeout_rc=$?
set -e
[ "$notimeout_rc" -eq 2 ]
grep -q 'estimated input' "$tmp/notimeout-err"
stage_end minimal-path-provider

# Suspended providers must not remain callable or in fan-out defaults.
stage_begin suspended-provider
set +e
HOME="$tmp/home" "$root/bin/provider-ask" gemini test >"$tmp/gemini" 2>"$tmp/gemini-err"
gemini_rc=$?
set -e
[ "$gemini_rc" -eq 1 ]
grep -q "unknown provider 'gemini'" "$tmp/gemini-err"
! grep -Eq '^PROVIDERS=.*gemini' "$root/bin/multi-council"
! grep -Eq '^PROVIDERS=.*gemini' "$root/bin/cross-review"
stage_end suspended-provider
