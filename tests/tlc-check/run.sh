#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FIX="$ROOT/tests/tlc-check"
TOOL="$ROOT/bin/tlc-check"
. "$ROOT/tests/lib/precondition.sh"

fail() { printf 'tlc-check contract: FAIL: %s\n' "$*" >&2; exit 1; }
[ -x "$TOOL" ] || fail 'bin/tlc-check is missing or not executable'
TMP="$(cd "$(mktemp -d)" && pwd -P)" || exit 2
trap 'rm -rf -- "$TMP"' EXIT
mkdir "$TMP/working dir" "$TMP/scratch" "$TMP/cache"
cd "$TMP/working dir"
export TMPDIR="$TMP/scratch"
cp "$FIX/"*.tla "$FIX/Counter.cfg" .
cp Counter.cfg Syntax.cfg
printf 'INIT Init\nNEXT Next\nCONSTANT Cycle = FALSE\nINVARIANT Bounded\nCHECK_DEADLOCK FALSE\n' > End.cfg
printf 'INIT Init NEXT Next CONSTANT Cycle = TRUE INVARIANTS (* rule *) Bounded Small\n' > 'broken model'
printf 'INIT Init\nNEXT Next\nCONSTANT Cycle = TRUE\nINVARIANT InitialFailure\n' > Initial.cfg
printf 'INIT Init\nNEXT Next\nCONSTANT Cycle = TRUE\nPROPERTIES\nAlwaysSmall (* INVARIANT AlwaysSmall *)\n' > SafetyProperty.cfg
printf 'SPECIFICATION Spec\nCONSTANT Cycle = TRUE\nPROPERTY EventuallyDone\n' > Temporal.cfg

run() {
  local want="$1" status="$2" rc=0
  shift 2
  "$TOOL" "$@" --json > "$TMP/result" || rc=$?
  [ "$rc" = "$want" ] || fail "wanted exit $want, got $rc for $*: $(cat "$TMP/result")"
  python3 - "$TMP/result" "$status" <<'PY'
import json, sys
with open(sys.argv[1]) as result:
    data = json.load(result)
assert set(data) == {"status", "rule", "trace", "states", "message", "shortest"}, data
assert data["status"] == sys.argv[2], data
assert isinstance(data["states"], int) and data["states"] >= 0, data
assert isinstance(data["trace"], list) and isinstance(data["shortest"], bool), data
assert isinstance(data["message"], str) and data["message"], data
PY
}

# These checks run even on hosts without Java or a JAR.
run 2 error
run 2 error Missing.tla
run 2 error Counter.tla --timeout nan
printf 'not a JAR\n' > wrong.jar
JAVA="$TMP/missing-java" TLA2TOOLS="$TMP/missing-jar" run 3 unavailable Counter.tla --jar wrong.jar
python3 - "$TMP/result" <<'PY'
import json, sys
with open(sys.argv[1]) as result:
    assert "SHA-256 mismatch" in json.load(result)["message"]
PY
version="$(python3 -c 'import json, sys; print(json.load(sys.stdin)["version"])' < "$ROOT/deploy/tlc.lock")"
mkdir -p "$TMP/system/$version"
cp wrong.jar "$TMP/system/$version/tla2tools.jar"
TLA2TOOLS= XDG_CACHE_HOME="$TMP/cache" TLC_CHECK_TEST_SYSTEM_DIR="$TMP/system" \
  run 3 unavailable Counter.tla
python3 - "$TMP/result" <<'PY'
import json, sys
with open(sys.argv[1]) as result:
    assert "SHA-256 mismatch" in json.load(result)["message"]
PY
mkdir -p "$TMP/install/bin" "$TMP/install/deploy"
cp -p "$TOOL" "$TMP/install/bin/tlc-check"
printf '{"version":"v1.7.4"}\n' > "$TMP/install/deploy/tlc.lock"
(TOOL="$TMP/install/bin/tlc-check"; run 3 unavailable Counter.tla --jar wrong.jar)
python3 - "$TMP/result" <<'PY'
import json, sys
with open(sys.argv[1]) as result:
    assert "Invalid TLC lock" in json.load(result)["message"]
PY

# Probe Java with the same selection and loader environment as the real run.
unset JAVA_TOOL_OPTIONS JDK_JAVA_OPTIONS _JAVA_OPTIONS TLC_CHECK_TEST_SYSTEM_DIR TLC_CHECK_TEST_JAVA_ROOT
java_rc=0
real_java="$(python3 - "$TOOL" 2> "$TMP/java-version" <<'PY'
import runpy, sys

tool = runpy.run_path(sys.argv[1])
try:
    java, _ = tool["java_launch"]()
except tool["Unavailable"]:
    sys.exit(77)
print(java)
PY
)" || java_rc=$?
if [ "$java_rc" = "$HARNESS_SKIP_EXIT" ]; then
  harness_need_cmd "$TMP/missing-java" 'working Java runtime'
fi
[ "$java_rc" = 0 ] || fail "Java precondition failed: $(cat "$TMP/java-version")"

# Check for pinned bytes independently of the CLI result, so a regression cannot skip TLC.
jar_rc=0
jar="$(python3 - "$TOOL" "${TLA2TOOLS:-}" <<'PY'
import hashlib, json, runpy, sys
from pathlib import Path

path = Path(sys.argv[1])
lock = json.loads((path.parent.parent / "deploy/tlc.lock").read_text())
tool = runpy.run_path(str(path))
system = tool["system_jar"](lock["version"])
candidates = [tool["cache_jar"](lock["version"]), system]
if sys.argv[2]:
    candidates.insert(0, Path(sys.argv[2]).expanduser())
for candidate in candidates:
    if candidate.is_file() and hashlib.sha256(candidate.read_bytes()).hexdigest() == lock["sha256"]:
        # Let the CLI find the system JAR on its own with the empty test cache.
        if candidate != system:
            print(candidate.resolve())
        sys.exit(0)
sys.exit(77)
PY
)" || jar_rc=$?
if [ "$jar_rc" = "$HARNESS_SKIP_EXIT" ]; then
  harness_need_cmd "$TMP/missing-jar" 'pinned tla2tools.jar (run tlc-check --install)'
fi
[ "$jar_rc" = 0 ] || fail "JAR precondition failed with exit $jar_rc"
export TLA2TOOLS="$jar" XDG_CACHE_HOME="$TMP/cache"

# Keep fallback lookup inside the fixture and point at the real JDK launcher,
# so the tool can derive its lib directory inside the /proc-free sandbox.
java_root="$TMP/java-root"
placeholder="$TMP/path/bin/java"
brew_java="$java_root/opt/homebrew/opt/openjdk@21/bin/java"
older_java="$java_root/usr/local/opt/openjdk@9/bin/java"
mkdir -p "$(dirname "$placeholder")" "$(dirname "$brew_java")" "$(dirname "$older_java")"
printf '#!/bin/sh\nprintf "Unable to locate a Java Runtime\\n" >&2\nexit 1\n' > "$placeholder"
chmod +x "$placeholder"
ln -s "$real_java" "$brew_java"
ln -s "$placeholder" "$older_java"
(
  unset JAVA
  export PATH="${placeholder%/*}:$PATH" TLC_CHECK_TEST_JAVA_ROOT="$java_root"
  failed=0
  (run 0 ok Counter.tla) || failed=1
  (JAVA="$placeholder" run 3 unavailable Counter.tla) || failed=1
  ln -sf "$placeholder" "$brew_java"
  (run 3 unavailable Counter.tla &&
    python3 - "$TMP/result" "$placeholder" "$brew_java" "$older_java" <<'PY'
import json, sys
with open(sys.argv[1]) as result:
    message = json.load(result)["message"]
positions = [message.find(path) for path in sys.argv[2:]]
assert positions[0] >= 0 and positions[0] < positions[1] < positions[2], message
PY
  ) || failed=1
  exit "$failed"
)

run 0 ok Counter.tla
run 2 error Syntax.tla
run 2 error Counter.tla --timeout 0.001
run 0 ok Counter.tla --config End.cfg
run 1 violation Counter.tla --config End.cfg --deadlock
cp "$TMP/result" "$TMP/deadlock"
run 1 violation Counter.tla --config 'broken model'
cp "$TMP/result" "$TMP/broken"
run 1 violation Counter.tla --config Initial.cfg
cp "$TMP/result" "$TMP/initial"
run 1 violation Counter.tla --config SafetyProperty.cfg
cp "$TMP/result" "$TMP/safety-property"
run 1 violation Counter.tla --config Temporal.cfg
python3 - "$TMP" <<'PY'
import json, sys
from pathlib import Path

def load(name):
    return json.loads((Path(sys.argv[1]) / name).read_text())

def path(data):
    return [step["action"] for step in data["trace"]]

broken = load("broken")
assert broken["rule"] == "Small" and broken["shortest"] is True, broken
assert path(broken) == ["Init", "Inc", "Inc"], broken
assert broken["trace"][-1]["state"] == {"x": "2", "label": '"counter"'}, broken
initial = load("initial")
assert initial["rule"] == "InitialFailure" and initial["shortest"] is True, initial
assert path(initial) == ["Init"] and initial["trace"][0]["state"]["x"] == "0", initial
deadlock = load("deadlock")
assert deadlock["rule"] == "Deadlock" and deadlock["shortest"] is False, deadlock
assert path(deadlock) == ["Init", "Inc", "Inc"], deadlock
safe_property = load("safety-property")
assert safe_property["rule"] is None and safe_property["shortest"] is False, safe_property
assert path(safe_property) == path(broken) and "witness" in safe_property["message"], safe_property
temporal = load("result")
assert temporal["rule"] is None and temporal["shortest"] is False, temporal
assert path(temporal)[0] == "Init" and "Reset" in path(temporal), temporal
assert "not name" in temporal["message"] and "witness" in temporal["message"], temporal
PY
unexpected="$(find . -mindepth 1 ! -name '*.tla' ! -name '*.cfg' ! -name 'broken model' ! -name 'wrong.jar' -print)"
[ -z "$unexpected" ] || fail "files left beside the spec: $unexpected"
[ -z "$(ls -A "$TMPDIR")" ] || fail 'scratch files left after TLC'
printf 'tlc-check contract: PASS (real TLC, including invariant, temporal witness and deadlock)\n'
