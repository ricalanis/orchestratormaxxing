#!/usr/bin/env bash
# Contract: bin/model-priors tells "this pin is dead / superseded" from "this is
# an agent name" and "I could not measure" from "all clear" — offline, LLM-free.
#
# Why: the harness hardcoded gpt-5.6-luna after gpt-6-luna shipped, defaulted
# provider-ask to gpt-5.5, and pinned a retired qwen3.5:397b. Nothing compared
# pins with the providers' own lists. The two failure modes a checker like this
# can have are (a) false green (silent when sources are missing/stale) and
# (b) false red on agent names like kimi-k3-coder; both are pinned below.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TOOL="$ROOT/bin/model-priors"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
fail() { echo "model-priors contract FAIL: $*" >&2; exit 1; }

python3 - "$TOOL" <<'PY'
import runpy, sys
m = runpy.run_path(sys.argv[1]); p = m["parse_id"]
assert p("gpt-6.1-sol") == ("gpt-sol", (6, 1), ""), p("gpt-6.1-sol")
assert p("deepseek-v4.1-flash:1017") == ("deepseek-flash", (4, 1), "1017")
assert p("kimi-k2.7-code") == ("kimi-code", (2, 7), "")
assert p("ollama-cloud/glm-5.3") == ("glm", (5, 3), "")
assert p("gpt-oss:120b") is None and p("kimi-coder") is None
fams = m["families"]({"gpt-6-luna", "gpt-5.6-luna", "gpt-6.1-sol", "deepseek-v4-pro:0813"})
live = {"gpt-6-luna", "gpt-5.6-luna", "gpt-6.1-sol", "deepseek-v4-pro:0813"}
c = m["classify"]
assert c("gpt-5.6-luna", live, fams)["kind"] == "superseded"          # live but a newer sibling exists
assert c("gpt-6-luna", live, fams) is None                             # newest: fine
assert c("deepseek-v4-pro", live, fams)["to"] == "deepseek-v4-pro:0813"  # bare name of a tagged id
assert c("kimi-k3-coder", live, fams) is None                          # agent name, no live family
assert c("gpt-5.5", live, fams, flagship="gpt-6.1-sol")["kind"] == "retired"
assert c("qwen3.5:397b", live, fams, {"qwen3.5:397b": "x"})["to"] == "x"
PY

# End to end against a throwaway git repo with stub provider caches.
export HOME="$TMP/home"; mkdir -p "$HOME/.codex"
now="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
cat > "$HOME/.codex/models_cache.json" <<J
{"fetched_at":"$now","models":[{"slug":"gpt-6.1-sol","visibility":"list","priority":1},
 {"slug":"gpt-6-luna","visibility":"list","priority":2},{"slug":"gpt-5.6-luna","visibility":"list","priority":3}]}
J
cat > "$TMP/catalog.json" <<J
{"fetched_at":"$now","live_ids":["glm-5.4","glm-5.2","deepseek-v4.1-flash:1214"],"models":{}}
J
cat > "$TMP/priors.json" <<J
{"anthropic":{"latest":{"opus":"5.5"},"verified_at":"$(date -u +%Y-%m-%d)"}}
J
export OLL_MODEL_CATALOG="$TMP/catalog.json" MODEL_PRIORS_FILE="$TMP/priors.json"
R="$TMP/repo"; mkdir -p "$R/.claude/commands"; git -C "$R" init -q
cat > "$R/.claude/commands/x.md" <<M
use gpt-5.6-luna and glm-5.2 on agent kimi-k3-coder, see Opus 4.8
history: gpt-5.6-luna replaced it  priors-ignore
M
mkdir -p "$R/skills/sample/references" "$R/orchestrator/skills/sample"
echo 'use gpt-5.6-luna' > "$R/skills/sample/references/adversarial.md"
echo 'use glm-5.2' > "$R/orchestrator/skills/sample/SKILL.md"
git -C "$R" add -A
out="$(python3 "$TOOL" check --root "$R" 2>&1)" && rc=0 || rc=$?
[ "$rc" -eq 1 ] || fail "C1 drift must exit 1, got $rc: $out"
for want in "superseded .claude/commands/x.md:1  gpt-5.6-luna -> gpt-6-luna" \
            "retired    .claude/commands/x.md:1  glm-5.2 -> deepseek-v4.1-flash:1214" \
            "stale-text .claude/commands/x.md:1  Opus 4.8"; do
  grep -qF "$want" <<<"$out" || fail "C2 missing row '$want' in: $out"
done
grep -q "kimi-k3-coder" <<<"$out" && fail "C3 agent name reported as a model"
grep -q ":2 " <<<"$out" && fail "C4 priors-ignore line was scanned"

grep -qF 'skills/sample/references/adversarial.md:1' <<<"$out" || fail 'missed skill reference'
grep -qF 'orchestrator/skills/sample/SKILL.md:1' <<<"$out" || fail 'missed orchestrator skill'
echo 'use gpt-6-luna' > "$R/skills/sample/references/adversarial.md"
echo 'use glm-5.4' > "$R/orchestrator/skills/sample/SKILL.md"
printf 'use gpt-6-luna and glm-5.4\n' > "$R/.claude/commands/x.md"
out="$(python3 "$TOOL" check --root "$R" 2>&1)" && rc=0 || rc=$?
[ "$rc" -eq 0 ] || fail "C5 clean repo must exit 0, got $rc: $out"

# C6: silence != clean. A stale source with ZERO findings must not read as current.
python3 -c "import re,sys;p=sys.argv[1];s=open(p).read();open(p,\"w\").write(re.sub(r\"\\\"fetched_at\\\":\\\"[^\\\"]*\\\"\",\"\\\"fetched_at\\\":\\\"2020-01-01T00:00:00Z\\\"\",s))" "$TMP/catalog.json"
out="$(python3 "$TOOL" check --root "$R" 2>&1)" && rc=0 || rc=$?
[ "$rc" -eq 2 ] || fail "C6 stale catalog must exit 2, got $rc: $out"
grep -q "unmeasured" <<<"$out" || fail "C6 stale source not named"

# C7: a missing provider source is unmeasured, never skipped silently.
rm "$HOME/.codex/models_cache.json"
out="$(python3 "$TOOL" check --root "$R" 2>&1)" && rc=0 || rc=$?
[ "$rc" -ne 0 ] || fail "C7 missing codex cache read as clean: $out"

# C9: `show` highlights NEW unpinned families first with the vendor's own words,
# hides small low-usage models by default, and never lists a pinned family as a candidate.
cat > "$TMP/catalog2.json" <<J
{"fetched_at":"$now","live_ids":["deepseek-v4.1-flash:1214","mimo-v2.6-pro","old-fam-9-pro","tiny-3-mini"],
 "models":{"deepseek-v4.1-flash:1214":{"usage_rank":1,"usage_label":"Medium Usage","context":1000000,"vision":true,"blurb":"PINNED-BLURB"},
  "mimo-v2.6-pro":{"usage_rank":2,"usage_label":"High Usage","context":1000000,"vision":true,"blurb":"Xiaomi flagship omnimodal","first_seen":"2026-10-31"},
  "old-fam-9-pro":{"usage_rank":2,"usage_label":"High Usage","context":256000,"vision":false,"blurb":"OLD-BLURB"},
  "tiny-3-mini":{"usage_rank":0,"usage_label":"Low Usage","context":64000,"vision":false,"blurb":"TINY-BLURB"}}}
J
out="$(OLL_MODEL_CATALOG="$TMP/catalog2.json" python3 "$TOOL" show 2>&1)"
grep -q "mimo-v2.6-pro .*high/1M/img *NEW Xiaomi flagship omnimodal" <<<"$out" || fail "C9 NEW candidate row wrong: $out"
mimo_at="$(grep -n 'mimo-v2.6-pro' <<<"$out" | head -1 | cut -d: -f1)"; old_at="$(grep -n 'old-fam-9-pro' <<<"$out" | head -1 | cut -d: -f1)"
[ "$mimo_at" -lt "$old_at" ] || fail "C9 NEW family must sort before an older one: $out"
grep -q "PINNED-BLURB" <<<"$out" && fail "C9 pinned family listed as a candidate"
grep -q "TINY-BLURB" <<<"$out" && fail "C9 low-usage small model shown without --all"
out="$(OLL_MODEL_CATALOG="$TMP/catalog2.json" python3 "$TOOL" show --all 2>&1)"
grep -q "TINY-BLURB" <<<"$out" || fail "C9 --all must reveal low-usage models"

# C8 (real path, Tier 1c): the shipped repo, with the machine's real caches, has no pin drift.
export HOME="$(getent passwd "$(id -u)" | cut -d: -f6)"; unset OLL_MODEL_CATALOG MODEL_PRIORS_FILE
out="$(python3 "$TOOL" check --root "$ROOT" 2>&1)" && rc=0 || rc=$?
[ "$rc" -ne 1 ] || fail "C8 shipped repo pins have drifted: $out"
echo "model-priors contract: 9/9 ok"
