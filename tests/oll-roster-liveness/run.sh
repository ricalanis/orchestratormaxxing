#!/usr/bin/env bash
# Contract: a pinned worker model the provider retired must not leave
# harness-verify green (lq-eac5ad89).
#
# On 2026-09-25 qwen3.5:397b and deepseek-v4-flash:0731 both started answering
# HTTP 410 while harness-verify reported 0 errors: the usage-ceiling gate reads
# catalog['models'] — which keeps a retired id's published facts and never
# covered the fanout pool — so nothing compared the pinned roster in bin/oll
# against the catalog's live_ids. Offline by design: fixture catalogs only.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

python3 - "$ROOT" <<'PY'
import os
import runpy
import sys

root = sys.argv[1]
oll_path = os.path.join(root, "bin", "oll")
oll = {"__name__": "_oll_policy_probe", "__file__": oll_path}
exec(compile(open(oll_path).read(), oll_path, "exec"), oll)
hv = runpy.run_path(os.path.join(root, "bin", "harness-verify"))

for name in ("pinned_models", "retired_pinned_models"):
    assert name in oll, f"C0 FAIL: bin/oll exposes no {name}"
assert "roster_liveness_findings" in hv, "C0 FAIL: harness-verify exposes no roster_liveness_findings"
retired, findings = oll["retired_pinned_models"], hv["roster_liveness_findings"]

pins = oll["pinned_models"]()
everything = sorted(model for model in pins if "/" not in model)

# ---- C1: the roster is the WHOLE roster, not just the ceiling-gated roles ----
# The fanout pool was invisible to the usage gate; its absence here is the bug.
for m in oll["NORMAL_WORKER_MODELS"]:
    assert "fanout-pool" in pins.get(m, []), f"C1 FAIL: pool model {m} not pinned: {pins.get(m)}"
for role, row in oll["STATEFUL_ROUTES"].items():
    assert role in pins.get(row["model"], []), f"C1 FAIL: route {role} not pinned"
assert "default" in pins[oll["DEFAULT_MODEL"]], "C1 FAIL: DEFAULT_MODEL not pinned"
assert "reasoning-default" in pins[oll["REASONING_MODEL"]], "C1 FAIL: REASONING_MODEL not pinned"

# ---- C2: all live -> nothing retired, and no finding -------------------------
cat = {"live_ids": everything + ["unrelated"], "models": {}}
assert retired(cat) == [], f"C2 FAIL: {retired(cat)!r}"
assert findings(oll, cat) == [], f"C2 FAIL: {findings(oll, cat)!r}"

# ---- C3: a retired id is reported with EVERY role pinning it -----------------
gone = oll["OLLAMA_DEFAULT_MODEL"]
cat = {"live_ids": [m for m in everything if m != gone] + ["unrelated"], "models": {}}
assert retired(cat) == [(gone, pins[gone])], f"C3 FAIL: {retired(cat)!r}"
f = findings(oll, cat)
assert len(f) == 1 and f[0][0] == "warn_actionable" and gone in f[0][2] \
    and all(r in f[0][2] for r in pins[gone]), f"C3 FAIL: {f!r}"

# ---- C4: the stale-facts trap. `models` still holds the retired id's facts
# (that is exactly the 2026-09-25 cache); liveness must come from live_ids.
cat = {"live_ids": [m for m in everything if m != gone] + ["unrelated"],
       "models": {m: {"usage_label": "Low Usage"} for m in everything}}
assert [m for m, _ in retired(cat)] == [gone], f"C4 FAIL: read models, not live_ids: {retired(cat)!r}"

# ---- C5: several retired -> one finding each, deterministic order ------------
# The live pool now has just one Ollama worker. Add fixture pins to
# exercise multiple simultaneous retirements without inventing live models.
pool = oll["NORMAL_WORKER_MODELS"]
try:
    two = ["retired-a", "retired-b"]
    oll["NORMAL_WORKER_MODELS"] = pool + tuple(reversed(two))
    cat = {"live_ids": everything}
    assert [m for m, _ in retired(cat)] == two, f"C5 FAIL: {retired(cat)!r}"
    assert len(findings(oll, cat)) == 2, f"C5 FAIL: {findings(oll, cat)!r}"
finally:
    oll["NORMAL_WORKER_MODELS"] = pool

# ---- C6: unknowable is its own state: never [] (fine), never all-retired ----
for bad in (None, {}, {"live_ids": []}, {"live_ids": "glm-5.3"}, {"live_ids": None}):
    assert retired(bad) is None, f"C6 FAIL: {bad!r} -> {retired(bad)!r}"
    f = findings(oll, bad)
    assert len(f) == 1 and f[0][0] == "warn" and "unverifiable" in f[0][2], f"C6 FAIL: {f!r}"

# ---- C7: the default_model override is honoured (the pin follows the caller) -
cat = {"live_ids": everything}
assert retired(cat, default_model="not-a-live-model") == [("not-a-live-model", ["default"])], \
    f"C7 FAIL: {retired(cat, default_model='not-a-live-model')!r}"

# ---- C9: a legacy-model REPLACEMENT is advice oll prints ("use X"), so it is
# pinned too (lq-3c3c39cb): qwen3-coder:480b & co. advised qwen3.5:397b after
# it was retired. Checked against a replacement pinned by nothing else, so a
# pool pin cannot mask the gap.
for legacy, repl in oll["LEGACY_MODEL_REPLACEMENTS"].items():
    assert "legacy-replacement" in pins.get(repl, []), f"C9 FAIL: {legacy}->{repl} not pinned: {pins.get(repl)}"
saved = oll["LEGACY_MODEL_REPLACEMENTS"]
try:
    oll["LEGACY_MODEL_REPLACEMENTS"] = {"old-model": "replacement-only"}
    cat = {"live_ids": everything}
    assert retired(cat) == [("replacement-only", ["legacy-replacement"])], f"C9 FAIL: {retired(cat)!r}"
    f = findings(oll, cat)
    assert len(f) == 1 and f[0][0] == "warn_actionable" and "legacy-replacement" in f[0][2], f"C9 FAIL: {f!r}"
    assert "old-model" not in oll["pinned_models"](), "C9 FAIL: the legacy SOURCE is blocked, never pinned"
finally:
    oll["LEGACY_MODEL_REPLACEMENTS"] = saved
print("roster liveness: pass")
# C10: execution uses fresh live_ids, not retained facts, and distinguishes unknown.
import datetime, tempfile, subprocess, json
status=oll.get('model_dispatch_status')
assert callable(status), 'C10: no execution preflight'
now=datetime.datetime.now(datetime.timezone.utc)
cat={'fetched_at':now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'live_ids':['kimi-k2.7-code'],
     'models':{'retired':{'usage_label':'Medium Usage'}}}
assert status('kimi-k2.7-code',cat)=='available'
assert status('retired',cat)=='unavailable'
assert status('kimi-k2.7-code',dict(cat,live_ids=[]))=='catalog_unavailable'
assert status('kimi-k2.7-code',dict(cat,fetched_at='bad'))=='catalog_unavailable'
assert status('kimi-k2.7-code',dict(cat,fetched_at=(now-datetime.timedelta(days=31)).strftime('%Y-%m-%dT%H:%M:%SZ')))=='catalog_stale'
with tempfile.TemporaryDirectory() as d:
    cache=os.path.join(d,'catalog.json')
    with open(cache,'w') as f: json.dump(cat,f)
    env=dict(os.environ,HOME=d,OLL_MODEL_CATALOG=cache)
    r=subprocess.run([oll_path,'--check-available-model','retired','--json'],env=env,capture_output=True,text=True)
    assert r.returncode==3 and json.loads(r.stdout)['status']=='unavailable',r
    r=subprocess.run([oll_path,'hello','--model','not-live'],env=env,input='',capture_output=True,text=True)
    assert r.returncode==3 and 'no model call made' in r.stderr and 'auth.json' not in r.stderr,r

    # Go needs its own evidence. A near match, an empty list, and a failed
    # catalog call are different from a usable native model.
    fake = os.path.join(d, "opencode")
    env.update(OPENCODE_BIN=fake, DELEGATE_SCORECARD_POLICY=os.path.join(d, "inactive.json"))
    go = "opencode-go/muse-ember-1.1"
    for value, status, rc in [(go + "-free", "unavailable", 3), ("", "catalog_unavailable", 3),
                              (go, "available", 0)]:
        with open(fake, "w") as f:
            f.write('#!/bin/sh\n[ "$1" = models ] || exit 41\necho ' + value + '\n')
        os.chmod(fake, 0o700)
        r = subprocess.run([oll_path, "--check-available-model", go, "--json"],
                           capture_output=True, text=True, env=env)
        assert r.returncode == rc and json.loads(r.stdout)["status"] == status, r
        if rc:
            r = subprocess.run([oll_path, "hello"], input="", capture_output=True, text=True, env=env)
            assert r.returncode == 3 and status in r.stderr and "auth.json" not in r.stderr, r
    env["OPENCODE_BIN"] = os.path.join(d, "missing")
    r = subprocess.run([oll_path, "--check-available-model", go, "--json"],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 3 and json.loads(r.stdout)["status"] == "catalog_unavailable", r
    # Enforce the original class ceiling on Ollama even with a Go volume default.
    usage = {"models": {gone: {"usage_label": "Medium Usage"}}}
    assert oll["usage_policy_violations"](usage) == []
    usage["models"][gone]["usage_label"] = "Extra High Usage"
    assert any(v["role"] == "reasoning" and v["status"] == "over"
               for v in oll["usage_policy_violations"](usage))

PY

# ---- C8: harness-verify actually consults it inside the usage gate ----------
grep -q 'roster_liveness_findings(oll_mod, catalog)' "$ROOT/bin/harness-verify" \
    || { echo "C8 FAIL: harness-verify never calls roster_liveness_findings"; exit 1; }

echo "oll-roster-liveness contract: PASS"
