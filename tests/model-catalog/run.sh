#!/usr/bin/env bash
# Contract: bin/model-catalog turns the provider's own published facts into the
# harness's model policy input, and NEVER guesses one.
#
# Why this exists: bin/oll-sync::ctx_for() guessed context by family prefix, so
# deepseek-v4-pro:0813 (really 1M) was registered in OpenCode at 200K and
# glm-5.2 (really 976K) at 200K (lq-17b20b52). Worse, commit a7e7a7b9 made
# deepseek-v4-pro the routine-fanout default calling it "medium usage" when the
# provider says "Extra High Usage" (lq-faefaa8c). Both failures are the same
# shape: a model FACT that nothing measured. A guess that is silently wrong is
# worse than an UNKNOWN that is loudly right, so unknown must stay unknown here.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FIX="$ROOT/tests/model-catalog/fixtures"

python3 - "$ROOT/bin/model-catalog" "$FIX" <<'PY'
import runpy, sys

mod = runpy.run_path(sys.argv[1])
FIX = sys.argv[2]

for name in ("parse_rows", "row_name_for", "parse_context", "USAGE_ORDER",
             "usage_rank", "facts_from_page"):
    assert name in mod, f"C0 FAIL: bin/model-catalog exposes no {name}"

parse_rows = mod["parse_rows"]
row_name_for = mod["row_name_for"]
parse_context = mod["parse_context"]
usage_rank = mod["usage_rank"]
facts_from_page = mod["facts_from_page"]

# ---- C1: exact facts out of a real saved page, no interpretation ------------
qwen = open(f"{FIX}/qwen3.5.html").read()
rows = parse_rows(qwen)
assert "qwen3.5:397b-cloud" in rows, f"C1 FAIL: cloud row missing: {sorted(rows)[:5]}"
r = rows["qwen3.5:397b-cloud"]
assert r["usage_label"] == "Medium Usage", f"C1 FAIL: {r!r}"
assert r["context"] == 256_000, f"C1 FAIL: context {r['context']!r}"
assert r["modalities"] == ["Text", "Image"], f"C1 FAIL: modalities {r['modalities']!r}"

# A local (downloadable) row carries a SIZE, not a usage class. It must not be
# mistaken for a cloud row -- that is how a 6.6GB laptop build could end up
# quoted as the policy for a 397B cloud worker.
assert rows["qwen3.5:9b"]["usage_label"] is None, "C1 FAIL: local row got a usage class"
assert rows["qwen3.5:9b"]["size"] == "6.6GB", f"C1 FAIL: {rows['qwen3.5:9b']!r}"

# ---- C2: the two live facts this whole session turned on --------------------
pro = parse_rows(open(f"{FIX}/deepseek-v4-pro.html").read())
assert pro["deepseek-v4-pro:0813-cloud"]["usage_label"] == "Extra High Usage", \
    "C2 FAIL: the Extra-High reading that contradicts commit a7e7a7b9 did not survive"
assert pro["deepseek-v4-pro:0813-cloud"]["context"] == 1_000_000, \
    "C2 FAIL: v4-pro context is 1M, not the 200K oll-sync guessed"

flash = parse_rows(open(f"{FIX}/glm-5.3-flash.html").read())
assert flash["glm-5.3-flash:cloud"]["usage_label"] == "Medium Usage"
assert flash["glm-5.3-flash:cloud"]["context"] == 1_000_000

# ---- C3: id -> row-name mapping, both tag shapes ----------------------------
assert row_name_for("qwen3.5:397b") == "qwen3.5:397b-cloud"
assert row_name_for("glm-5.3-flash") == "glm-5.3-flash:cloud"
assert row_name_for("deepseek-v4-pro:0813") == "deepseek-v4-pro:0813-cloud"

# ---- C4: UNKNOWN stays UNKNOWN. This is the anti-ctx_for assertion. ---------
missing = facts_from_page("glm-5.2", flash)          # right shape, wrong page
assert missing is None, f"C4 FAIL: fabricated facts for an absent model: {missing!r}"
assert facts_from_page("qwen3.5:397b", parse_rows("")) is None, \
    "C4 FAIL: an empty page produced facts"
assert facts_from_page("qwen3.5:397b", parse_rows("<html><body>garbage")) is None, \
    "C4 FAIL: a malformed page produced facts"

# ---- C5: context units ------------------------------------------------------
assert parse_context("1M context window") == 1_000_000
assert parse_context("976K context window") == 976_000
assert parse_context("256K context window") == 256_000
assert parse_context("no number here") is None, "C5 FAIL: invented a context"

# ---- C6: usage classes are ORDERED, so a policy ceiling is expressible ------
assert mod["USAGE_ORDER"] == ("Low Usage", "Medium Usage", "High Usage", "Extra High Usage")
assert usage_rank("Medium Usage") < usage_rank("Extra High Usage")
assert usage_rank("Low Usage") < usage_rank("Medium Usage") < usage_rank("High Usage")
# An unrankable label must not silently sort as "cheapest" -- that would let an
# unknown model slip under a ceiling it was never measured against.
assert usage_rank(None) is None and usage_rank("Bogus Usage") is None, \
    "C6 FAIL: an unknown usage label was given a rank"
print("parse checks pass")
PY

# ---- C7: reading the cache must never touch the network ---------------------
python3 - "$ROOT/bin/model-catalog" <<'PY'
import json, os, runpy, sys, tempfile

mod = runpy.run_path(sys.argv[1])
main = mod["main"]
g = main.__globals__

def explode(*a, **k):
    raise AssertionError("C7 FAIL: a read path opened the network")
g["urllib"].request.urlopen = explode

with tempfile.TemporaryDirectory() as d:
    cache = os.path.join(d, "catalog.json")
    json.dump({"fetched_at": "2026-08-26T00:00:00Z", "models": {
        "glm-5.3-flash": {"usage_label": "Medium Usage", "context": 1000000,
                          "modalities": ["Text", "Image"]}}}, open(cache, "w"))
    old = sys.argv
    sys.argv = ["model-catalog", "show", "--cache", cache, "--json"]
    try:
        rc = main()
    finally:
        sys.argv = old
    assert rc == 0, f"C7 FAIL: show returned {rc}"
print("offline checks pass")
PY

# ---- C8/C9: the refresh path + every verb through main(), fully offline -----
# cmd_refresh / live_model_ids / fetch / cmd_show / cmd_check / cmd_limits /
# main had (almost) ZERO automated coverage (lq-166f10d2: a --scope all
# mutation sweep left ~104 survivors, every one in this region); the only
# validation was a manual real-path run. These blocks drive the real CLI
# surface offline: urlopen is stubbed to serve the SAME saved fixture pages
# C1/C2 parse, and load_key runs its real code path against a temp auth store
# (never the machine's).
python3 - "$ROOT/bin/model-catalog" "$FIX" <<'PY'
import contextlib, io, json, os, runpy, sys, tempfile, urllib.error

mod = runpy.run_path(sys.argv[1])
FIX = sys.argv[2]
g = mod["cmd_refresh"].__globals__   # the LIVE namespace (mod itself is a copy)

pages = {
    "https://ollama.com/library/qwen3.5/tags": open(f"{FIX}/qwen3.5.html").read(),
    "https://ollama.com/library/deepseek-v4-pro/tags": open(f"{FIX}/deepseek-v4-pro.html").read(),
    "https://ollama.com/library/glm-5.3-flash/tags": open(f"{FIX}/glm-5.3-flash.html").read(),
}

class Resp:
    def __init__(self, body): self.body = body.encode("utf-8")
    def read(self): return self.body
    def __enter__(self): return self
    def __exit__(self, *a): return False

def make_stub(live_ids):
    def stub(req, timeout=None, context=None):
        url = req.full_url
        if url == "https://ollama.com/v1/models":
            auth = req.get_header("Authorization")
            assert auth == "Bearer test-key-c8", \
                f"C8 FAIL: catalog fetch lost its auth header: {auth!r}"
            return Resp(json.dumps({"data": [{"id": i} for i in live_ids]}))
        if "broken-model" in url:
            raise urllib.error.URLError("stubbed connection failure")
        assert url in pages, f"C8 FAIL: unexpected URL fetched: {url}"
        return Resp(pages[url])
    return stub

def run(argv):
    """Drive the real CLI surface — argparse dispatch included, not bare cmd_*."""
    old = sys.argv
    sys.argv = ["model-catalog"] + argv
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            rc = g["main"]()
    finally:
        sys.argv = old
    return rc, out.getvalue()

with tempfile.TemporaryDirectory() as d:
    auth = os.path.join(d, "auth.json")
    json.dump({"ollama-cloud": {"key": "test-key-c8"}}, open(auth, "w"))
    # the tool's default key source is OpenCode's auth store — the single-key-
    # source rule — so pin it before this contract redirects to a temp store
    assert g["AUTH_JSON"].endswith("/.local/share/opencode/auth.json"), \
        f"C8 FAIL: default auth path is not OpenCode's store: {g['AUTH_JSON']!r}"
    g["AUTH_JSON"] = auth               # load_key's REAL path, temp store

    # ---- C8: partial coverage -> exit 3, BOTH unknown branches, atomic write
    cache = os.path.join(d, "sub", "catalog.json")   # dir must be CREATED by refresh
    ids = ["qwen3.5:397b", "deepseek-v4-pro:0813", "glm-5.3-flash",
           "qwen3.5:398b",      # page loads, row absent -> UNKNOWN (no-row branch)
           "broken-model"]      # library fetch URLError  -> UNKNOWN (except branch)
    g["urllib"].request.urlopen = make_stub(ids)
    rc, out = run(["refresh", "--cache", cache])
    assert rc == 3, f"C8a FAIL: unknowns must exit 3, got {rc}"
    # substance, not prose: the resolve COUNTS and the unknown ID LIST are the
    # required behavior; the sentence wording is an implementation accident.
    assert "3/5" in out, f"C8a FAIL: resolve count lost: {out!r}"
    assert "broken-model, qwen3.5:398b" in out, \
        f"C8a FAIL: unknowns not announced on stdout: {out!r}"
    assert os.path.exists(cache), "C8b FAIL: cache not written"
    assert not os.path.exists(cache + ".tmp"), "C8b FAIL: leftover .tmp — write not atomic"
    raw = open(cache).read()
    assert raw.endswith("\n"), "C8b FAIL: cache must end in a newline"

    p = json.loads(raw)
    for k in ("fetched_at", "source", "live_ids", "unknown", "models"):
        assert k in p, f"C8c FAIL: payload missing {k!r}"
    assert p["live_ids"] == sorted(ids), f"C8c FAIL: live_ids {p['live_ids']!r}"
    assert p["unknown"] == ["broken-model", "qwen3.5:398b"], \
        f"C8d FAIL: unknown list {p['unknown']!r}"
    assert not set(p["unknown"]) & set(p["models"]), \
        "C8d FAIL: an UNKNOWN id also has facts — unknown must stay unknown"

    q = p["models"]["qwen3.5:397b"]
    assert (q["usage_label"], q["context"]) == ("Medium Usage", 256_000), f"C8e FAIL: {q!r}"
    assert q["modalities"] == ["Text", "Image"] and q["vision"] is True, f"C8e FAIL: {q!r}"
    assert q["usage_rank"] == 1 and q["output"] is None, f"C8e FAIL: {q!r}"
    dv = p["models"]["deepseek-v4-pro:0813"]
    assert (dv["usage_label"], dv["context"]) == ("Extra High Usage", 1_000_000), f"C8e FAIL: {dv!r}"
    # a text-only model must read vision False — with only vision-True models
    # in the fixture set, an inverted `in ("image","video")` stays green
    assert dv["modalities"] == ["Text"] and dv["vision"] is False, f"C8e FAIL: {dv!r}"
    gl = p["models"]["glm-5.3-flash"]
    assert (gl["usage_label"], gl["context"]) == ("Medium Usage", 1_000_000), f"C8e FAIL: {gl!r}"

    # check: sees the SAME gap refresh reported; a missing cache is 2, not a crash
    assert run(["check", "--cache", cache])[0] == 3, \
        "C8f FAIL: check must exit 3 on an uncovered live id"
    assert run(["check", "--cache", cache + ".nope"])[0] == 2, \
        "C8f FAIL: check on a missing cache must exit 2"

    # limits: known model prints its context; unknown 3; missing cache 2
    rc, out = run(["limits", "glm-5.3-flash", "--cache", cache])
    assert rc == 0, "C8g FAIL: limits(known) must exit 0"
    assert out.strip() == "1000000", f"C8g FAIL: limits printed {out!r}"
    assert run(["limits", "broken-model", "--cache", cache])[0] == 3, \
        "C8g FAIL: limits(unknown) must exit 3"
    assert run(["limits", "glm-5.3-flash", "--cache", cache + ".nope"])[0] == 2, \
        "C8g FAIL: limits on a missing cache must exit 2"

    # show: table mode renders facts cheapest-first and names the unknowns
    rc, out = run(["show", "--cache", cache])
    assert rc == 0, f"C8h FAIL: show returned {rc}"
    for needle in ("deepseek-v4-pro:0813", "Extra High Usage",
                   "broken-model, qwen3.5:398b",
                   "Text, Image"):   # a row's modalities column renders the list, not '-'
        assert needle in out, f"C8h FAIL: table lost {needle!r}: {out!r}"
    assert out.index("glm-5.3-flash") < out.index("qwen3.5:397b") \
        < out.index("deepseek-v4-pro:0813"), "C8h FAIL: not sorted cheapest-first"
    # --model narrows to exactly one model; an UNKNOWN id is 3, not empty facts
    rc, out = run(["show", "--cache", cache, "--model", "qwen3.5:397b", "--json"])
    assert rc == 0 and set(json.loads(out)) == {"qwen3.5:397b"}, \
        f"C8h FAIL: filtered show wrong: {out!r}"
    assert run(["show", "--cache", cache, "--model", "broken-model"])[0] == 3, \
        "C8h FAIL: show of an UNKNOWN model must exit 3"
    assert run(["show", "--cache", cache + ".nope"])[0] == 2, \
        "C8h FAIL: show on a missing cache must exit 2"

    # a row with no modality field parses to [] (never an unbound variable)
    mini = ('<a href="/library/x"><span><p>x:cloud</p></span>'
            '<p class="flex text-neutral-500">Medium Usage · 1M context window</p></a>')
    assert g["parse_rows"](mini)["x:cloud"]["modalities"] == [], \
        "C8i FAIL: a modality-less row did not parse to []"
    # the modality scan is positional-tolerant BY DESIGN (skip context/age parts
    # wherever they sit) — a fixed-index read must fail this reordered row
    mini2 = ('<a href="/library/y"><span><p>y:cloud</p></span>'
             '<p class="flex text-neutral-500">Medium Usage · Text · 1M context window</p></a>')
    assert g["parse_rows"](mini2)["y:cloud"]["modalities"] == ["Text"], \
        "C8i FAIL: a modality part before the context part was not scanned"

    # a verbless invocation is an argparse usage error (exit 2), never a crash
    try:
        run([])
        raise AssertionError("C8k FAIL: a verbless invocation must be rejected")
    except SystemExit as ex:
        assert ex.code == 2, f"C8k FAIL: argparse must exit 2, got {ex.code!r}"

    # ---- C9: full coverage -> exit 0 and check agrees
    cache2 = os.path.join(d, "catalog2.json")
    g["urllib"].request.urlopen = make_stub(
        ["qwen3.5:397b", "deepseek-v4-pro:0813", "glm-5.3-flash"])
    rc, out = run(["refresh", "--cache", cache2])
    assert rc == 0, f"C9a FAIL: full coverage must exit 0, got {rc}"
    assert "3/3" in out, f"C9a FAIL: resolve count lost: {out!r}"
    assert not os.path.exists(cache2 + ".tmp"), "C9a FAIL: leftover .tmp"
    p2 = json.load(open(cache2))
    assert p2["unknown"] == [] and set(p2["models"]) == set(p2["live_ids"]), \
        f"C9b FAIL: full coverage payload wrong: unknown={p2['unknown']!r}"
    assert run(["check", "--cache", cache2])[0] == 0, \
        "C9c FAIL: check must exit 0 on full coverage"

    # a keyless auth store must ABORT refresh — never fetch anonymously
    json.dump({"ollama-cloud": {}}, open(auth, "w"))
    try:
        run(["refresh", "--cache", cache2])
        raise AssertionError("C9d FAIL: a keyless auth store did not abort refresh")
    except SystemExit as ex:
        assert "ollama-cloud" in str(ex), f"C9d FAIL: wrong abort: {ex!r}"

    # an UNREADABLE auth store aborts just as loudly (never a NameError later)
    open(auth, "w").write("not json{")
    try:
        run(["refresh", "--cache", cache2])
        raise AssertionError("C9e FAIL: an unreadable auth store did not abort refresh")
    except SystemExit as ex:
        assert "ERROR reading" in str(ex), f"C9e FAIL: wrong abort: {ex!r}"

print("refresh-path offline checks pass")
PY

# ---- C10: a cache must be CURRENT, not merely present (lq-3bab3818) ---------
# `check`'s own docstring has promised "2 cache missing/stale" since the tool
# was written, but only MISSING was implemented — a months-old cache exited 0.
# Everything here is offline: staleness is arithmetic on a stamp, never a fetch.
python3 - "$ROOT/bin/model-catalog" <<'PY'
import contextlib, io, json, os, runpy, sys, tempfile, time

mod = runpy.run_path(sys.argv[1])
for name in ("cache_age_days", "CATALOG_STALE_DAYS", "STAMP_FORMAT"):
    assert name in mod, f"C10 FAIL: bin/model-catalog exposes no {name}"
age_of = mod["cache_age_days"]
LIMIT = mod["CATALOG_STALE_DAYS"]
FMT = mod["STAMP_FORMAT"]
main = mod["main"]

def stamp(days_ago):
    """Negative days_ago => a stamp in the FUTURE (the corrupted-cache case)."""
    return time.strftime(FMT, time.gmtime(time.time() - days_ago * 86400))

# the writer and every reader share ONE format literal, so a writer change
# cannot silently make every cache on disk read as "unparseable"
assert FMT == "%Y-%m-%dT%H:%M:%SZ", f"C10a FAIL: stamp format drifted: {FMT!r}"
assert age_of({"fetched_at": stamp(45)}) == 45, "C10a FAIL: 45d cache misdated"
assert age_of({"fetched_at": stamp(0)}) == 0, "C10a FAIL: fresh cache misdated"

# "age unknown" must NEVER read as fresh: None, not 0
for bad in ({}, {"fetched_at": None}, {"fetched_at": 12345},
            {"fetched_at": "2026-08-26"}, {"fetched_at": "not a date"},
            {"fetched_at": "2026-08-26T00:00:00+00:00"}):
    assert age_of(bad) is None, f"C10b FAIL: undatable stamp read as an age: {bad!r}"
assert age_of(None) is None, "C10b FAIL: a missing cache must not raise"

# A FUTURE stamp is the subtle half: it is perfectly parseable, so the naive
# arithmetic yields a NEGATIVE age that passes every `age > limit` test and the
# cache reads as GREEN forever — the same flaw class, merely narrowed. Found by
# a cross-family critic of this round, not by the first contract.
assert age_of({"fetched_at": stamp(-90)}) is None, \
    "C10f FAIL: a stamp 90d in the FUTURE read as an age (negative age => silent/fresh)"
assert age_of({"fetched_at": stamp(-400)}) is None, \
    "C10f FAIL: a wildly future stamp read as an age"
# ...but sub-day clock skew between hosts is normal and must NOT be reported
assert age_of({"fetched_at": stamp(-2 / 24.0)}) == 0, \
    "C10f FAIL: 2h of clock skew was reported instead of absorbed"

def check(cache_obj):
    with tempfile.TemporaryDirectory() as d:
        c = os.path.join(d, "catalog.json")
        with open(c, "w") as fh:
            json.dump(cache_obj, fh)
        old = sys.argv
        sys.argv = ["model-catalog", "check", "--cache", c]
        try:
            with contextlib.redirect_stdout(io.StringIO()), \
                 contextlib.redirect_stderr(io.StringIO()) as e:
                rc = main()
        finally:
            sys.argv = old
        return rc, e.getvalue()

covered = {"live_ids": ["m1"], "models": {"m1": {"usage_label": "Low Usage"}}}

# A1/A3 — the boundary is exact
assert check(dict(covered, fetched_at=stamp(1)))[0] == 0, "C10c FAIL: 1d cache not ok"
assert check(dict(covered, fetched_at=stamp(LIMIT)))[0] == 0, \
    f"C10c FAIL: age == {LIMIT}d must still be fresh (off-by-one)"
rc, msg = check(dict(covered, fetched_at=stamp(LIMIT + 1)))
assert rc == 2, f"C10c FAIL: age == {LIMIT}+1d must exit 2, got {rc}"
assert "refresh" in msg and str(LIMIT) in msg, f"C10c FAIL: unhelpful message: {msg!r}"

# A4/A5 — undatable is reported, never silently accepted, never an exception
for bad, label in ((dict(covered), "absent"),
                   (dict(covered, fetched_at="garbage"), "unparseable")):
    rc, msg = check(bad)
    assert rc == 2, f"C10d FAIL: {label} fetched_at must exit 2, got {rc}"
    assert "refresh" in msg, f"C10d FAIL: {label} gave no remedy: {msg!r}"

# a future stamp must reach the SAME exit 2 as an unparseable one
rc, msg = check(dict(covered, fetched_at=stamp(-90)))
assert rc == 2, f"C10f FAIL: a future-dated cache must exit 2, got {rc}"
assert "refresh" in msg, f"C10f FAIL: no remedy for a future stamp: {msg!r}"

# ordering is deliberate: incomplete COVERAGE outranks a stale stamp, so a stale
# cache can never mask the harder defect (and C8's exit-3 case stays independent
# of how old its fixture happens to be)
rc, _ = check({"fetched_at": stamp(LIMIT + 99), "live_ids": ["m1", "m2"],
               "models": {"m1": {}}})
assert rc == 3, f"C10e FAIL: incomplete coverage must outrank staleness, got {rc}"
print("staleness gate in check(): pass")
PY

# ---- C11: harness-verify's REAL probe, on fixture caches (Tier 1c) ----------
# Drives the real catalog_staleness_findings() against a real bin/model-catalog
# in a fixture bindir, so the tool's own DEFAULT_CACHE resolution runs for real
# without a 7-minute audit and without touching the maintainer's cache.
python3 - "$ROOT" <<'PY'
import json, os, re, runpy, shutil, sys, tempfile, time

root = sys.argv[1]
src = open(os.path.join(root, "bin", "harness-verify")).read()
hv = {"__name__": "hv_probe"}
try:
    exec(compile(src, "harness-verify", "exec"), hv)
except SystemExit:
    pass
assert "catalog_staleness_findings" in hv, \
    "C11 FAIL: harness-verify exposes no catalog_staleness_findings"
findings = hv["catalog_staleness_findings"]

mc = runpy.run_path(os.path.join(root, "bin", "model-catalog"))
FMT, LIMIT = mc["STAMP_FORMAT"], mc["CATALOG_STALE_DAYS"]

def stamp(days_ago):
    return time.strftime(FMT, time.gmtime(time.time() - days_ago * 86400))

def probe(cache_obj, limit_override=None, write=True):
    """Fixture bindir: the real tool, the real loader, fixture data."""
    d = tempfile.mkdtemp()
    try:
        os.makedirs(os.path.join(d, "bin"))
        os.makedirs(os.path.join(d, "knowledge"))
        text = open(os.path.join(root, "bin", "model-catalog")).read()
        if limit_override is not None:
            # Match the ASSIGNMENT, not one exact spelling of it: pinning
            # `CATALOG_STALE_DAYS = 30` byte-for-byte would make a cosmetic
            # reformat of bin/model-catalog a false red, which is how a contract
            # freezes an implementation accident into a requirement.
            text, n = re.subn(r"^CATALOG_STALE_DAYS\s*=\s*\d+",
                              f"CATALOG_STALE_DAYS = {limit_override}",
                              text, count=1, flags=re.M)
            assert n == 1, "C11 FAIL: could not rewrite the threshold constant"
        open(os.path.join(d, "bin", "model-catalog"), "w").write(text)
        cache = os.path.join(d, "knowledge", "model-catalog.json")
        if write:
            with open(cache, "w") as fh:
                fh.write(cache_obj if isinstance(cache_obj, str)
                         else json.dumps(cache_obj))
        return findings(os.path.join(d, "bin"))
    finally:
        shutil.rmtree(d)

def one_warn(out, needle, case):
    assert len(out) == 1, f"{case} FAIL: expected 1 finding, got {out!r}"
    sev, where, msg = out[0]
    assert sev == "warn", f"{case} FAIL: severity must be warn, got {sev!r}"
    assert needle in msg, f"{case} FAIL: message lacks {needle!r}: {msg!r}"
    return where, msg

# A1 — a fresh cache is SILENT (what keeps the gate quiet day to day)
assert probe({"fetched_at": stamp(1)}) == [], "C11a FAIL: a fresh cache warned"
assert probe({"fetched_at": stamp(LIMIT)}) == [], \
    f"C11a FAIL: age == {LIMIT}d must be fresh here too"

# A2 — stale warns exactly once, names the measured age, and stays a WARN. An
# error would halt the loop over work no offline round can do.
where, msg = one_warn(probe({"fetched_at": stamp(LIMIT + 15)}),
                      f"{LIMIT + 15}d", "C11b")
assert where == "knowledge/model-catalog.json", f"C11b FAIL: wrong subject {where!r}"
assert "refresh" in msg, f"C11b FAIL: no remedy: {msg!r}"

# A4/A5 — undatable and unreadable both report; neither reads as fresh
one_warn(probe({"models": {}}), "unparseable", "C11c")
one_warn(probe({"fetched_at": "nope"}), "unparseable", "C11c")
one_warn(probe("{not json"), "unparseable", "C11d")
one_warn(probe({"fetched_at": stamp(-90)}), "unparseable", "C11d")   # future stamp

# a MISSING cache is silent here — the ceiling gate already reports absence, and
# one defect must not produce two lines
assert probe(None, write=False) == [], "C11e FAIL: absent cache double-reported"

# the probe's own failure is a THIRD state, blamed on the TOOL, never on bin/oll
# and never mistaken for "fresh"
_empty = tempfile.mkdtemp()
try:
    where, msg = one_warn(findings(os.path.join(_empty, "bin")), "could not run", "C11f")
finally:
    shutil.rmtree(_empty)
assert where == "bin/model-catalog", f"C11f FAIL: misattributed to {where!r}"

# A6 behaviorally, not by grep: the threshold lives ONCE. Move it in
# bin/model-catalog and harness-verify's verdict MUST follow. A second literal
# hidden in harness-verify fails one of these two.
assert probe({"fetched_at": stamp(5)}, limit_override=1), \
    "C11g FAIL: threshold=1 did not make a 5d cache stale — harness-verify is " \
    "not reading bin/model-catalog's constant"
assert probe({"fetched_at": stamp(5)}, limit_override=3650) == [], \
    "C11g FAIL: threshold=3650 still called a 5d cache stale — harness-verify " \
    "has its own hardcoded threshold"
print("harness-verify staleness probe: pass")
PY

# ---- C12: --cache BEFORE the verb is honoured (2026-09-25) ------------------
# main()'s comment promised "--cache is accepted on BOTH sides of the verb", but
# every sub-parser inherited the same default, and argparse lets a sub-parser's
# default overwrite what the top-level parser already parsed. So
# `model-catalog --cache /tmp/x refresh` silently wrote the TRACKED
# knowledge/model-catalog.json — measured when a scratch refresh resolving 0/17
# replaced the 19-row catalog. Every earlier case put --cache after the verb,
# which is why none saw it. Only read verbs here: no network, no tracked writes.
python3 - "$ROOT/bin/model-catalog" <<'PY'
import json, os, shutil, subprocess, sys, tempfile
tool = sys.argv[1]
d = tempfile.mkdtemp()
try:
    cache = os.path.join(d, "catalog.json")
    json.dump({"fetched_at": "2026-09-25T00:00:00Z", "ids": ["c12-sentinel"],
               "models": {"c12-sentinel": {"context": 4242, "modalities": ["Text"],
                          "output": None, "usage_label": "Low Usage",
                          "usage_rank": 0, "vision": False}}}, open(cache, "w"))
    for label, argv in (("before", ["--cache", cache, "limits", "c12-sentinel"]),
                        ("after", ["limits", "c12-sentinel", "--cache", cache])):
        r = subprocess.run([sys.executable, tool] + argv, capture_output=True,
                           text=True, timeout=30)
        assert r.returncode == 0 and "4242" in r.stdout, \
            f"C12 FAIL: --cache {label} the verb was ignored (rc={r.returncode}, " \
            f"out={r.stdout.strip()!r} err={r.stderr.strip()!r})"
    r = subprocess.run([sys.executable, tool, "--cache", cache, "show", "--json"],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and "c12-sentinel" in r.stdout, \
        "C12 FAIL: show read a different cache than --cache named before the verb"
    # an explicit value AFTER the verb still wins over one before it (last wins)
    r = subprocess.run([sys.executable, tool, "--cache", cache + ".nope", "limits",
                        "c12-sentinel", "--cache", cache],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and "4242" in r.stdout, \
        "C12 FAIL: --cache after the verb must override one before it"
    # and with no --cache at all the default is still the repo catalog
    r = subprocess.run([sys.executable, tool, "limits", "c12-sentinel"],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 3, \
        f"C12 FAIL: default cache path changed (rc={r.returncode})"
finally:
    shutil.rmtree(d)
print("--cache on both sides of the verb: pass")
PY

# ---- C13: the TAGS-page shape (2026-09-25, lq-63bec7ca) ---------------------
# ollama.com stopped printing the usage class on the model page; the tags page
# kept it, with "•" separators, a digest in front and "input" after the
# modalities. These fixtures are the live pages saved the day the break landed.
# ---- C14: refresh never trades a known fact for UNKNOWN (lq-63bec7ca) --------
# The break turned every id UNKNOWN and refresh still REPLACED the cache, so
# obeying harness-verify's staleness warning erased every usage_label the
# ROLE_USAGE_CEILING gate reads.
python3 - "$ROOT/bin/model-catalog" "$FIX" <<'PY'
import contextlib, io, json, os, runpy, sys, tempfile

mod = runpy.run_path(sys.argv[1])
FIX = sys.argv[2]
parse_rows, facts_from_page = mod["parse_rows"], mod["facts_from_page"]

assert mod["LIBRARY_URL"].format(name="glm-5.3") == "https://ollama.com/library/glm-5.3/tags", \
    f"C13 FAIL: refresh does not read the tags page: {mod['LIBRARY_URL']!r}"

oss = parse_rows(open(f"{FIX}/gpt-oss.tags.html").read())
f = facts_from_page("gpt-oss:120b", oss)
assert f and (f["usage_label"], f["context"]) == ("Medium Usage", 128_000), f"C13 FAIL: {f!r}"
assert f["modalities"] == ["Text"] and f["vision"] is False, \
    f"C13 FAIL: 'Text input' must read ['Text']: {f!r}"
f = facts_from_page("gpt-oss:20b", oss)
assert f and f["usage_label"] == "Low Usage", f"C13 FAIL: {f!r}"
# the LOCAL gpt-oss:120b (65GB) sits on the same page: a size, never a class
assert oss["gpt-oss:120b"]["usage_label"] is None and oss["gpt-oss:120b"]["size"] == "65GB", \
    f"C13 FAIL: local tags row read as cloud: {oss['gpt-oss:120b']!r}"
pro = parse_rows(open(f"{FIX}/deepseek-v4-pro.tags.html").read())
f = facts_from_page("deepseek-v4-pro:0813", pro)
assert f and (f["usage_label"], f["context"]) == ("Extra High Usage", 1_000_000), f"C13 FAIL: {f!r}"
# a multi-modality tags row strips "input" from the LAST item only
mini = ('<a href="/library/z:cloud" class="md:hidden flex"><span>z:cloud</span>'
        '<span class="font-mono">0123456789ab</span> • Low Usage • 256K context window'
        ' • Text, Image input • 3 months ago</a>')
f = facts_from_page("z", parse_rows(mini))
assert f and f["modalities"] == ["Text", "Image"] and f["vision"] is True, f"C13 FAIL: {f!r}"
# a tags row with no usage class (the model page's new "- ·" shape) stays UNKNOWN
dash = mini.replace("Low Usage", "-")
assert facts_from_page("z", parse_rows(dash)) is None, "C13 FAIL: '-' became a fact"
print("tags-page shape: pass")

# ---- C14 through the real CLI, offline ---------------------------------------
g = mod["cmd_refresh"].__globals__
ok_page = mini
broken_page = dash      # what the provider served the day it broke
state = {"page": ok_page}

class Resp:
    def __init__(self, body): self.body = body.encode()
    def read(self): return self.body
    def __enter__(self): return self
    def __exit__(self, *a): return False

def stub(req, timeout=None, context=None):
    if req.full_url == "https://ollama.com/v1/models":
        return Resp(json.dumps({"data": [{"id": i} for i in state["ids"]]}))
    return Resp(state["page"])

def run(argv):
    old, sys.argv = sys.argv, ["model-catalog"] + argv
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = g["main"]()
    finally:
        sys.argv = old
    return rc, out.getvalue() + err.getvalue()

with tempfile.TemporaryDirectory() as d:
    auth = os.path.join(d, "auth.json")
    json.dump({"ollama-cloud": {"key": "k"}}, open(auth, "w"))
    g["AUTH_JSON"] = auth
    g["urllib"].request.urlopen = stub
    cache = os.path.join(d, "c.json")

    state["ids"] = ["z"]
    assert run(["refresh", "--cache", cache])[0] == 0, "C14a FAIL: first refresh"
    good = open(cache).read()

    # a) the collapse: the known live model now reads UNKNOWN -> refuse, file untouched
    state["page"] = broken_page
    rc, out = run(["refresh", "--cache", cache])
    assert rc == 4, f"C14a FAIL: a collapse must exit 4, got {rc}: {out!r}"
    assert "z" in out and "--allow-loss" in out, f"C14a FAIL: refusal unexplained: {out!r}"
    assert open(cache).read() == good, "C14a FAIL: the refused refresh rewrote the cache"
    assert not os.path.exists(cache + ".tmp"), "C14a FAIL: refused refresh left a .tmp"

    # b) --allow-loss is the explicit override and still records UNKNOWN (exit 3)
    rc, _ = run(["refresh", "--allow-loss", "--cache", cache])
    assert rc == 3 and json.load(open(cache))["unknown"] == ["z"], \
        f"C14b FAIL: --allow-loss did not write the UNKNOWN (rc={rc})"
    # f) an id ALREADY recorded UNKNOWN is not "known": the next refresh that
    #    still cannot read it is a normal exit-3 write, never a permanent refusal
    #    (refutes a critic's reading that cached UNKNOWNs pin the guard shut)
    rc, _ = run(["refresh", "--cache", cache])
    assert rc == 3, f"C14f FAIL: a cached UNKNOWN was treated as a loss (rc={rc})"
    # g) a row that still PARSES but lost its usage class (a size-led or "-"
    #    head) is a loss too — the label, not the row, is what the gate reads
    open(cache, "w").write(good)
    state["page"] = ok_page.replace("Low Usage", "65GB")
    rc, _ = run(["refresh", "--cache", cache])
    assert rc == 4 and open(cache).read() == good, \
        f"C14g FAIL: a known label erased by a size-led row was not refused (rc={rc})"
    state["page"] = ok_page

    # c) a NEW unknown id (never known) is not a loss: normal exit-3 write
    open(cache, "w").write(good)
    state["page"], state["ids"] = ok_page, ["z", "new-model"]
    rc, _ = run(["refresh", "--cache", cache])
    assert rc == 3 and json.load(open(cache))["unknown"] == ["new-model"], \
        f"C14c FAIL: a never-known unknown was treated as a loss (rc={rc})"

    # d) a model that LEFT the live catalog is retirement, not loss
    open(cache, "w").write(good)
    state["ids"] = ["other"]
    state["page"] = ok_page.replace("z:cloud", "other:cloud")
    assert run(["refresh", "--cache", cache])[0] == 0, "C14d FAIL: retirement refused"

    # e) no cache / unreadable cache: nothing to lose, never refused
    for c in (os.path.join(d, "absent.json"), os.path.join(d, "junk.json")):
        if c.endswith("junk.json"):
            open(c, "w").write("{not json")
        state["ids"], state["page"] = ["z"], broken_page
        assert run(["refresh", "--cache", c])[0] == 3, f"C14e FAIL: {c} refused"
print("refresh loss guard: pass")
PY

python3 - "$ROOT/bin/model-catalog" "$FIX" <<'PY'
import runpy, sys
mod = runpy.run_path(sys.argv[1]); FIX = sys.argv[2]
pb = mod["parse_blurb"]
b = pb(open(FIX + "/glm-5.3-flash.html").read())
assert b and b.startswith("Z.ai's first natively multimodal") and "&#39;" not in b, f"C15 FAIL: {b!r}"
assert len(pb('<meta name="description" content="' + "word " * 100 + '">')) <= 201, "C15 FAIL: not trimmed"
assert pb("<html>no description</html>") is None and pb("") is None and pb(None) is None, \
    "C15 FAIL: a blurb must be absent, never invented"
print("blurb parse: pass")
PY

echo "model-catalog contract: PASS"
