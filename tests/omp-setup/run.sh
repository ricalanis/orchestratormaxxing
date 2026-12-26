#!/usr/bin/env bash
# Contract for bin/omp-setup (the oh-my-pi host configurer). Hermetic: a temp HOME,
# a sentinel key in a temp auth store, the REAL omp binary for config get/set (it is
# the boundary omp-setup crosses — Tier 1c) and the REAL `oll --route-profile`
# (the single routing matrix). No network, no model call.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
. "$ROOT/tests/lib/precondition.sh"
harness_need_cmd omp "omp-setup: omp (oh-my-pi)"
OMP_REAL="$(command -v omp)"
SETUP="$ROOT/bin/omp-setup"
T="$(mktemp -d "${TMPDIR:-/tmp}/omp-setup.XXXXXX")"
trap 'rm -rf "$T"' EXIT
fail() { printf 'omp-setup contract: %s\n' "$*" >&2; exit 1; }
SENTINEL="SENTINEL-OLLAMA-KEY-$$-do-not-leak"

H="$T/home"; mkdir -p "$H/.omp/agent"
printf '{"ollama-cloud": {"type": "api", "key": "%s"}}\n' "$SENTINEL" > "$T/auth.json"
run() {  # run omp-setup against the temp HOME with the real omp
  HOME="$H" OMP_BIN="$OMP_REAL" OMP_SETUP_AUTH_JSON="$T/auth.json" \
    OMP_SETUP_KEY_BIN="$SETUP" "$SETUP" "$@"
}
roles_json() { HOME="$H" "$OMP_REAL" config get modelRoles --json | python3 -c 'import json,sys;print(json.dumps(json.load(sys.stdin)["value"],sort_keys=True))'; }
oll_model() { "$ROOT/bin/oll" --route-profile "$1" | cut -f3; }

# S1: fresh apply — models.yml points at `!<omp-setup> key`, harness roles equal the
# oll matrix, standard roles are seeded from it, and the key never lands in a file.
run apply > "$T/s1.out" || fail "S1 apply exited $?"
grep -m1 '' "$H/.omp/agent/models.yml" | grep '^# managed-by: orchestratormaxxing omp-setup' >/dev/null || fail "S1 marker missing"
python3 - "$H/.omp/agent/models.yml" "$SETUP" <<'PY' || fail "S1 models.yml apiKey wrong"
import json, sys
body = "\n".join(l for l in open(sys.argv[1]) if not l.lstrip().startswith("#"))
assert json.loads(body)["providers"]["ollama-cloud"]["apiKey"] == f"!{sys.argv[2]} key"
PY
python3 - "$(roles_json)" "$(oll_model volume)" "$(oll_model reasoning)" "$(oll_model bounded-code)" \
  "$(oll_model long-horizon)" "$(oll_model long-context)" "$(oll_model general)" <<'PY' || fail "S1 roles do not mirror oll"
import json, sys
roles = json.loads(sys.argv[1]); v, r, b, lh, lc, g = (m if "/" in m else "ollama-cloud/" + m for m in sys.argv[2:])
want = {"volume": v, "reasoning": r, "bounded-code": b, "long-horizon": lh, "long-context": lc,
        "general": g, "default": v, "smol": v, "slow": r, "task": v, "commit": v}
assert roles == want, (roles, want)
assert v == g == "opencode-go/muse-ember-1.1"
assert r == b == lc == lh == "ollama-cloud/deepseek-v4.1-flash:1214"
PY
! grep -rqF "$SENTINEL" "$H" || fail "S1 key literal was written under HOME"
! grep -qF "$SENTINEL" "$T/s1.out" || fail "S1 key echoed by apply"

# Upgrade through the real omp writer. Old plan keys must disappear on readback.
HOME="$H" "$OMP_REAL" config set modelRoles '{"plan":"ollama-cloud/kimi-k3","planning":"ollama-cloud/kimi-k3.1-pro","slow":"ollama-cloud/glm-5.3","default":"ollama-cloud/deepseek-v4.1-flash","task":"ollama-cloud/deepseek-v4.1-flash:1214","custom":"test/custom"}' >/dev/null
run apply >/dev/null || fail "S1 upgrade"
python3 - "$(roles_json)" <<'PY'
import json, sys
roles = json.loads(sys.argv[1])
assert not {"plan", "planning"} & roles.keys(), roles
assert roles["custom"] == "test/custom"
assert roles["default"] == roles["task"] == "opencode-go/muse-ember-1.1"
assert roles["slow"] == "ollama-cloud/deepseek-v4.1-flash:1214"
PY

# S2: idempotent — check is clean, a second apply is a byte-identical no-op.
run --check > /dev/null || fail "S2 --check after apply is not clean"
cp "$H/.omp/agent/models.yml" "$T/models.before"; cp "$H/.omp/agent/config.yml" "$T/config.before"
run apply > "$T/s2.out"; grep 'up to date' "$T/s2.out" >/dev/null || fail "S2 second apply was not a no-op"
cmp -s "$T/models.before" "$H/.omp/agent/models.yml" || fail "S2 models.yml rewritten"
cmp -s "$T/config.before" "$H/.omp/agent/config.yml" || fail "S2 config.yml rewritten"

# S3: an OWNED harness role that drifts is reported (exit 1, named) and repaired.
HOME="$H" "$OMP_REAL" config set modelRoles "$(python3 -c 'import json,sys;d=json.loads(sys.argv[1]);d["reasoning"]="ollama-cloud/gpt-oss:20b";print(json.dumps(d))' "$(roles_json)")" >/dev/null
set +e; run --check > "$T/s3.out"; rc=$?; set -e
[ "$rc" -eq 1 ] || fail "S3 drift exit $rc (want 1)"
grep -q 'modelRoles.reasoning' "$T/s3.out" || fail "S3 drift not named"
run apply >/dev/null && run --check >/dev/null || fail "S3 apply did not repair drift"

# S4: a SEEDED standard role the operator re-picks is theirs: no drift, apply keeps it.
HOME="$H" "$OMP_REAL" config set modelRoles "$(python3 -c 'import json,sys;d=json.loads(sys.argv[1]);d["default"]="ollama-cloud/kimi-k3";print(json.dumps(d))' "$(roles_json)")" >/dev/null
run --check >/dev/null || fail "S4 operator's default pick reported as drift"
run apply >/dev/null
[ "$(python3 -c 'import json,sys;print(json.loads(sys.argv[1])["default"])' "$(roles_json)")" = "ollama-cloud/kimi-k3" ] \
  || fail "S4 apply overwrote the operator's default"

# S5: `key` prints only into a pipe; a TTY is refused (exit 3) without the key;
# a missing key is exit 2.
[ "$(run key)" = "$SENTINEL" ] || fail "S5 key not printed into a pipe"
python3 - "$SETUP" "$T/auth.json" "$SENTINEL" <<'PY' || fail "S5 TTY not refused"
import os, pty, subprocess, sys
setup, auth, sentinel = sys.argv[1:]
master, slave = pty.openpty()
env = dict(os.environ, OMP_SETUP_AUTH_JSON=auth)
env.pop("OMP_SETUP_ALLOW_TTY", None)
p = subprocess.run([setup, "key"], stdout=slave, stderr=subprocess.PIPE, env=env, timeout=30)
os.close(slave)
out = b""
try:
    while True:
        chunk = os.read(master, 4096)
        if not chunk:
            break
        out += chunk
except OSError:
    pass
assert p.returncode == 3, p.returncode
assert sentinel.encode() not in out + p.stderr
PY
set +e; HOME="$H" OMP_SETUP_AUTH_JSON="$T/missing.json" "$SETUP" key >/dev/null 2>&1; rc=$?; set -e
[ "$rc" -eq 2 ] || fail "S5 missing key exit $rc (want 2)"

# S6: a literal apiKey the operator put in models.yml is a credential decision:
# refuse (exit 3), never overwrite, never echo it.
H6="$T/h6"; mkdir -p "$H6/.omp/agent"
printf '{"providers": {"ollama-cloud": {"apiKey": "LITERAL-%s"}}}\n' "$SENTINEL" > "$H6/.omp/agent/models.yml"
cp "$H6/.omp/agent/models.yml" "$T/m6"
set +e; HOME="$H6" OMP_BIN="$OMP_REAL" OMP_SETUP_AUTH_JSON="$T/auth.json" "$SETUP" apply >"$T/s6.out" 2>&1; rc=$?; set -e
[ "$rc" -eq 3 ] || fail "S6 literal key exit $rc (want 3)"
cmp -s "$T/m6" "$H6/.omp/agent/models.yml" || fail "S6 file touched"
! grep -qF "$SENTINEL" "$T/s6.out" || fail "S6 literal key echoed"

# S7: block YAML carrying the operator's comments is never rewritten (exit 2).
H7="$T/h7"; mkdir -p "$H7/.omp/agent"
printf '# my notes\nproviders:\n  other:\n    baseUrl: http://127.0.0.1:9/v1\n' > "$H7/.omp/agent/models.yml"
cp "$H7/.omp/agent/models.yml" "$T/m7"
set +e; HOME="$H7" OMP_BIN="$OMP_REAL" OMP_SETUP_AUTH_JSON="$T/auth.json" "$SETUP" apply >/dev/null 2>&1; rc=$?; set -e
[ "$rc" -eq 2 ] || fail "S7 commented YAML exit $rc (want 2)"
cmp -s "$T/m7" "$H7/.omp/agent/models.yml" || fail "S7 commented YAML touched"

# S8: the operator's other providers survive an apply.
H8="$T/h8"; mkdir -p "$H8/.omp/agent"
printf '{"providers": {"other": {"baseUrl": "http://127.0.0.1:9/v1", "api": "openai-completions"}}}\n' > "$H8/.omp/agent/models.yml"
HOME="$H8" OMP_BIN="$OMP_REAL" OMP_SETUP_AUTH_JSON="$T/auth.json" OMP_SETUP_KEY_BIN="$SETUP" "$SETUP" apply >/dev/null || fail "S8 apply failed"
python3 - "$H8/.omp/agent/models.yml" <<'PY' || fail "S8 other provider lost"
import json, sys
body = "\n".join(l for l in open(sys.argv[1]) if not l.lstrip().startswith("#"))
p = json.loads(body)["providers"]
assert p["other"] == {"baseUrl": "http://127.0.0.1:9/v1", "api": "openai-completions"}, p
assert p["ollama-cloud"]["apiKey"].endswith(" key"), p
PY

# S9: no omp anywhere (no binary on PATH, no ~/.omp/agent) → silent exit 0, no footprint.
H9="$T/h9"; mkdir -p "$H9"
env -i HOME="$H9" PATH="/usr/bin:/bin" "$SETUP" apply > "$T/s9.out" 2>&1 || fail "S9 absent omp exit nonzero"
[ ! -e "$H9/.omp" ] || fail "S9 created ~/.omp on an omp-less machine"
[ ! -s "$T/s9.out" ] || fail "S9 absent omp was not silent"
env -i HOME="$H9" PATH="/usr/bin:/bin" "$SETUP" --check >/dev/null 2>&1 || fail "S9 absent --check nonzero"

# S10: mcp-set upserts one owned server, keeps the others, is idempotent, and
# refuses an unparseable mcp.json without touching it.
printf '{"mcpServers": {"mine": {"command": "true"}}}\n' > "$H/.omp/agent/mcp.json"
run mcp-set open-design '{"command": "opendesign", "args": ["mcp"]}' >/dev/null || fail "S10 mcp-set failed"
python3 - "$H/.omp/agent/mcp.json" <<'PY' || fail "S10 mcp.json wrong"
import json, sys
s = json.load(open(sys.argv[1]))["mcpServers"]
assert s == {"mine": {"command": "true"}, "open-design": {"command": "opendesign", "args": ["mcp"]}}, s
PY
run mcp-set open-design '{"command": "opendesign", "args": ["mcp"]}' > "$T/s10.out"; grep 'up to date' "$T/s10.out" >/dev/null || fail "S10 not idempotent"
printf '{not json' > "$H/.omp/agent/mcp.json"; cp "$H/.omp/agent/mcp.json" "$T/mcp.bad"
set +e; run mcp-set x '{"command": "true"}' >/dev/null 2>&1; rc=$?; set -e
[ "$rc" -eq 2 ] || fail "S10 bad mcp.json exit $rc (want 2)"
cmp -s "$T/mcp.bad" "$H/.omp/agent/mcp.json" || fail "S10 bad mcp.json touched"

# S11: install without --confirm refuses (exit 3) before any download or write.
H11="$T/h11"; mkdir -p "$H11"
set +e; env -i HOME="$H11" PATH="/usr/bin:/bin" OMP_SETUP_LOCK="$ROOT/deploy/omp.lock" "$SETUP" install >/dev/null 2>&1; rc=$?; set -e
[ "$rc" -eq 3 ] || fail "S11 unconfirmed install exit $rc (want 3)"
[ ! -e "$H11/.local/bin/omp" ] && [ -z "$(ls -A "$H11/.local/bin" 2>/dev/null)" ] || fail "S11 unconfirmed install wrote files"

# S12: the lock pins every supported platform with a well-formed sha256.
python3 - "$ROOT/deploy/omp.lock" <<'PY' || fail "S12 lock malformed"
import json, re, sys
d = json.load(open(sys.argv[1]))
assert re.fullmatch(r"\d+\.\d+\.\d+", d["version"])
for t in ("linux-x86_64", "linux-arm64", "macos-arm64", "macos-x86_64"):
    assert re.fullmatch(r"[0-9a-f]{64}", d["sha256"][t]), t
PY

printf 'omp-setup contract: 12/12 PASS\n'
