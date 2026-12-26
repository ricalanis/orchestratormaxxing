#!/usr/bin/env python3
"""gen.py — build the ugly-input corpus. Seeded, deterministic, stdlib only.

Usage:
  gen.py [--seed N] [--out DIR]     write the corpus (default: ./cases)
  gen.py --check                    regenerate twice into scratch directories and
                                    compare bytes with each other and with ./cases
  gen.py --coverage                 print kinds x surfaces actually covered

A case is one JSON file in the shared format (see README.md). The same seed
always produces byte-identical files: every random choice comes from one
`random.Random(seed)` consumed in a fixed order, nothing iterates over a set,
and the files are written with sorted keys and ASCII escapes.
"""
import argparse
import filecmp
import json
import os
import random
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ugly  # noqa: E402
from ugly import Raw, dumps, enc, jsonl  # noqa: E402
from surfaces import SURFACES  # noqa: E402

DEFAULT_SEED = 20261224
GROUP_KEEP = 3  # cases kept per (tool, verb, kind) group, plus PINNED

# Cases that survive thinning whatever the sample: each one reproduced a distinct
# crash at `main` (3873d12) that the even sample of its group would have dropped.
PINNED = frozenset((
    "capacity-json-numbers-06",
    "capacity-json-numbers-14",
    "capacity-json-truncated-06",
    "delegate-ledger-list-wrong-type-03",
    "delegate-ledger-list-wrong-type-04",
    "delegate-ledger-list-wrong-type-05",
    "delegate-ledger-list-wrong-type-08",
    "loop-queue-list-wrong-type-03",
    "loop-queue-list-wrong-type-04",
    "loop-queue-list-wrong-type-05",
    "model-priors-check-numbers-04",
    "model-priors-check-wrong-type-03",
    "model-priors-check-wrong-type-04",
    "model-priors-check-wrong-type-14",
    "model-priors-check-wrong-type-17",
    "model-priors-check-wrong-type-20",
    "model-priors-check-wrong-type-26",
    "model-priors-check-wrong-type-27",
    "model-priors-check-wrong-type-28",
    "model-priors-check-wrong-type-29",
    "model-priors-check-wrong-type-30",
    "model-priors-check-wrong-type-36",
    "model-priors-check-wrong-type-39",
    "omp-setup-apply-wrong-type-06",
    "omp-setup-apply-wrong-type-07",
    "token-ledger-audit-wrong-type-07",
    "token-ledger-audit-wrong-type-10",
    "token-ledger-audit-wrong-type-13",
    "token-ledger-loops-numbers-02",
    "token-ledger-loops-wrong-type-03",
    "token-ledger-loops-wrong-type-06",
    "token-ledger-loops-wrong-type-18",
    "warp-model-pin-pin-path-traversal-02",
))
TS = "2026-12-24T12:00:00Z"


class Corpus:
    def __init__(self, seed):
        self.seed = seed
        self.rng = random.Random(seed)
        self.cases = {}
        self._count = {}
        self._groups = {}

    def add(self, surface, verb, kind, argv, *, stdin=b"", files=None, exits=None,
            json_out=False, store="atomic", secs=5, kinds=None, note=None, **extra):
        slug = surface.split("/")[-1].replace(".py", "").replace("_", "-")
        key = (slug, verb, kind)
        self._count[key] = self._count.get(key, 0) + 1
        cid = f"{slug}-{verb}-{kind}-{self._count[key]:02d}"
        expect = {"exit": sorted(exits if exits is not None else SURFACES[surface]["exits"]),
                  "no_traceback": True, "stdout_json": bool(json_out),
                  "store_unchanged_or_atomic": True, "store": store, "max_seconds": secs}
        for name in ("adds_records", "stdout_format", "stdout_has", "stderr_has", "file_has"):
            if name in extra:
                expect[name] = extra.pop(name)
        case = {"id": cid, "surface": surface, "argv": [enc(a) if len(a) >= 400 else a for a in argv],
                "stdin": stdin if isinstance(stdin, str) else enc(stdin),
                "files": {k: (v if isinstance(v, str) else enc(v)) for k, v in (files or {}).items()},
                "expect": expect, "origin": "synthetic",
                "kinds": sorted(kinds or [kind])}
        if note:
            case["note"] = note
        case.update(extra)
        assert cid not in self.cases, cid
        self.cases[cid] = case
        self._groups.setdefault(key, []).append(cid)
        return case

    def thin(self, keep=GROUP_KEEP, pinned=PINNED):
        """Keep an evenly spread sample of each (tool, verb, kind) group, plus the
        pinned cases, so the corpus runs inside its time budget. Deterministic: no
        random choice. The orchestrator's cases are batches of requests already
        and are all kept. `keep=0` keeps everything (the full corpus)."""
        if not keep:
            return
        for (slug, _verb, _kind), ids in self._groups.items():
            if slug in ("api", "mcp-server") or len(ids) <= keep:
                continue
            chosen = {ids[round(i * (len(ids) - 1) / (keep - 1))] for i in range(keep)}
            for cid in ids:
                if cid not in chosen and cid not in pinned:
                    del self.cases[cid]

    def write(self, out):
        if os.path.isdir(out):
            shutil.rmtree(out)
        for cid in sorted(self.cases):
            case = self.cases[cid]
            sub = os.path.join(out, case["surface"].split("/")[-1].replace(".py", "").replace("_", "-"))
            os.makedirs(sub, exist_ok=True)
            with open(os.path.join(sub, cid + ".json"), "w", encoding="ascii", newline="\n") as fh:
                json.dump(case, fh, indent=1, sort_keys=True, ensure_ascii=True)
                fh.write("\n")


def long_line(pre, post, unit="A"):
    """One line over 1 MB, as an `expand:` directive so the case file stays small."""
    times = -(-ugly.LONG_LINE_BYTES // len(unit.encode("utf-8")))
    return ugly.expand(pre, unit, times, post)


# ═══ JSONL stores ════════════════════════════════════════════════════════════
STORES = [
    {
        "surface": "bin/loop-queue", "file": "knowledge/loop-queue.jsonl",
        "seed": [
            {"id": "lq-8321255d", "ts": TS, "inc": 0, "layer": "V", "source": "manual",
             "flaw": "contract misses the empty case", "status": "open", "round": None,
             "host": "ugly-host", "diag": "rc=1"},
            {"id": "lq-bf25660d", "ts": TS, "inc": 0, "layer": "T", "source": "harness-verify",
             "flaw": "tool times out on long input", "status": "claimed", "round": None,
             "host": "ugly-host", "claimed_at": TS, "claimed_by": "ugly@test"},
            {"id": "lq-0a1b2c3d", "ts": "2026-10-01T08:00:00Z", "inc": 1, "layer": "O",
             "source": "research", "flaw": "paper says do X", "status": "resolved",
             "round": "2026-10-02", "host": "ugly-host", "reopen_count": 1},
        ],
        "text": "flaw", "date": "ts", "numeric": ["inc", "reopen_count"], "id": "id",
        "read": [("list", ["list", "--status", "all", "--json"], True),
                 ("status", ["status", "--json"], True),
                 ("gate", ["status", "--gate"], False),
                 ("fsck", ["fsck", "--json"], True)],
        "write": ("add", ["add", "--layer", "V", "--source", "manual", "a brand new flaw"]),
        "by_id": [("claim", ["claim"]), ("resolve", ["resolve"])],
    },
    {
        "surface": "bin/intent-queue", "file": "knowledge/intent-queue.jsonl",
        "seed": [
            {"id": "iq-73d9c74b", "ts": TS, "kind": "unscored-leads", "source": "hermes-watch",
             "load_bearing": False, "urgency": 2, "intent": "score the 3 unscored leads",
             "status": "open", "round": None},
            {"id": "iq-11223344", "ts": TS, "kind": "stale-deal", "source": "hermes-watch",
             "load_bearing": True, "urgency": 3, "intent": "follow up on the stale deal",
             "status": "claimed", "round": None},
            {"id": "iq-55667788", "ts": "2026-11-01T09:00:00Z", "kind": "manual", "source": "manual",
             "load_bearing": False, "urgency": 0, "intent": "tidy the funnel snapshot",
             "status": "dismissed", "round": "2026-11-02"},
        ],
        "text": "intent", "date": "ts", "numeric": ["urgency"], "id": "id",
        "read": [("list", ["list", "--status", "all", "--json"], True),
                 ("status", ["status", "--json"], True),
                 ("gate", ["status", "--gate"], False)],
        "write": ("add", ["add", "a brand new intent", "--kind", "manual", "--source", "manual"]),
        "by_id": [("claim", ["claim"]), ("dismiss", ["dismiss"])],
    },
    {
        "surface": "bin/delegate-ledger", "file": "knowledge/delegation-ledger.jsonl",
        "seed": [
            {"id": "dl-de658061", "ts": TS, "run_id": "r1", "task_class": "first-pass-code",
             "lane": "oll", "model": "deepseek-v4.1-flash", "attempt": 1, "verdict": "pass",
             "cost_class": "included", "host": None, "source": "record", "repair_rounds": None,
             "duration_s": None, "survivors": None, "cost_usd": None, "note": "ok"},
            {"id": "dl-0badf00d", "ts": TS, "run_id": "r2", "task_class": "first-pass-code",
             "lane": "codex", "model": "gpt-6-luna", "attempt": 2, "verdict": "fail",
             "cost_class": "subscription", "host": "ugly-host", "source": "record",
             "repair_rounds": 2, "duration_s": 61.5, "survivors": 3, "cost_usd": 0.42, "note": None},
            {"id": "dl-feedbeef", "ts": "2026-12-01T10:00:00Z", "run_id": "r3", "task_class": "review",
             "lane": "o", "model": "glm-5.4", "attempt": 1, "verdict": "infra",
             "cost_class": "included", "host": None, "source": "import", "repair_rounds": 0,
             "duration_s": 5, "survivors": 0, "cost_usd": 0, "note": "transport hang"},
        ],
        "text": "note", "date": "ts", "numeric": ["attempt", "repair_rounds", "duration_s", "survivors", "cost_usd"],
        "id": "id",
        "read": [("list", ["list", "--json"], True),
                 ("stats", ["stats", "--class", "first-pass-code", "--json"], True)],
        "write": ("record", ["record", "--run-id", "r9", "--class", "first-pass-code",
                             "--lane", "oll", "--verdict", "pass"]),
        "same_identity": ["record", "--run-id", "r1", "--class", "first-pass-code", "--lane", "oll",
                          "--model", "deepseek-v4.1-flash", "--attempt", "1", "--verdict", "pass"],
        "by_id": [],
    },
    {
        "surface": "bin/win-log", "file": "knowledge/orchestration-wins.jsonl",
        "seed": [
            {"id": "win-f38d2947", "ts": TS, "task_class": "first-pass-code", "shape": "fanout-2",
             "workers": ["glm-5.4", "kimi-k3"], "survivors": 0, "delivered": True, "cost_usd": 0.1,
             "contract": "parser handles empty input", "status": "active", "assumptions": [],
             "exceptions": [], "supported_cases": [], "specificity_complete": False},
            {"id": "win-00c0ffee", "ts": "2026-11-15T07:30:00Z", "task_class": "first-pass-code",
             "shape": "single", "workers": ["deepseek-v4.1-flash"], "survivors": 0, "delivered": True,
             "cost_usd": None, "contract": "sorts a list", "status": "demoted", "assumptions": ["ascii"],
             "exceptions": ["empty"], "supported_cases": ["sorted", "reversed"],
             "specificity_complete": True, "note": "regressed"},
            {"id": "win-12345678", "ts": TS, "task_class": "review", "shape": "single",
             "workers": ["kimi-k3"], "survivors": 0, "delivered": True, "cost_usd": 0.0,
             "contract": "flags the off-by-one", "status": "active", "assumptions": [],
             "exceptions": [], "supported_cases": [], "specificity_complete": False},
        ],
        "text": "contract", "date": "ts", "numeric": ["survivors", "cost_usd"], "id": "id",
        "read": [("list", ["list", "--json"], True),
                 ("match", ["match", "--class", "first-pass-code", "--json"], True)],
        "write": ("add", ["add", "--class", "tests", "--shape", "single", "--workers", "glm-5.4",
                          "--survivors", "0", "--delivered", "--contract", "a brand new win"]),
        "by_id": [("demote", ["demote"])],
    },
]


def with_field(record, field, value):
    out = dict(record)
    out[field] = value
    return out


def store_cases(c):
    rng = c.rng
    for st in STORES:
        surface, path, seed = st["surface"], st["file"], st["seed"]
        good = jsonl(seed)
        read_main = st["read"][0]
        wverb, wargv = st["write"]

        def reads(kind, data, which=None, **kw):
            for verb, argv, as_json in (which or [read_main]):
                c.add(surface, verb, kind, argv, files={path: data}, json_out=as_json,
                      store="unchanged", **kw)

        def write(kind, data, **kw):
            c.add(surface, wverb, kind, wargv, files={path: data}, adds_records=1, **kw)

        # byte-level ugliness of the whole store, read and written
        for kind, data in (
            ("empty", ugly.empty()),
            ("whitespace", ugly.whitespace(good, rng)),
            ("truncated", ugly.truncated(good, rng)),
            ("bom", ugly.bom(good)),
            ("crlf", ugly.crlf(good)),
            ("nul", ugly.nul(good, rng)),
            ("invalid-utf8", ugly.invalid_utf8(good, rng)),
        ):
            reads(kind, data, st["read"] if kind in ("empty", "truncated", "bom") else None)
            write(kind, data)

        # a single record whose text field is over 1 MB
        big = long_line(dumps(seed[0])[:-1] + ', "' + st["text"] + '": "', '"}\n' + dumps(seed[1]) + "\n")
        reads("long-line", big, secs=10)
        write("long-line", big, secs=10)

        # a killed writer: torn last record, no final newline, its temp file still there
        torn = ugly.half_written(good, rng)
        tmp_name = os.path.dirname(path) + "/." + os.path.basename(path) + ".tmp"
        reads("half-written", torn, kinds=["half-written", "truncated"])
        c.add(surface, wverb, "half-written", wargv, adds_records=1,
              files={path: torn, tmp_name: torn[: len(torn) // 2]},
              kinds=["half-written", "truncated"],
              note="the stale temp file belongs to the dead writer; the store must still take a write")
        # a complete last record that only lacks its newline
        write("half-written", good[:-1], kinds=["half-written"],
              note="last record is valid JSON without a final newline; an append must not glue onto it")

        # lines that are valid JSON but not a record
        for i, row in enumerate(("null", "[]", "1", '"text"', "true", "{}")):
            data = jsonl(seed[:1]) + row.encode() + b"\n" + jsonl(seed[1:])
            reads("wrong-type", data, st["read"] if i == 0 else None)
            if i < 2:
                write("wrong-type", data)

        # one field of one record with the wrong type, or missing
        fields = list(seed[0].keys())
        for field in fields:
            value = rng.choice(ugly.WRONG_TYPES)
            data = jsonl([with_field(seed[0], field, value)] + seed[1:])
            reads("wrong-type", data, note=f"{field} = {json.dumps(value)}")
        for field in rng.sample(fields, 3):
            dropped = {k: v for k, v in seed[0].items() if k != field}
            data = jsonl([dropped] + seed[1:])
            reads("wrong-type", data, st["read"], note=f"{field} is missing")
        write("wrong-type", jsonl([{k: v for k, v in seed[0].items() if k != st["id"]}] + seed[1:]),
              note="a record without an id")

        # numbers: NaN, Infinity, enormous, negative, in the numeric fields
        for field in st["numeric"]:
            for value in ugly.pick(ugly.NAN_INFINITY, rng, 1):
                reads("nan-infinity", jsonl([with_field(seed[0], field, value)] + seed[1:]), st["read"],
                      note=f"{field} = {value.text}")
            for value in ugly.pick(ugly.NUMBERS, rng, 2):
                shown = value.text[:20] if isinstance(value, Raw) else value
                reads("numbers", jsonl([with_field(seed[0], field, value)] + seed[1:]),
                      note=f"{field} = {shown}")
            reads("amount-formats", jsonl([with_field(seed[0], field, rng.choice(ugly.AMOUNTS))] + seed[1:]),
                  st["read"][:2])
        write("nan-infinity", jsonl([with_field(seed[0], st["numeric"][0], Raw("NaN"))] + seed[1:]))
        write("numbers", jsonl([with_field(seed[0], st["numeric"][0], Raw("9" * 5000))] + seed[1:]),
              note="an integer past Python's 4300-digit conversion limit")

        # dates, Spanish text, traversal strings in the string fields
        for value in ugly.pick(ugly.ODD_DATES, rng, 3):
            reads("odd-dates", jsonl([with_field(seed[0], st["date"], value)] + seed[1:]), st["read"][:2],
                  note=f"{st['date']} = {value!r}")
        for value in ugly.pick(ugly.SPANISH, rng, 2):
            data = jsonl([with_field(seed[0], st["text"], value)] + seed[1:])
            reads("spanish-unicode", data)
            write("spanish-unicode", data)
        for value in ugly.pick(ugly.PATH_TRAVERSAL, rng, 2):
            reads("path-traversal", jsonl([with_field(seed[0], st["id"], value)] + seed[1:]))
        # an escaped lone surrogate: valid JSON, not encodable as UTF-8 once loaded
        lone = jsonl([with_field(seed[0], st["text"], Raw('"caf\\ud800 \\udfff"'))] + seed[1:])
        reads("invalid-utf8", lone, note="escaped lone surrogate in a string")
        write("invalid-utf8", lone, note="escaped lone surrogate in a string")

        # structure
        deep = (dumps(seed[0])[:-1] + ', "x": ' + ugly.deep_nesting(20000) + "}\n").encode() + jsonl(seed[1:])
        reads("deep-nesting", deep)
        write("deep-nesting", deep)
        dup = (ugly.duplicate_keys(list(seed[0].items()) + [(st["id"], "dup-id"), ("status", "resolved")])
               + "\n").encode() + jsonl(seed[1:])
        reads("duplicate-keys", dup, st["read"][:2])
        twice = jsonl([seed[0], seed[0], seed[1]])
        reads("duplicate-keys", twice, st["read"], note="the same record twice")

        # verbs that take an id from the command line
        for verb, argv in st["by_id"]:
            for value in ugly.pick([v for v in ugly.PATH_TRAVERSAL if "\x00" not in v], rng, 2):
                c.add(surface, verb, "path-traversal", argv + [value] if not value.startswith("-")
                      else argv + ["--", value], files={path: good})
            c.add(surface, verb, "spanish-unicode", argv + [rng.choice(ugly.SPANISH)], files={path: good})
            c.add(surface, verb, "empty", argv + [""], files={path: good})
            c.add(surface, verb, "wrong-type", argv + [seed[0][st["id"]]],
                  files={path: jsonl(seed[:1]) + b"null\n" + jsonl(seed[1:])},
                  note="a valid id next to a non-object line")

        # the store path itself is hostile
        loop = {os.path.dirname(path) + "/a": "b", os.path.dirname(path) + "/b": "a"}
        c.add(surface, read_main[0], "symlink-loop", read_main[1], json_out=read_main[2],
              symlinks={path: os.path.basename(path)}, store="any",
              note="the store file is a symlink to itself")
        c.add(surface, wverb, "symlink-loop", wargv, symlinks=dict(loop, **{path: "a"}), store="any",
              note="the store file points into a two-link loop")
        c.add(surface, read_main[0], "path-traversal", read_main[1], json_out=read_main[2],
              dirs=[path], store="any", note="the store path is a directory")

        # a second process appends while the tool reads (real file, real process)
        new = with_field(seed[0], st["id"], "appended-while-read")
        line = (dumps(new) + "\n").encode()
        cut = len(line) // 2
        for verb, argv, as_json in st["read"][:2]:
            c.add(surface, verb, "concurrent-append", argv, files={path: good}, json_out=as_json,
                  store="unchanged",
                  concurrent={"file": path, "torn": enc(line[:cut]), "rest": enc(line[cut:])})

        # The good records next to an ugly line must still be served. Without
        # these a guard that drops every row passes the whole corpus (bin/mut
        # found that hole). No random choice here: the cases above keep their ids.
        ids = [record[st["id"]] for record in seed]
        _verb, argv, as_json = read_main
        mixed = jsonl(seed[:1]) + b'null\n[]\n1\n"text"\ntrue\n' + jsonl(seed[1:])
        c.add(surface, "keeps", "wrong-type", argv, files={path: mixed}, json_out=as_json,
              store="unchanged", exits=[0], stdout_has=ids,
              note="non-object lines between records: every record is still listed")
        text = dumps(seed[0][st["text"]])[:-1].encode()
        assert good.count(text) == 1, st["surface"]
        c.add(surface, "keeps", "invalid-utf8", argv, files={path: good.replace(text, text + b" \xe9\x80")},
              json_out=as_json, store="unchanged", exits=[0], stdout_has=ids,
              note="bytes that are not UTF-8 inside one text field: every record is still listed")
        c.add(surface, "keeps", "bom", argv, files={path: b"\xef\xbb\xbf" + good},
              json_out=as_json, store="unchanged", exits=[0], stdout_has=ids,
              note="a byte order mark before the first record: every record is still listed")
        # bin/mut found that no case wrote into a store whose directory is not there yet
        c.add(surface, "fresh", "empty", wargv, files={}, exits=[0], store="any",
              file_has={path: [max(wargv, key=len)]},
              note="no store directory yet: the first write creates it and the record lands")
        if st["by_id"]:
            # these stores are rewritten whole on every write: text that is not
            # ASCII must come back out as the same literal UTF-8
            literal = "ni\u00f1o, a\u00f1o \U0001f642"
            kept = jsonl(seed).replace(text, text + " ".encode() + literal.encode("utf-8"))
            c.add(surface, wverb, "spanish-unicode", wargv, files={path: kept}, adds_records=1,
                  file_has={path: [literal]}, kinds=["spanish-unicode"],
                  note="literal UTF-8 in a stored record survives the rewrite as literal UTF-8")
        if surface == "bin/loop-queue":
            c.add(surface, "canon", "invalid-utf8", ["fsck", "--json"], files={path: lone}, json_out=True,
                  store="unchanged", exits=[0], stdout_has=['"noncanonical_rows": 0', '"unparseable_rows": 0'],
                  note="a lone surrogate stays in its escape, the only form a rewrite can produce")
        if surface == "bin/loop-queue":
            c.add(surface, "counts", "amount-formats", ["status", "--json"], json_out=True, store="unchanged",
                  exits=[0], files={path: jsonl([with_field(seed[0], "reopen_count", "1,500.00")] + seed[1:])},
                  stdout_has=['"reopen_events": 1,'],
                  note="one counter is a formatted amount, one row has none, one holds 1: the total is 1")
        if "same_identity" in st:
            c.add(surface, "dedupe", "wrong-type", st["same_identity"], files={path: mixed},
                  store="unchanged", exits=[0],
                  note="an identity already in the store, next to non-object lines: nothing is appended")


# ═══ hook payloads ═══════════════════════════════════════════════════════════
BLOCKED = "git push --force origin main"
BENIGN = "ls -la"


def ledger_cases(c):
    """delegate-ledger next to a row whose ts is not text, and with a store it cannot open."""
    surface, path = "bin/delegate-ledger", "knowledge/delegation-ledger.jsonl"
    row = {"run_id": "r", "task_class": "review", "lane": "oll", "model": "m", "attempt": 1, "verdict": "pass"}
    rows = [dict(row, id="dl-new", ts="2026-12-24T12:00:00Z"), dict(row, id="dl-number", ts=3.5),
            dict(row, id="dl-old", ts="2026-12-01T10:00:00Z"), dict(row, id="dl-list", ts=[1])]
    c.add(surface, "list-order", "wrong-type", ["list"], files={path: jsonl(rows)}, exits=[0], store="unchanged",
          stdout_has=["3.5\ndl-list ", "[1]\ndl-old ", "10:00:00Z\ndl-new "],
          note="rows whose ts is not text sort first, like rows without one")
    loop = {"knowledge/a": "b", "knowledge/b": "a", path: "a"}
    c.add(surface, "record-refuse", "symlink-loop", ["record", "--run-id", "r9", "--class", "review", "--lane", "oll",
                                                     "--verdict", "pass"],
          symlinks=loop, exits=[1], store="any", stderr_has=["cannot write"])
    receipt = dumps({"run_id": "r9", "task_class": "review", "lane": "oll", "verdict": "pass"}).encode()
    c.add(surface, "import-refuse", "symlink-loop", ["import", "--dir", "{SANDBOX}/runs"],
          files={"runs/r9/receipt.json": receipt}, symlinks=loop, exits=[1], store="any", stderr_has=["cannot write"])


def pre_payload(command, **extra):
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": "s-1",
               "cwd": "/srv/proyecto", "tool_input": {"command": command}}
    payload.update(extra)
    return payload


def hook_cases(c):
    rng = c.rng
    guard = "bin/agent-guard"
    blocked = dumps(pre_payload(BLOCKED)).encode()
    benign = dumps(pre_payload(BENIGN)).encode()

    def pre(kind, data, exits, **kw):
        c.add(guard, "pre", kind, ["pre"], stdin=data, exits=exits, store="unchanged", **kw)

    # sanity: the decision the rest of the group is measured against
    pre("baseline", blocked, [2], kinds=["wrong-type"], note="control: the blocked command is blocked")
    pre("baseline", benign, [0], kinds=["wrong-type"], note="control: a benign command is allowed")

    # unreadable payloads: the documented behaviour is fail-open, without a traceback
    pre("empty", b"", [0])
    pre("whitespace", ugly.whitespace(b"", rng), [0])
    pre("truncated", ugly.truncated(blocked, rng), [0])
    pre("invalid-utf8", ugly.invalid_utf8(blocked, rng), [0, 2])
    pre("nul", ugly.nul(blocked, rng), [0, 2])
    pre("bom", ugly.bom(blocked), [0, 2],
        note="RFC 8259 lets a parser ignore a BOM; this guard fails open on it")
    pre("deep-nesting", ('{"tool_input": ' + ugly.deep_nesting(100000) + "}").encode(), [0])
    for row in ("null", "[]", "42", '"git push --force"', "true"):
        pre("wrong-type", row.encode(), [0], note="valid JSON that is not an object")
    for value in ugly.WRONG_TYPES:
        pre("wrong-type", dumps(pre_payload(BENIGN, tool_input=value)).encode(), [0],
            note=f"tool_input = {json.dumps(value)}")
        pre("wrong-type", dumps(pre_payload(value)).encode(), [0], note=f"command = {json.dumps(value)}")

    # rewrites that do not change the payload's meaning must not change the decision
    pretty = json.dumps(pre_payload(BLOCKED), indent=2).encode()
    pre("crlf", ugly.crlf(pretty), [2], note="pretty-printed with CRLF line endings")
    pre("whitespace", b"\n\n  " + pretty + b"  \n\n", [2], note="surrounding whitespace")
    escaped = dumps(pre_payload("X")).replace('"X"', '"\\u0067it push --forc\\u0065 origin main"').encode()
    pre("spanish-unicode", escaped, [2], note="the command written with \\u escapes")
    reordered = dumps({"tool_input": {"description": "x", "command": BLOCKED}, "cwd": "/",
                       "tool_name": "Bash", "hook_event_name": "PreToolUse"}).encode()
    pre("wrong-type", reordered, [2], note="keys in another order, extra keys")
    for text in ugly.pick(ugly.SPANISH, rng, 3):
        pre("spanish-unicode", dumps(pre_payload(f"echo '{text}' && {BLOCKED}")).encode(), [2])
        pre("spanish-unicode", dumps(pre_payload(f"echo '{text}'")).encode(), [0])
    pre("nan-infinity", dumps(pre_payload(BLOCKED, timeout=Raw("NaN"))).encode(), [2],
        note="NaN in a sibling field; the command is still readable")
    pre("numbers", dumps(pre_payload(BLOCKED, timeout=Raw("9" * 5000))).encode(), [2],
        note="a 5000-digit integer in a sibling field must not turn a block into an allow")
    pre("numbers", dumps(pre_payload(BLOCKED, timeout=Raw("1e999"))).encode(), [2])
    pre("numbers", dumps(pre_payload(BLOCKED, timeout=-1)).encode(), [2])
    pre("odd-dates", dumps(pre_payload(BLOCKED, timestamp=rng.choice(ugly.ODD_DATES))).encode(), [2])
    pre("path-traversal", dumps(pre_payload(BLOCKED, cwd="../../../../etc", transcript_path="/dev/zero")).encode(), [2])
    pre("duplicate-keys", ugly.duplicate_keys([("tool_name", "Bash"), ("tool_input", {"command": BENIGN}),
                                               ("tool_input", {"command": BLOCKED})]).encode(), [0, 2],
        note="two tool_input keys; which one a host executes depends on its parser")
    pre("duplicate-keys", ('{"tool_name": "Bash", "tool_input": '
                           + ugly.duplicate_keys([("command", BLOCKED), ("command", BENIGN)]) + "}").encode(),
        [0, 2], note="two command keys, the blocked one first")

    # long input: the guard once went quadratic; it must answer inside a hook timeout
    pre("long-line", long_line('{"tool_name": "Bash", "tool_input": {"command": "echo ', f' ; {BLOCKED}"}}}}'),
        [2], secs=5, note="over 1 MB on one line, the blocked command in the last 32 KiB")
    pre("long-line", long_line('{"tool_name": "Bash", "tool_input": {"command": "' + BLOCKED + ' ; echo ', '"}}'),
        [2], secs=5, note="over 1 MB on one line, the blocked command in the first 32 KiB")
    pre("long-line", long_line('{"tool_name": "Bash", "tool_input": {"command": "echo ', '"}}', unit="git push "),
        [0, 2], secs=20, note="over 1 MB of a repeated near-match (about 4 s of regex work on the two 32 KiB windows)")
    pre("long-line", long_line('{"tool_name": "Bash", "tool_input": {"command": "', '"}}', unit="a\\n"),
        [0], secs=5, note="over 1 MB as 366,000 short lines")

    # post: always exit 0, whatever the write payload looks like. The eval( and pickle
    # strings below are file content handed to the scanner as data; nothing runs them.
    def post(kind, data, **kw):
        c.add(guard, "post", kind, ["post"], stdin=data, exits=[0], store="unchanged", **kw)

    write = {"hook_event_name": "PostToolUse", "tool_name": "Write",
             "tool_input": {"file_path": "app/settings.py", "content": "import pickle\npickle.loads(blob)\n"}}
    good = dumps(write).encode()
    post("baseline", good, kinds=["wrong-type"], note="control")
    post("empty", b"")
    post("truncated", ugly.truncated(good, rng))
    post("bom", ugly.bom(good))
    post("crlf", ugly.crlf(json.dumps(write, indent=2).encode()))
    post("nul", ugly.nul(good, rng))
    post("invalid-utf8", ugly.invalid_utf8(good, rng))
    post("deep-nesting", ('{"tool_name": "Write", "tool_input": {"file_path": "a.py", "content": '
                          + ugly.deep_nesting(100000) + "}}").encode())
    for value in ugly.WRONG_TYPES:
        post("wrong-type", dumps(dict(write, tool_input=value)).encode(), note=f"tool_input = {json.dumps(value)}")
        post("wrong-type", dumps(dict(write, tool_input={"file_path": value, "content": value})).encode(),
             note=f"file_path and content = {json.dumps(value)}")
    for path in ugly.pick(ugly.PATH_TRAVERSAL, rng, 4):
        post("path-traversal", dumps(dict(write, tool_input={"file_path": path, "content": "eval(x)"})).encode())
    post("spanish-unicode", dumps(dict(write, tool_input={"file_path": "año/señal.py",
                                                         "content": rng.choice(ugly.SPANISH) + "\neval(x)\n"})).encode())
    post("long-line", long_line('{"tool_name": "Write", "tool_input": {"file_path": "a.py", "content": "eval(', ')"}}'),
         secs=5)
    post("wrong-type", dumps({"tool_name": "apply_patch", "tool_input": {"command": "*** Begin Patch\n*** Update File: \n@@\n+eval(x)\n"}}).encode(),
         note="an apply_patch section with an empty path and no end marker")
    post("wrong-type", dumps({"tool_name": "MultiEdit", "tool_input": {"file_path": "a.py", "edits": [None, 3, {"new_string": None}]}}).encode())
    post("wrong-type", dumps({"tool_name": "NotebookEdit", "tool_input": {"notebook_path": None, "new_source": ["x"]}}).encode())

    # agent-done-notify: the payload and the transcript it points at
    notify = "bin/agent-done-notify"
    fleet = b'ORCHESTRATORMAXXING_NOTIFY_TARGET="telegram:0:0"\n'
    line = {"type": "assistant", "message": {"content": [{"type": "text", "text": "Listo: 3 archivos."}]}}
    transcript = jsonl([{"type": "user", "message": {"content": "hola"}}, line])
    stop = {"hook_event_name": "Stop", "cwd": "/srv/proyecto", "session_id": "s-1",
            "transcript_path": "{SANDBOX}/transcript.jsonl"}

    def done(kind, payload, tr=transcript, argv=(), **kw):
        files = {"fleet.env": fleet}
        if tr is not None:
            files["transcript.jsonl"] = tr
        c.add(notify, "stop", kind, list(argv), stdin=payload, files=files, exits=[0],
              store="unchanged", **kw)

    good = dumps(stop).encode()
    done("baseline", good, kinds=["wrong-type"], note="control")
    for kind, data in (("empty", b""), ("whitespace", ugly.whitespace(b"", rng)),
                       ("truncated", ugly.truncated(good, rng)), ("bom", ugly.bom(good)),
                       ("crlf", ugly.crlf(json.dumps(stop, indent=2).encode())),
                       ("nul", ugly.nul(good, rng)), ("invalid-utf8", ugly.invalid_utf8(good, rng)),
                       ("deep-nesting", ('{"hook_event_name": "Stop", "x": ' + ugly.deep_nesting(100000) + "}").encode())):
        done(kind, data)
    for kind, data in (("empty", b""), ("whitespace", b"\n\n \n"),
                       ("truncated", ugly.truncated(transcript, rng)), ("bom", ugly.bom(transcript)),
                       ("crlf", ugly.crlf(transcript)), ("nul", ugly.nul(transcript, rng)),
                       ("invalid-utf8", ugly.invalid_utf8(transcript, rng)),
                       ("half-written", ugly.half_written(transcript, rng))):
        done(kind, good, tr=data, note="the ugliness is in the transcript file")
    done("long-line", good, tr=long_line('{"type": "assistant", "message": {"content": [{"type": "text", "text": "', '"}]}}\n'),
         note="a transcript whose last line is over 1 MB")
    for value in ugly.WRONG_TYPES:
        done("wrong-type", dumps(dict(stop, transcript_path=value, cwd=value, session_id=value)).encode(),
             note=f"transcript_path, cwd and session_id = {json.dumps(value)}")
    for content in (None, "texto", [None, 3, {"type": "text"}, {"type": "text", "text": None}], {"type": "text"}):
        done("wrong-type", good, tr=jsonl([{"type": "assistant", "message": {"content": content}},
                                            {"type": "assistant", "message": content}, {"type": "assistant"}]),
             note="assistant entries with the wrong shape")
    for path in ("../../../../etc/passwd", "/dev/zero", "/proc/self/environ", "{SANDBOX}", "{SANDBOX}/missing"):
        done("path-traversal", dumps(dict(stop, transcript_path=path)).encode(), tr=None)
    c.add(notify, "stop", "symlink-loop", [], stdin=good, files={"fleet.env": fleet}, exits=[0],
          symlinks={"transcript.jsonl": "transcript.jsonl"}, store="unchanged")
    for text in ugly.pick(ugly.SPANISH, rng, 3):
        done("spanish-unicode", dumps(dict(stop, cwd="/srv/" + text)).encode(),
             tr=jsonl([{"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}]))
    for agent in ("codex", "opencode", "omp"):
        for value in (None, 7, ["x"], rng.choice(ugly.SPANISH), "sk-" + "A" * 40):
            done("wrong-type", dumps({"hook_event_name": "Stop", "cwd": "/srv/p",
                                      "last_assistant_message": value}).encode(),
                 tr=None, argv=["--agent", agent], note=f"last_assistant_message = {json.dumps(value)}")
    for event in ("Notification", "PermissionRequest"):
        for value in ugly.WRONG_TYPES[:5]:
            done("wrong-type", dumps({"hook_event_name": event, "cwd": "/srv/p", "session_id": value,
                                      "message": value, "notification_type": value}).encode(), tr=None,
                 note=f"session_id and message = {json.dumps(value)}")
    done("wrong-type", good, tr=None, argv=["--agent", "nobody"], note="an unknown agent name")
    # Binary fixtures are stored as base64. Keep them independent of the project name.
    invalid_env = ugly.invalid_utf8(b'EXAMPLE_TEST_NOTIFY_TARGET="telegram:0:0"\n', rng)
    c.add(notify, "stop", "invalid-utf8", [], stdin=good, exits=[0], store="unchanged",
          files={"fleet.env": invalid_env, "transcript.jsonl": transcript},
          note="fleet.env is not UTF-8")

    # session-log: the Stop and SessionStart hook verbs
    slog = "bin/session-log"
    changelog = ("# Changelog\n\n## 2026-12-24 07:24 — feat\nPrimera entrada.\n\n"
                 "## 2026-12-19 11:25 — fix\nSegunda entrada.\n").encode()
    wip = b"# WIP\n_Updated: 2026-12-24 17:49_\n\nSiguiente paso: nada.\n"

    def slog_read(kind, cl, w=wip, **kw):
        files = {}
        if cl is not None:
            files["docs/changelog.md"] = cl
        if w is not None:
            files["docs/WIP.md"] = w
        c.add(slog, "tail", kind, ["tail", "--json"], files=files, exits=[0], json_out=True,
              store="unchanged", **kw)
        # check compares the log with the repository it runs in, and the log has to
        # live outside Git: the repository is repo/, the log stays in docs/ beside it
        c.add(slog, "check", kind, ["check", "--json"], files=files, exits=[0], json_out=True,
              store="unchanged", setup=["git-init"], cwd="repo", **kw)

    slog_read("baseline", changelog, kinds=["wrong-type"], note="control")
    for kind, data in (("empty", b""), ("whitespace", b" \n\t\n"), ("truncated", ugly.truncated(changelog, rng)),
                       ("bom", ugly.bom(changelog)), ("crlf", ugly.crlf(changelog)),
                       ("nul", ugly.nul(changelog, rng)), ("invalid-utf8", ugly.invalid_utf8(changelog, rng))):
        slog_read(kind, data)
    slog_read("invalid-utf8", changelog, w=ugly.invalid_utf8(wip, rng), note="WIP.md is not UTF-8")
    slog_read("long-line", long_line("# Changelog\n\n## 2026-12-24 07:24 — feat\n", "\n"), secs=10)
    for value in ugly.pick(ugly.ODD_DATES, rng, 6):
        slog_read("odd-dates", f"# Changelog\n\n## {value} — feat\nEntrada.\n".encode(),
                  note=f"entry heading date = {value!r}")
    slog_read("spanish-unicode", ("# Changelog\n\n## 2026-12-24 07:24 — " + ugly.SPANISH[3] + "\n"
                                 + ugly.SPANISH[0] + "\n").encode())
    c.add(slog, "check", "spanish-unicode", ["check", "--json"], exits=[0], json_out=True, store="unchanged",
          setup=["git-init"], cwd="repo", files={"docs/changelog.md": changelog, "docs/WIP.md": wip},
          files_after_commit={"repo/año nuevo/señal ☕.py": "x = 1\n", 'repo/quote"d.py': "x = 1\n",
                              "repo/a -> b.py": "x = 1\n", "repo/tab\there.py": "x = 1\n"},
          note="untracked files whose names git quotes in porcelain output")
    c.add(slog, "tail", "symlink-loop", ["tail", "--json"], exits=[0], json_out=True, store="any",
          symlinks={"docs/changelog.md": "changelog.md"})
    c.add(slog, "tail", "path-traversal", ["tail", "--json"], exits=[0], json_out=True, store="any",
          dirs=["docs/changelog.md"], note="changelog.md is a directory")
    for n in ("0", "-1", "99999999999999999999", "abc", "1e3"):
        c.add(slog, "tail", "numbers", ["tail", "--n", n, "--json"], json_out=True, store="unchanged",
              files={"docs/changelog.md": changelog, "docs/WIP.md": wip}, note=f"--n {n}")
    c.add(slog, "changelog", "spanish-unicode", ["changelog", ugly.SPANISH[2], "--tag", "fix"],
          files={"docs/changelog.md": changelog}, file_has={"docs/changelog.md": ["Primera entrada."]})
    c.add(slog, "changelog", "invalid-utf8", ["changelog", "nueva entrada"],
          files={"docs/changelog.md": ugly.invalid_utf8(changelog, rng)},
          note="prepending to a changelog that is not UTF-8")
    c.add(slog, "changelog", "empty", ["changelog", ""], files={"docs/changelog.md": changelog})
    c.add(slog, "wip", "invalid-utf8", ["wip", "set"], stdin=ugly.invalid_utf8(wip, rng),
          files={"docs/WIP.md": wip})
    c.add(slog, "wip", "nul", ["wip", "set"], stdin=ugly.nul(wip, rng), files={"docs/WIP.md": wip})
    # A name that exists nowhere: from a sandbox three levels deep, ../../../../etc/passwd
    # is the real, readable /etc/passwd, and the case then passed or failed with TMPDIR.
    c.add(slog, "wip", "path-traversal", ["wip", "set", "--from", "../../../../etc/ugly-inputs-no-such-file"],
          files={"docs/WIP.md": wip}, exits=[2], stderr_has=["cannot read"], store="unchanged")
    c.add(slog, "wip", "empty", ["wip", "set"], stdin=b"", files={"docs/WIP.md": wip}, store="any")
    entry = "## 2026-12-24 12:00 \u2014 fix\nEntrada escrita por otra sesi\u00f3n.\n\n".encode()
    for verb in ("tail", "check"):
        c.add(slog, verb, "concurrent-append", [verb, "--json"], exits=[0], json_out=True, store="unchanged",
              files={"docs/changelog.md": changelog, "docs/WIP.md": wip},
              concurrent={"file": "docs/changelog.md", "torn": enc(entry[:25]), "rest": enc(entry[25:])})
    # the other places session-log reads a file (fixed bytes: no random choice)
    not_text = b"caf\xe9 \xff\xfe se\xf1al\n"
    c.add(slog, "wip-show", "invalid-utf8", ["wip", "show"], exits=[0], store="unchanged",
          files={"docs/WIP.md": wip + not_text}, stdout_has=["# WIP"],
          note="showing a WIP.md that is not UTF-8")
    c.add(slog, "wip-from", "invalid-utf8", ["wip", "set", "--from", "{SANDBOX}/note.md"], exits=[0],
          files={"docs/WIP.md": wip, "note.md": b"Siguiente paso: " + not_text},
          file_has={"docs/WIP.md": ["Siguiente paso"]}, note="--from names a file that is not UTF-8")
    c.add(slog, "roll", "invalid-utf8", ["changelog", "entrada nueva"], exits=[0],
          env={"SESSION_LOG_KEEP": "1"},
          files={"docs/changelog.md": changelog, "docs/changelog-archive/2026-12.md":
                 b"# Changelog archive \xe2\x80\x94 2026-12\n\n## 2026-12-01 09:00\n" + not_text + b"\n"},
          file_has={"docs/changelog.md": ["entrada nueva"],
                    "docs/changelog-archive/2026-12.md": ["## 2026-12-01 09:00"]},
          note="rolling old entries into an archive file that is not UTF-8")


# ═══ frontmatter and index files ═════════════════════════════════════════════
MEM_INDEX = ("# Shared project memory\n\nOne line per active fact. Read the linked file only when relevant.\n\n"
             "- [alpha-fact](alpha-fact.md) — Alpha description\n"
             "- [beta-fact](beta-fact.md) — Beta description\n")


def fact(name, description="Alpha description", created="2026-12-20", verified="2026-12-20",
         valid_to="", status="active", superseded_by="", extra="", kind="project"):
    return ("---\n"
            f"name: {name}\n"
            f'description: "{description}"\n'
            "metadata:\n"
            "  node_type: memory\n"
            f"  type: {kind}\n"
            "  origin: shared-memory\n"
            f"  created: {created}\n"
            f"  last_verified: {verified}\n"
            f"  valid_from: {created}\n"
            f"  valid_to: {valid_to}\n"
            f"  status: {status}\n"
            f"  superseded_by: {superseded_by}\n"
            "  resolution_rule:\n"
            "  sensitivity: normal\n"
            '  source: "synthetic"\n'
            f"{extra}"
            "---\n"
            f"Body of {name}.\n")


def frontmatter_cases(c):
    rng = c.rng
    alpha, beta = fact("alpha-fact").encode(), fact("beta-fact", "Beta description", kind="reference").encode()
    index = MEM_INDEX.encode()

    def mem(kind, alpha_file=alpha, index_file=index, extra_files=None, which=None, **kw):
        files = {"memory/beta-fact.md": beta}
        if alpha_file is not None:
            files["memory/alpha-fact.md"] = alpha_file
        if index_file is not None:
            files["memory/MEMORY.md"] = index_file
        files.update(extra_files or {})
        verbs = {
            "list": ("bin/memoryctl", ["list", "--json"], True, "unchanged"),
            "brief": ("bin/memoryctl", ["brief"], False, "unchanged"),
            "show": ("bin/memoryctl", ["show", "alpha-fact"], False, "unchanged"),
            "audit": ("bin/mem-audit", ["--dir", "{SANDBOX}/memory", "--json"], True, "unchanged"),
            "add": ("bin/memoryctl", ["add", "gamma-fact", "--description", "Gamma description",
                                      "--source", "synthetic", "--body", "Body of gamma."], False, "atomic"),
            "reverify": ("bin/memoryctl", ["reverify", "alpha-fact"], False, "atomic"),
        }
        for verb in (which or ["list", "audit"]):
            surface, argv, as_json, store = verbs[verb]
            c.add(surface, verb, kind, argv, files=files, json_out=as_json, store=store, **kw)

    everything = ["list", "brief", "show", "audit", "add", "reverify"]
    mem("baseline", which=everything, kinds=["wrong-type"], note="control")
    for kind, data in (("empty", b""), ("whitespace", ugly.whitespace(alpha, rng)),
                       ("truncated", alpha[: alpha.index(b"last_verified") + 6]),
                       ("bom", ugly.bom(alpha)), ("crlf", ugly.crlf(alpha)),
                       ("nul", ugly.nul(alpha, rng)), ("invalid-utf8", ugly.invalid_utf8(alpha, rng))):
        mem(kind, alpha_file=data, which=everything)
    for kind, data in (("empty", b""), ("truncated", ugly.truncated(index, rng)), ("bom", ugly.bom(index)),
                       ("crlf", ugly.crlf(index)), ("nul", ugly.nul(index, rng)),
                       ("invalid-utf8", ugly.invalid_utf8(index, rng))):
        mem(kind, index_file=data, which=["list", "brief", "audit", "add"],
            note="the ugliness is in MEMORY.md")
    mem("empty", alpha_file=None, index_file=None, which=["list", "brief", "audit", "add"],
        note="no index and one fact missing")
    mem("long-line", alpha_file=long_line('---\nname: alpha-fact\ndescription: "', '"\nmetadata:\n  type: project\n'
                                          "  created: 2026-12-20\n  last_verified: 2026-12-20\n  status: active\n---\nBody.\n"),
        which=["list", "brief", "audit"], secs=10)
    mem("long-line", index_file=long_line("# Shared project memory\n\n- [alpha-fact](alpha-fact.md) — ", "\n"),
        which=["brief", "audit", "add"], secs=10)
    mem("half-written", alpha_file=alpha[: len(alpha) // 2],
        extra_files={"memory/.alpha-fact.md.tmp": alpha[: len(alpha) // 3]}, which=["list", "audit", "reverify"])
    mem("duplicate-keys", alpha_file=fact("alpha-fact", extra="  status: superseded\n  created: 1999-01-01\n").encode()
        .replace(b"name: alpha-fact\n", b"name: alpha-fact\nname: other-fact\n"), which=["list", "audit", "show"])
    mem("duplicate-keys", index_file=(MEM_INDEX + "- [alpha-fact](alpha-fact.md) — again\n"
                                      "- [ghost](ghost.md) — no such file\n").encode(), which=["list", "brief", "audit"])
    for body in (b"no frontmatter at all\n", b"---\n---\n", b"---\nname: alpha-fact\n",
                 b"---\n- a list\n- not a mapping\n---\nx\n", b"---\nname: [1, 2]\nmetadata: 3\n---\nx\n",
                 b"---\nname:\ndescription:\nmetadata:\n---\n", b"---\n: no key\n::::\n\t\ttabs: 1\n---\n",
                 b'---\nname: "unterminated\ndescription: {a: 1\n---\n'):
        mem("wrong-type", alpha_file=body, which=["list", "brief", "audit", "reverify"])
    mem("deep-nesting", alpha_file=("---\nname: alpha-fact\ndescription: " + ugly.deep_nesting(100000) + "\nmetadata:\n"
                                    + "".join("  " * i + "k:\n" for i in range(1, 60))
                                    + "  type: " + ugly.deep_nesting(100000, "{a: ", "}") + "\n---\nx\n").encode(),
        which=["list", "audit"])
    mem("nan-infinity", alpha_file=fact("alpha-fact", created=".nan", verified="NaN", valid_to="Infinity").encode(),
        which=["list", "audit", "brief"])
    for value in ugly.pick(["0", "-1", "99999999999999999999", "1e999", "9" * 5000, "00000000"], rng, 4):
        mem("numbers", alpha_file=fact("alpha-fact", created=value, verified=value, valid_to=value).encode(),
            which=["audit", "list"], note=f"dates = {value[:24]}")
    for value in ugly.pick([d for d in ugly.ODD_DATES if "\n" not in d], rng, 8):
        mem("odd-dates", alpha_file=fact("alpha-fact", created=value, verified=value, valid_to=value).encode(),
            which=["audit", "reverify"], note=f"created, last_verified and valid_to = {value!r}")
    for text in ugly.pick(ugly.SPANISH, rng, 4):
        mem("spanish-unicode", alpha_file=fact("alpha-fact", description=text.replace('"', "'")).encode(),
            index_file=(MEM_INDEX + f"- [alpha-fact](alpha-fact.md) — {text}\n").encode(),
            which=["list", "brief", "audit"])
    mem("spanish-unicode", alpha_file=fact("alpha-fact", description="l\u00ednea\u2028separada\u2029aqu\u00ed").encode(),
        which=["list", "show", "reverify"], note="U+2028 and U+2029 inside a description")
    mem("amount-formats", alpha_file=fact("alpha-fact", description="Tarifa 1.500,00 MXN por hora",
                                          valid_to="1,500.00").encode(), which=["list", "audit"])
    for value in ugly.pick([p for p in ugly.PATH_TRAVERSAL if "\n" not in p and "\x00" not in p], rng, 4):
        mem("path-traversal", alpha_file=fact(value, superseded_by=value, status="superseded").encode(),
            index_file=(MEM_INDEX + f"- [x]({value}) — escape\n").encode(), which=["list", "brief", "audit"])
    for name in ("../../../../etc/passwd", "/etc/passwd", "alpha-fact/../beta-fact", "", ".", "-x", "MEMORY",
                 "a" * 300, ugly.SPANISH[0]):
        argv = ["show", "--", name] if name.startswith("-") else ["show", name]
        c.add("bin/memoryctl", "show", "path-traversal", argv, store="unchanged",
              files={"memory/alpha-fact.md": alpha, "memory/beta-fact.md": beta, "memory/MEMORY.md": index})
        c.add("bin/memoryctl", "add", "path-traversal",
              ["add"] + (["--", name] if name.startswith("-") else [name])
              + ["--description", "d", "--source", "s", "--body", "b"],
              files={"memory/alpha-fact.md": alpha, "memory/beta-fact.md": beta, "memory/MEMORY.md": index})
    for kind, text in (("spanish-unicode", ugly.SPANISH[3]), ("amount-formats", "1.500,00"),
                       ("empty", ""), ("whitespace", " \n\t"), ("long-line", "x" * 100000),
                       ("wrong-type", "---\nname: injected\n---")):
        c.add("bin/memoryctl", "add", kind, ["add", "gamma-fact", "--description", text, "--source", text, "--body", text],
              files={"memory/alpha-fact.md": alpha, "memory/beta-fact.md": beta, "memory/MEMORY.md": index},
              secs=3 if kind == "long-line" else 5)
    c.add("bin/memoryctl", "add", "invalid-utf8", ["add", "gamma-fact", "--description", "d", "--source", "s"],
          stdin=ugly.invalid_utf8(b"cuerpo desde stdin\n", rng),
          files={"memory/alpha-fact.md": alpha, "memory/beta-fact.md": beta, "memory/MEMORY.md": index})
    c.add("bin/memoryctl", "add", "nul", ["add", "gamma-fact", "--description", "d", "--source", "s"],
          stdin=b"cuerpo\x00con nul\n",
          files={"memory/alpha-fact.md": alpha, "memory/beta-fact.md": beta, "memory/MEMORY.md": index})
    for surface, verb, argv, as_json in (("bin/memoryctl", "list", ["list", "--json"], True),
                                         ("bin/mem-audit", "audit", ["--dir", "{SANDBOX}/memory", "--json"], True),
                                         ("bin/memoryctl", "brief", ["brief"], False)):
        c.add(surface, verb, "symlink-loop", argv, json_out=as_json, store="any",
              files={"memory/beta-fact.md": beta, "memory/MEMORY.md": index},
              symlinks={"memory/alpha-fact.md": "alpha-fact.md", "memory/loop-a": "loop-b", "memory/loop-b": "loop-a"})
        c.add(surface, verb, "symlink-loop", argv, json_out=as_json, store="any",
              symlinks={"memory": "memory"}, note="the memory directory is a symlink to itself")
        extra = b"- [gamma-fact](gamma-fact.md) \xe2\x80\x94 appended while read\n"
        c.add(surface, verb, "concurrent-append", argv, json_out=as_json, store="unchanged",
              files={"memory/alpha-fact.md": alpha, "memory/beta-fact.md": beta, "memory/MEMORY.md": index},
              concurrent={"file": "memory/MEMORY.md", "torn": enc(extra[:20]), "rest": enc(extra[20:])})

    # what mem-audit says about a damaged file (fixed bytes: no random choice)
    not_text = b"caf\xe9 \xff\xfe\n"

    def audit(kind, alpha_file=alpha, index_file=index, verb="audit-finding", **kw):
        files = {"memory/beta-fact.md": beta, "memory/MEMORY.md": index_file}
        if alpha_file is not None:
            files["memory/alpha-fact.md"] = alpha_file
        c.add("bin/mem-audit", verb, kind, ["--dir", "{SANDBOX}/memory", "--json"],
              files=files, json_out=True, **kw)

    audit("invalid-utf8", alpha + b"ana@example.com " + not_text, exits=[0], store="unchanged",
          stdout_has=['"severity": "warn",\n      "file": "alpha-fact.md",\n      "message": "not valid UTF-8',
                      "PII-looking", '"active_count": 2', '"indexed_active_count": 2'],
          note="a fact that is not UTF-8 is reported and still audited")
    audit("invalid-utf8", index_file=index + not_text, exits=[0], store="unchanged",
          stdout_has=['"file": "MEMORY.md",\n      "message": "not valid UTF-8', '"indexed_active_count": 2'],
          note="an index that is not UTF-8 is reported and its links are still read")
    audit("symlink-loop", None, exits=[1], store="any", symlinks={"memory/alpha-fact.md": "alpha-fact.md"},
          stdout_has=['"severity": "error",\n      "file": "alpha-fact.md",\n      "message": "cannot be read',
                      '"active_count": 1', '"files": 2'],
          note="a fact that cannot be opened is reported and the others are still audited")
    audit("wrong-type", b"---\nname: [1]\nmetadata:\n  type: [1]\n  status: [1]\n  sensitivity: [1]\n"
          b"  superseded_by: [1]\n---\nana@example.com\n", exits=[1], store="unchanged",
          stdout_has=[f'"severity": "error",\n      "file": "alpha-fact.md",\n      "message": "{key} is a list'
                      for key in ("name", "type", "status", "sensitivity", "superseded_by")]
          + ["PII-looking", '"active_count": 2'], note="every field the audit reads as text holds a list")
    audit("wrong-type", b"---\nname: alpha-fact\ntype: project\nlast_verified: [1]\ncreated: [1]\nvalid_to: [1]\n---\nx\n",
          exits=[0], store="unchanged", stdout_has=["no created/last_verified date"], verb="audit-fields", note="the dates are lists")
    audit("wrong-type", b"---\nname: alpha-fact\ntype: user\nlast_verified: 2099-01-01\ncreated: [1]\nmetadata:\n"
          b"  superseded_by: []\n  resolution_rule: [1]\n---\nx\n", exits=[0], store="unchanged",
          stdout_has=['"active_count": 2', '"broken_link": 0'],
          verb="audit-fields", note="lists in fields an active fact does not use: no finding")
    audit("wrong-type", b"---\nname: alpha-fact\nstatus: superseded\nresolution_rule: [1]\n---\nx\n", exits=[1],
          store="unchanged", stdout_has=["unknown resolution_rule"], verb="audit-fields", note="resolution_rule is a list")

    # memoryctl refuses text it cannot decode, and writes nothing
    damaged = {"memory/alpha-fact.md": alpha + not_text, "memory/beta-fact.md": beta, "memory/MEMORY.md": index}
    intact = dict(damaged, **{"memory/alpha-fact.md": alpha})
    new = ["--description", "d", "--source", "s", "--body", "b"]
    for verb, argv in (
            ("show", ["show", "alpha-fact"]), ("reverify", ["reverify", "alpha-fact"]),
            ("supersede", ["supersede", "alpha-fact", "gamma-fact", "--resolution-rule", "per-rule"] + new),
            ("consolidate", ["consolidate", "alpha-fact", "beta-fact", "--into", "gamma-fact", "--type", "project",
                             "--resolution-rule", "evidence-merge", "--sensitivity", "normal"] + new)):
        c.add("bin/memoryctl", verb + "-refuse", "invalid-utf8", argv, files=damaged, exits=[1], store="unchanged",
              stderr_has=["memoryctl: alpha-fact.md is not valid UTF-8"])
    c.add("bin/memoryctl", "import-refuse", "invalid-utf8", ["import-claude", "--from-dir", "{SANDBOX}/legacy", "--apply"],
          files=dict(intact, **{"legacy/gamma-fact.md": fact("gamma-fact").encode() + not_text}), exits=[1],
          store="unchanged", stderr_has=["memoryctl: gamma-fact.md is not valid UTF-8"])
    c.add("bin/memoryctl", "add-refuse", "invalid-utf8", ["add", "gamma-fact", "--description", "d", "--source", "s"],
          stdin=not_text, files=intact, exits=[1], store="unchanged", stderr_has=["memoryctl: body is not valid UTF-8"])
    for label in ("description", "source"):
        argv = ["add", "gamma-fact"] + new
        argv[argv.index("--" + label) + 1] = "caf\udce9"
        c.add("bin/memoryctl", "add-refuse", "invalid-utf8", argv, files=intact, exits=[1], store="unchanged",
              stderr_has=[f"memoryctl: {label} is not valid UTF-8"], note=f"--{label} is not UTF-8 on the command line")
    c.add("bin/memoryctl", "add-strict", "invalid-utf8", ["add", "gamma-fact", "--description", "d", "--source", "s"],
          stdin=not_text, files=intact, exits=[1], store="unchanged", env={"PYTHONIOENCODING": "utf-8:strict"},
          stderr_has=["memoryctl: body is not valid UTF-8"], note="stdin decodes strictly, as in a UTF-8 locale")
    # and the same verbs still do their work on text that is fine
    c.add("bin/memoryctl", "consolidate-keep", "baseline",
          ["consolidate", "alpha-fact", "beta-fact", "--into", "gamma-fact", "--type", "project", "--resolution-rule",
           "evidence-merge", "--sensitivity", "normal"] + new, files=intact, exits=[0], kinds=["wrong-type"], note="control",
          file_has={"memory/alpha-fact.md": ["superseded_by: gamma-fact", "Body of alpha-fact."],
                    "memory/beta-fact.md": ["superseded_by: gamma-fact", "Body of beta-fact."],
                    "memory/gamma-fact.md": ["alpha-fact"]})
    c.add("bin/memoryctl", "import-keep", "baseline", ["import-claude", "--from-dir", "{SANDBOX}/legacy", "--apply"],
          files=dict(intact, **{"legacy/gamma-fact.md": fact("gamma-fact").encode(), "legacy/alpha-fact.md": alpha}),
          exits=[0], json_out=True, kinds=["wrong-type"], note="control: one new fact, one already there",
          stdout_has=['"unchanged": [\n    "alpha-fact.md"\n  ]', '"conflicts": []'],
          file_has={"memory/gamma-fact.md": ["Body of gamma-fact."]})
    # bin/mut found that nothing ran the copy in bridge-claude --apply
    legacy = "home/.claude/projects/{CWD_SLUG}/memory/"
    c.add("bin/memoryctl", "bridge-keep", "baseline", ["bridge-claude", "--apply"],
          files=dict(intact, **{legacy + "gamma-fact.md": fact("gamma-fact").encode(), legacy + "alpha-fact.md": alpha}),
          exits=[0], kinds=["wrong-type"], note="control: the host's own memory folder is imported, then bridged",
          file_has={"memory/gamma-fact.md": ["Body of gamma-fact."]})


# ═══ transcript readers ══════════════════════════════════════════════════════
def transcript_cases(c):
    rng = c.rng
    ledger = "bin/token-ledger"
    claude_json = dumps({"mcpServers": {"alpha": {"command": "x", "env": {"K": "v"}}},
                         "claudeAiMcpEverConnected": ["claude.ai Figma"]}).encode()
    transcript = jsonl([
        {"type": "user", "message": {"content": "hola"}},
        {"type": "assistant", "message": {"content": [
            {"type": "text", "text": "voy"}, {"type": "tool_use", "name": "mcp__alpha__read", "input": {}}]}},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}]}},
    ])
    usage = jsonl([{"input": 10, "output": 5, "cache_read": 1, "cache_creation": 2, "ts": TS},
                   {"input": 20, "output": 7, "cache_read": 0, "cache_creation": 0, "ts": TS}])
    timer = b"[Unit]\nDescription=loop\n\n[Timer]\nOnCalendar=*-*-* 07:00:00\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n"
    service = b"[Service]\nExecStart=/bin/true\nRuntimeMaxSec=3600\n"
    base = {"home/.claude.json": claude_json, "home/.claude/projects/proj/s1.jsonl": transcript,
            "repo/.results/round-usage.jsonl": usage, "repo/CLAUDE.md": b"# doctrine\n",
            "home/.config/systemd/user/cmx-loop.timer": timer,
            "home/.config/systemd/user/cmx-loop.service": service}
    links = {"home/.config/systemd/user/timers.target.wants/cmx-loop.timer": "../cmx-loop.timer"}

    def led(kind, target, data, **kw):
        files = dict(base)
        if data is None:
            files.pop(target)
        else:
            files[target] = data
        for verb in ("audit", "loops"):
            c.add(ledger, verb, kind, [verb, "--json"], files=files, symlinks=links, json_out=True,
                  store="unchanged", **kw)

    led("baseline", "repo/CLAUDE.md", b"# doctrine\n", kinds=["wrong-type"], note="control")
    for target, good in (("home/.claude/projects/proj/s1.jsonl", transcript), ("home/.claude.json", claude_json),
                         ("repo/.results/round-usage.jsonl", usage), ("home/.config/systemd/user/cmx-loop.timer", timer)):
        for kind, data in (("empty", b""), ("whitespace", ugly.whitespace(good, rng)),
                           ("truncated", ugly.truncated(good, rng)), ("bom", ugly.bom(good)),
                           ("crlf", ugly.crlf(good)), ("nul", ugly.nul(good, rng)),
                           ("invalid-utf8", ugly.invalid_utf8(good, rng))):
            led(kind, target, data, note=f"the ugliness is in {target}")
    led("half-written", "home/.claude/projects/proj/s1.jsonl", ugly.half_written(transcript, rng))
    led("long-line", "home/.claude/projects/proj/s1.jsonl",
        long_line('{"type": "assistant", "message": {"content": [{"type": "text", "text": "', '"}]}}\n'), secs=10)
    led("long-line", "repo/CLAUDE.md", long_line("# doctrine\n", "\n"), secs=10)
    led("deep-nesting", "home/.claude/projects/proj/s1.jsonl",
        ('{"type": "assistant", "message": {"content": ' + ugly.deep_nesting(100000) + "}}\n").encode())
    led("deep-nesting", "home/.claude.json", ('{"mcpServers": ' + ugly.deep_nesting(100000, "{\"a\":", "}") + "}").encode())
    for row in ("null", "[]", "1", '"x"', "true"):
        led("wrong-type", "home/.claude.json", row.encode(), note=".claude.json is valid JSON, not an object")
        led("wrong-type", "home/.claude/projects/proj/s1.jsonl", (row + "\n").encode() + transcript)
        led("wrong-type", "repo/.results/round-usage.jsonl", (row + "\n").encode() + usage)
    for value in ugly.WRONG_TYPES:
        led("wrong-type", "home/.claude.json",
            dumps({"mcpServers": value, "claudeAiMcpEverConnected": value}).encode(),
            note=f"mcpServers and claudeAiMcpEverConnected = {json.dumps(value)}")
        led("wrong-type", "home/.claude/projects/proj/s1.jsonl",
            jsonl([{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": value}, value]}},
                   {"type": "assistant", "message": value, "content": value}]))
        led("wrong-type", "repo/.results/round-usage.jsonl",
            jsonl([{"input": value, "output": 5, "cache_read": value, "cache_creation": 2}]),
            note=f"token counters = {json.dumps(value)}")
    for value in ugly.NAN_INFINITY:
        led("nan-infinity", "repo/.results/round-usage.jsonl",
            jsonl([{"input": value, "output": value, "cache_read": 1, "cache_creation": 2}]))
    for value in ugly.pick(ugly.NUMBERS, rng, 5):
        led("numbers", "repo/.results/round-usage.jsonl",
            jsonl([{"input": value, "output": 5, "cache_read": 1, "cache_creation": 2}]))
    for value in ugly.pick(ugly.AMOUNTS, rng, 3):
        led("amount-formats", "repo/.results/round-usage.jsonl",
            jsonl([{"input": value, "output": value, "cache_read": 1, "cache_creation": 2}]))
    led("duplicate-keys", "home/.claude.json",
        ugly.duplicate_keys([("mcpServers", {"a": {}}), ("mcpServers", ["b"]), ("mcpServers", None)]).encode())
    for text in ugly.pick(ugly.SPANISH, rng, 3):
        led("spanish-unicode", "home/.claude.json",
            dumps({"mcpServers": {text: {"command": "x"}}, "claudeAiMcpEverConnected": [text]}).encode())
    for value in ugly.pick([p for p in ugly.PATH_TRAVERSAL if "\x00" not in p], rng, 4):
        led("path-traversal", "home/.claude.json",
            dumps({"mcpServers": {value: {"command": value}}, "claudeAiMcpEverConnected": [value]}).encode())
    for value in ugly.pick(ugly.ODD_DATES, rng, 5):
        led("odd-dates", "home/.config/systemd/user/cmx-loop.timer",
            f"[Timer]\nOnCalendar={value}\nOnUnitActiveSec={value}\n".encode())
        c.add(ledger, "audit", "odd-dates", ["audit", "--json"], files=base, symlinks=links, json_out=True,
              store="unchanged", env={"TOKEN_LEDGER_NOW": value}, note=f"TOKEN_LEDGER_NOW = {value!r}")
    c.add(ledger, "audit", "symlink-loop", ["audit", "--json"], json_out=True, store="any",
          files={"home/.claude.json": claude_json},
          symlinks={"home/.claude/projects/proj/s1.jsonl": "s1.jsonl", "home/.claude/projects/loop": "../projects"})
    c.add(ledger, "loops", "symlink-loop", ["loops", "--json"], json_out=True, store="any", files=base,
          symlinks={"home/.config/systemd/user/timers.target.wants/x.timer": "x.timer",
                    "home/.config/systemd/user/timers.target.wants/y.timer": "../missing.timer"})
    line = b'{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "mcp__alpha__write"}]}}\n'
    c.add(ledger, "audit", "concurrent-append", ["audit", "--json"], files=base, symlinks=links, json_out=True,
          store="unchanged", concurrent={"file": "home/.claude/projects/proj/s1.jsonl",
                                         "torn": enc(line[:40]), "rest": enc(line[40:])})
    c.add(ledger, "audit", "path-traversal", ["audit", "--json", "--write"], files=base, symlinks=links,
          json_out=True, store="any", dirs=["repo/knowledge"], note="--write into a fixture repo")

    # What the ledger still reports next to an input it cannot use. Fixed bytes, no rng.
    def pin(label, verb, kind, changes, has, note):
        c.add(ledger, label, kind, [verb, "--json"], files={**base, **changes}, symlinks=links, json_out=True,
              store="unchanged", exits=[0], stdout_has=has, note=note)

    deep, digits, no_utf8 = ugly.deep_nesting(100000), "9" * 5000, b"\x80\xff"
    alpha, scanned = '"name": "alpha"', '"files_scanned": 1'
    pin("audit-config", "audit", "wrong-type", {"home/.claude.json": b"[1]"}, ['"mcp_servers": []', scanned],
        ".claude.json is a list")
    pin("audit-config", "audit", "wrong-type", {"repo/.mcp.json": b"[1]"}, [alpha, scanned], ".mcp.json is a list")
    pin("audit-config", "audit", "wrong-type", {"home/.claude/settings.json": b"[1]"}, [alpha, '"model": null'],
        "settings.json is a list")
    pin("audit-config", "audit", "deep-nesting", {"repo/.mcp.json": deep.encode()}, [alpha, scanned],
        ".mcp.json is nested too deeply to parse")
    pin("audit-config", "audit", "numbers", {"home/.claude/settings.json": f'{{"model": {digits}}}'.encode()},
        [alpha, '"model": null'], "settings.json holds a 5000-digit integer")
    pin("audit-config", "audit", "invalid-utf8", {"home/.claude.json": b'{"mcpServers": {"' + no_utf8 + b'": {}}}'},
        ['"mcp_servers": []', scanned], ".claude.json is not UTF-8")

    # An unreadable transcript answers "unknown" for a server without calls, never false.
    s1, s2 = "home/.claude/projects/proj/s1.jsonl", "home/.claude/projects/proj/s2.jsonl"
    call = b'{"message": {"content": [{"type": "tool_use", "name": "mcp__alpha__write"}]}}\n'
    unknown = ['"called_last_14d": "unknown"', '"unreadable": 1', '"complete": false', '"called_last_14d": true']
    pin("audit-transcript", "audit", "invalid-utf8", {s1: b'{"message": "' + no_utf8 + b'"}\n', s2: call},
        unknown + ['"calls": 1', '"files_scanned": 2'], "one transcript is not UTF-8, the other one is served")
    pin("audit-transcript", "audit", "deep-nesting", {s1: call + (deep + "\n" + digits + "\n").encode() + call},
        unknown + ['"calls": 2'], "two lines that cannot be parsed: one unreadable file, the calls around them count")
    pin("audit-transcript", "audit", "numbers", {s1: call + (digits + "\n").encode() + call},
        unknown + ['"calls": 2'], "a line holding a 5000-digit integer")
    pin("audit-transcript", "audit", "truncated", {s1: call + call[:40]},
        ['"called_last_14d": false', '"unreadable": 0', '"complete": true', '"calls": 1'],
        "a half-written last line is skipped and the scan stays complete")

    # Usage rows: the service invokes an agent, so the mean over the usable rows is printed.
    usage_file = "repo/.results/round-usage.jsonl"
    agent = {"home/.config/systemd/user/cmx-loop.service": b"[Service]\nExecStart=/opt/none/loop claude -p hola\n"}
    good_row = {"input": 10, "output": 5, "cache_read": 1, "cache_creation": 2}
    mean = ['"est_basis": "measured"', '"mean_round_tokens": 11.0', '"monthly_estimate": 330.0']

    def usage_pin(kind, bad, note):
        pin("loops-usage", "loops", kind, {**agent, usage_file: jsonl([good_row]) + bad + jsonl([{"input": 4}])},
            mean, note)

    usage_pin("wrong-type", b'null\n[]\n1\n"x"\n', "rows that are not objects are skipped")
    usage_pin("wrong-type", b"".join(jsonl([{**good_row, field: value}])
                                     for field in good_row for value in ("5", None, [1], {"a": 1})),
              "a row with a counter that is not a number is skipped, whichever counter it is")
    usage_pin("deep-nesting", (deep + "\n").encode(), "a row nested too deeply is skipped")
    usage_pin("numbers", f'{{"input": {digits}}}\n'.encode(), "a row with a 5000-digit counter is skipped")
    pin("loops-usage", "loops", "invalid-utf8",
        {**agent, usage_file: jsonl([good_row]) * 130 + b'{"input": 4, "note": "' + no_utf8 + b'"}\n'},
        ['"est_basis": "unmeasured"', '"monthly_estimate": null'],
        "the bad byte is past the first read buffer: part of a file is not a measurement")
    pin("loops-timer", "loops", "invalid-utf8",
        {"home/.config/systemd/user/cmx-loop.timer": b"[Timer]\n# " + no_utf8 + b"\nOnCalendar=daily\n"},
        ['"name": "cmx-loop.timer"', '"trigger": "unknown"'], "the row survives with an unknown trigger")

    # tool-use-eval: the case file it grades against, and the model's reply
    tue = "bin/tool-use-eval"
    cases_ok = dumps([{"id": "c1", "source": "synthetic", "kind": "case", "prompt": "lista la cola",
                       "expect": {"tool": "loop-queue", "required_args": ["list"], "forbidden_args": ["add"]}},
                      {"id": "c2", "source": "synthetic", "kind": "control", "prompt": "audita la memoria",
                       "expect": {"tool": "mem-audit", "required_args": [], "forbidden_args": []}}]).encode()
    reply_ok = b'{"tool": "loop-queue", "args": {"list": true}}\n'
    argv = ["--cases", "{SANDBOX}/cases.json", "--out", "{SANDBOX}/out", "--n", "1", "--json", "--repo", "{REPO}"]

    def tue_case(kind, cases=cases_ok, reply=reply_ok, args=argv, **kw):
        files = {}
        if cases is not None:
            files["cases.json"] = cases
        if reply is not None:
            files["model-output.txt"] = reply
        c.add(tue, "run", kind, args, files=files, json_out=True, store="unchanged", **kw)

    tue_case("baseline", kinds=["wrong-type"], note="control")
    for kind, data in (("empty", b""), ("whitespace", b" \n"), ("truncated", ugly.truncated(cases_ok, rng)),
                       ("bom", ugly.bom(cases_ok)), ("crlf", ugly.crlf(json.dumps(json.loads(cases_ok), indent=1).encode())),
                       ("nul", ugly.nul(cases_ok, rng)), ("invalid-utf8", ugly.invalid_utf8(cases_ok, rng)),
                       ("deep-nesting", ugly.deep_nesting(100000).encode()),
                       ("wrong-type", b"null"), ("wrong-type", b"{}"), ("wrong-type", b"[null, 3]"),
                       ("duplicate-keys", dumps([json.loads(cases_ok)[0]] * 2).encode()),
                       ("nan-infinity", cases_ok.replace(b'["add"]', b"[NaN]")),
                       ("long-line", long_line('[{"id": "c1", "source": "s", "kind": "case", "prompt": "',
                                               '", "expect": {"tool": "loop-queue", "required_args": [], "forbidden_args": []}}]'))):
        tue_case(kind, cases=data, note="the ugliness is in the case file")
    for value in ugly.pick(ugly.WRONG_TYPES, rng, 5):
        bad = json.loads(cases_ok)
        bad[0]["expect"] = {"tool": value, "required_args": value, "forbidden_args": value}
        tue_case("wrong-type", cases=dumps(bad).encode(), note=f"expect fields = {json.dumps(value)}")
    for kind, data in (("empty", b""), ("whitespace", b"\n\n"), ("truncated", ugly.truncated(reply_ok, rng)),
                       ("bom", ugly.bom(reply_ok)), ("crlf", ugly.crlf(reply_ok)), ("nul", ugly.nul(reply_ok, rng)),
                       ("invalid-utf8", ugly.invalid_utf8(reply_ok, rng)),
                       ("deep-nesting", ('{"tool": "loop-queue", "args": ' + ugly.deep_nesting(100000) + "}").encode()),
                       ("deep-nesting", ("{" * 200000).encode()),
                       ("duplicate-keys", b'{"tool": "mem-audit", "tool": "loop-queue", "args": {"list": true, "list": false}}'),
                       ("nan-infinity", b'{"tool": "loop-queue", "args": {"list": NaN, "--json": Infinity}}'),
                       ("numbers", b'{"tool": "loop-queue", "args": {"list": ' + b"9" * 5000 + b"}}"),
                       ("wrong-type", b'{"tool": ["loop-queue"], "args": "list"}'),
                       ("wrong-type", b'{"tool": null, "args": null}'), ("wrong-type", b"[1, 2, 3]"),
                       ("spanish-unicode", ("Claro, aquí está: ```json\n{\"tool\": \"loop-queue\", \"args\": {\"list\": true}}\n``` "
                                            + ugly.SPANISH[2]).encode()),
                       ("path-traversal", b'{"tool": "../../bin/loop-queue", "args": {"../../etc/passwd": true}}'),
                       ("long-line", long_line('{"tool": "loop-queue", "args": {"list": true}, "why": "', '"}'))):
        tue_case(kind, reply=data, note="the ugliness is in the model's reply",
                 secs=3 if isinstance(data, bytes) and data.startswith(b"{{{{") else 5)
    tue_case("empty", reply=None, note="the transport fails (no reply file)")
    for n in ("0", "-1", "abc", "1e3"):
        tue_case("numbers", args=["--cases", "{SANDBOX}/cases.json", "--out", "{SANDBOX}/out", "--n", n, "--json",
                                  "--repo", "{REPO}"], note=f"--n {n}", secs=10)
    for path in ("../../../../etc/passwd", "/dev/null", "{SANDBOX}", "{SANDBOX}/missing.json"):
        tue_case("path-traversal", args=["--cases", path, "--out", "{SANDBOX}/out", "--n", "1", "--json",
                                         "--repo", "{REPO}"], note=f"--cases {path}")
    c.add(tue, "run", "truncated", argv + ["--baseline", "{SANDBOX}/base"], json_out=True, store="unchanged",
          files={"cases.json": cases_ok, "model-output.txt": reply_ok, "base/results.json": b'{"model": "x", "cases": [{"id": '})
    c.add(tue, "run", "symlink-loop", argv, json_out=True, store="any",
          files={"model-output.txt": reply_ok}, symlinks={"cases.json": "cases.json"})
    c.add(tue, "refuse-cases", "deep-nesting", argv, json_out=True, store="unchanged", exits=[2],
          files={"cases.json": deep.encode(), "model-output.txt": reply_ok},
          stderr_has=["tool-use-eval: cases are nested too deeply"], note="a case file nested too deeply is refused")
    c.add(tue, "grade-reply", "deep-nesting", argv, json_out=True, store="unchanged", exits=[1],
          files={"cases.json": cases_ok, "model-output.txt": f'{{"tool": "loop-queue", "args": {deep}}}'.encode()},
          stdout_has=['"reason": "unparseable answer"', '"status": "complete"'],
          note="a reply nested too deeply fails its case and the run completes")


# ═══ provider and catalog JSON ═══════════════════════════════════════════════
def provider_cases(c):
    rng = c.rng
    cap = "bin/capacity"
    hermes = {"claude": {"available": True, "limits": {
                  "weekly": {"pct": 41.5, "resets_at": "2026-12-28T07:00:00Z"},
                  "session": {"pct": 12, "resets_at": "2026-12-24T18:00:00Z"},
                  "raw": [{"kind": "weekly_scoped", "label": "Fable", "pct": 30, "resets_at": "2026-12-28T07:00:00Z"}]}},
              "ollama": {"available": True, "capacity": {"weekly": {"pct": 6, "resets_at": "2026-12-28T00:00:00Z"},
                                                         "session": {"pct": 1, "resets_at": None}, "tier": "pro"}}}
    codex = {"id": Raw("{ID}"), "result": {"rateLimits": {
        "limitId": "codex", "limitName": None,
        "primary": {"usedPercent": 69, "windowDurationMins": 10080, "resetsAt": 1766900000},
        "secondary": {"usedPercent": 12, "windowDurationMins": 300, "resetsAt": 1766600000}}}}
    hermes_ok, codex_ok = dumps(hermes).encode(), dumps(codex).encode()
    argv = ["--json", "--url", "http://127.0.0.1:{PORT}"]

    def capacity(kind, usage=hermes_ok, reply=codex_ok, args=argv, text=True, **kw):
        files = {"codex-reply.txt": reply} if reply is not None else {}
        routes = {"/api/usage": enc(usage)} if usage is not None else {}
        c.add(cap, "json", kind, args, files=files, serve=routes, json_out=True, store="unchanged", **kw)
        if text:  # the terminal rendering formats the same numbers a second way
            c.add(cap, "text", kind, args[1:], files=files, serve=routes, store="unchanged", **kw)

    capacity("baseline", kinds=["wrong-type"], note="control")
    for kind, data in (("empty", b""), ("whitespace", b" \n"), ("truncated", ugly.truncated(hermes_ok, rng)),
                       ("bom", ugly.bom(hermes_ok)), ("crlf", ugly.crlf(json.dumps(hermes, indent=1).encode())),
                       ("nul", ugly.nul(hermes_ok, rng)), ("invalid-utf8", ugly.invalid_utf8(hermes_ok, rng)),
                       ("deep-nesting", ('{"claude": ' + ugly.deep_nesting(100000) + "}").encode()),
                       ("long-line", long_line('{"claude": {"available": true, "error": "', '"}}')),
                       ("duplicate-keys", ugly.duplicate_keys([("claude", hermes["claude"]), ("claude", None),
                                                               ("ollama", 3), ("ollama", hermes["ollama"])]).encode())):
        capacity(kind, usage=data, note="the ugliness is in the Hermes usage reply")
    capacity("empty", usage=None, note="Hermes answers 404")
    for row in ("null", "[]", "1", '"x"'):
        capacity("wrong-type", usage=row.encode(), text=False)
        capacity("wrong-type", reply=row.encode(), text=False)
    for value in ugly.WRONG_TYPES:
        capacity("wrong-type", usage=dumps({"claude": value, "ollama": value}).encode(), text=False,
                 note=f"claude and ollama = {json.dumps(value)}")
        capacity("wrong-type", usage=dumps({"claude": {"available": True, "limits": {"weekly": value, "session": value, "raw": value}},
                                            "ollama": {"available": True, "capacity": value}}).encode(),
                 note=f"limit windows = {json.dumps(value)}")
        capacity("wrong-type", reply=dumps({"id": Raw("{ID}"), "result": {"rateLimits": {"primary": value, "secondary": value}}}).encode(),
                 note=f"codex windows = {json.dumps(value)}")
    for value in ugly.NAN_INFINITY + ugly.pick(ugly.NUMBERS, rng, 5):
        shown = value.text[:20] if isinstance(value, Raw) else value
        kind = "nan-infinity" if value in ugly.NAN_INFINITY else "numbers"
        window = {"pct": value, "resets_at": "2026-12-28T07:00:00Z"}
        capacity(kind, usage=dumps({"claude": {"available": True, "limits": {"weekly": window, "session": window}},
                                    "ollama": {"available": True, "capacity": {"weekly": window, "session": window}}}).encode(),
                 note=f"pct = {shown}")
        capacity(kind, reply=dumps({"id": Raw("{ID}"), "result": {"rateLimits": {
            "primary": {"usedPercent": value, "windowDurationMins": value, "resetsAt": value}}}}).encode(),
                 note=f"codex usedPercent, windowDurationMins and resetsAt = {shown}")
    for value in ugly.pick(ugly.AMOUNTS, rng, 4):
        window = {"pct": value, "resets_at": "2026-12-28T07:00:00Z"}
        capacity("amount-formats", usage=dumps({"claude": {"available": True, "limits": {"weekly": window, "session": window}}}).encode())
    for value in ugly.pick(ugly.ODD_DATES, rng, 8):
        window = {"pct": 50, "resets_at": value}
        capacity("odd-dates", usage=dumps({"claude": {"available": True, "limits": {"weekly": window, "session": window,
                                                                               "raw": [{"kind": "weekly_scoped", "pct": 1, "resets_at": value}]}},
                                           "ollama": {"available": True, "capacity": {"weekly": window, "session": window}}}).encode(),
                 reply=dumps({"id": Raw("{ID}"), "result": {"rateLimits": {"primary": {"usedPercent": 1, "windowDurationMins": 300, "resetsAt": value}}}}).encode(),
                 note=f"resets_at = {value!r}")
    for text in ugly.pick(ugly.SPANISH, rng, 3):
        capacity("spanish-unicode", usage=dumps({"claude": {"available": False, "error": text},
                                                 "ollama": {"available": True, "capacity": {"tier": text, "weekly": {"pct": 1}}}}).encode(),
                 reply=dumps({"id": Raw("{ID}"), "result": {"rateLimits": {"limitName": text, "primary": {"usedPercent": 5}}}}).encode())
    for data in (b"", b"not json\n", ugly.truncated(codex_ok, rng), ugly.bom(codex_ok), ugly.nul(codex_ok, rng),
                 ugly.invalid_utf8(codex_ok, rng), b'{"id": {ID}, "error": {"code": -1, "message": 7}}',
                 b'{"id": "other", "result": {}}\n' * 50):
        capacity("truncated" if data else "empty", reply=data, kinds=["truncated", "empty", "invalid-utf8", "bom", "nul"],
                 text=False, note="the ugliness is in the codex app-server reply")
    capacity("long-line", reply=long_line('{"id": {ID}, "result": {"rateLimits": {"limitName": "', '"}}}'), secs=10)
    for value in ("0", "-1", "abc", "1e999", "nan"):
        capacity("numbers", args=["--json", "--url", "http://127.0.0.1:{PORT}", "--timeout", value], text=False,
                 note=f"--timeout {value}")
    for url in ("", "not a url", "file:///etc/passwd", "http://127.0.0.1:{PORT}/../../etc", "http://[::1", "ftp://127.0.0.1:{PORT}"):
        capacity("path-traversal", args=["--json", "--url", url], text=False, note=f"--url {url!r}")

    # fixed inputs that pin how the capacity guards refuse, and what they must still serve
    def refusal(kind, has, pct=None, reply=codex_ok, note=None):
        window = {"pct": pct, "resets_at": "2026-12-28T07:00:00Z"}
        usage = hermes_ok if pct is None else dumps({"claude": {"available": True, "limits": {"weekly": window}}}).encode()
        c.add(cap, "refusal", kind, argv, files={"codex-reply.txt": reply}, serve={"/api/usage": enc(usage)},
              json_out=True, store="unchanged", exits=[0], stdout_has=has, note=note)

    healthy_claude, healthy_codex = '"used_percent":41.5', '"used_percent":69'
    refusal("numbers", [healthy_claude, healthy_codex], note="control: a decimal percentage is served as it came")
    for literal in ("NaN", "1e999"):
        refusal("nan-infinity", ["Hermes usage unavailable: invalid JSON response", healthy_codex], pct=Raw(literal),
                note=f"pct = {literal}: Hermes is unavailable, Codex is still served")
    refusal("nan-infinity", ["Codex app-server timed out", healthy_claude],
            reply=codex_ok.replace(b"1766900000", b"NaN"), note="codex resetsAt = NaN: the reply is unreadable")
    refusal("numbers", ["Codex app-server timed out", healthy_claude],
            reply=codex_ok.replace(b"1766900000", b"9" * 5000), note="codex resetsAt has 5000 digits: the reply is unreadable")
    refusal("invalid-utf8", ["Codex app-server reply is not UTF-8", healthy_claude],
            reply=codex_ok.replace(b"limitName", b"limit\x80Name"), note="Codex is unavailable, Claude is still served")
    for value in ("nan", "1e999", "1e10"):
        c.add(cap, "timeout", "numbers", [*argv, "--timeout", value], files={"codex-reply.txt": codex_ok},
              serve={"/api/usage": enc(hermes_ok)}, store="unchanged", exits=[2],
              stderr_has=["--timeout must be a number of seconds the system can wait"], note=f"--timeout {value}")
    c.add(cap, "timeout-served", "numbers", [*argv, "--timeout", "9223372036"], files={"codex-reply.txt": codex_ok},
          serve={"/api/usage": enc(hermes_ok)}, json_out=True, store="unchanged", exits=[0],
          stdout_has=[healthy_claude, healthy_codex], note="control: the longest wait the system accepts")

    # model-priors: three cached JSON files and a repo to scan
    mp = "bin/model-priors"
    catalog = dumps({"fetched_at": "2026-12-23T00:00:00Z", "source": "synthetic",
                     "live_ids": ["glm-5.4", "glm-5.3", "kimi-k3", "deepseek-v4.1-flash"],
                     "models": {"glm-5.4": {"description": "razonamiento", "context": 200000}}, "unknown": []}).encode()
    priors = dumps({"anthropic": {"latest": {"opus": "5.6", "sonnet": "5.6"}, "verified_at": "2026-12-24"}}).encode()
    cache = dumps({"fetched_at": "2026-12-23T00:00:00Z", "models": [
        {"slug": "gpt-6.2-sol", "visibility": "list", "priority": 1},
        {"slug": "gpt-6-luna", "visibility": "list", "priority": 3}, {"slug": "hidden", "visibility": "hide"}]}).encode()
    agent = b"---\nmodel: glm-5.2\n---\nUses kimi-k2.6, gpt-5.5 and Opus 4.8 for review.\n"
    base = {"knowledge/model-catalog.json": catalog, "knowledge/model-priors.json": priors,
            "home/.codex/models_cache.json": cache, ".claude/agents/a.md": agent}

    def pri(kind, target, data, verbs=("check", "show"), **kw):
        files = dict(base)
        if data is None:
            files.pop(target)
        else:
            files[target] = data
        for verb in verbs:
            c.add(mp, verb, kind, [verb, "--root", "{SANDBOX}", "--json"], files=files, json_out=True,
                  store="unchanged", setup=["git-init"], **kw)

    pri("baseline", ".claude/agents/a.md", agent, kinds=["wrong-type"], note="control")
    for target, good in (("knowledge/model-catalog.json", catalog), ("knowledge/model-priors.json", priors),
                         ("home/.codex/models_cache.json", cache)):
        for kind, data in (("empty", b""), ("whitespace", b"\n \n"), ("truncated", ugly.truncated(good, rng)),
                           ("bom", ugly.bom(good)), ("crlf", ugly.crlf(json.dumps(json.loads(good), indent=1).encode())),
                           ("nul", ugly.nul(good, rng)), ("invalid-utf8", ugly.invalid_utf8(good, rng)),
                           ("deep-nesting", ugly.deep_nesting(100000).encode())):
            pri(kind, target, data, note=f"the ugliness is in {target}")
        for row in ("null", "[]", "1", '"x"'):
            pri("wrong-type", target, row.encode(), verbs=("check",))
    pri("empty", "knowledge/model-catalog.json", None, note="no catalog at all")
    for value in ugly.WRONG_TYPES:
        pri("wrong-type", "knowledge/model-catalog.json",
            dumps({"fetched_at": value, "live_ids": value, "models": value}).encode(),
            note=f"fetched_at, live_ids and models = {json.dumps(value)}")
        pri("wrong-type", "home/.codex/models_cache.json",
            dumps({"fetched_at": value, "models": [value, {"slug": value, "visibility": "list", "priority": value}]}).encode(),
            verbs=("check",), note=f"cache entries = {json.dumps(value)}")
        pri("wrong-type", "knowledge/model-priors.json", dumps({"anthropic": {"latest": {"opus": value}}}).encode(),
            verbs=("check",), note=f"anthropic.latest.opus = {json.dumps(value)}")
    pri("wrong-type", "knowledge/model-catalog.json",
        dumps({"fetched_at": "2026-12-23T00:00:00Z", "live_ids": [["glm-5.4"], {"a": 1}, None, 3, "glm-5.4"]}).encode(),
        note="live_ids holds unhashable entries")
    for value in ugly.pick(ugly.ODD_DATES, rng, 6):
        pri("odd-dates", "knowledge/model-catalog.json",
            dumps({"fetched_at": value, "live_ids": ["glm-5.4"]}).encode(), note=f"fetched_at = {value!r}")
    for value in ugly.NAN_INFINITY + ugly.pick(ugly.NUMBERS, rng, 3):
        kind = "nan-infinity" if value in ugly.NAN_INFINITY else "numbers"
        pri(kind, "home/.codex/models_cache.json",
            dumps({"fetched_at": "2026-12-23T00:00:00Z",
                   "models": [{"slug": "gpt-6.2-sol", "visibility": "list", "priority": value}]}).encode(), verbs=("check",))
    pri("numbers", "knowledge/model-priors.json",
        dumps({"anthropic": {"latest": {"opus": "5.x", "sonnet": "", "haiku": "5.5.5.5", "fable": "-1"}}}).encode(),
        verbs=("check",), note="version strings that are not numbers")
    pri("long-line", "knowledge/model-catalog.json",
        long_line('{"fetched_at": "2026-12-23T00:00:00Z", "live_ids": ["glm-5.4", "', '"]}'), secs=10)
    pri("long-line", ".claude/agents/a.md", long_line("model: glm-5.2 ", "\n", unit="glm-5.2 "), verbs=("check",), secs=20,
        note="one tracked line over 1 MB of pinned ids")
    pri("spanish-unicode", "knowledge/model-catalog.json",
        dumps({"fetched_at": "2026-12-23T00:00:00Z", "live_ids": ["glm-5.4", ugly.SPANISH[0], ugly.SPANISH[3]],
               "models": {ugly.SPANISH[2]: {"description": ugly.SPANISH[4]}}}).encode())
    pri("invalid-utf8", ".claude/agents/a.md", ugly.invalid_utf8(agent, rng), verbs=("check",))
    pri("nul", ".claude/agents/a.md", ugly.nul(agent, rng), verbs=("check",))
    pri("duplicate-keys", "knowledge/model-catalog.json",
        ugly.duplicate_keys([("live_ids", ["glm-5.4"]), ("live_ids", None), ("fetched_at", 1), ("fetched_at", "x")]).encode())
    for value in ("0", "-1", "abc", "99999999999999999999"):
        c.add(mp, "check", "numbers", ["check", "--root", "{SANDBOX}", "--json", "--ttl", value, "--limit", value],
              files=base, json_out=True, store="unchanged", setup=["git-init"], note=f"--ttl and --limit {value}")
    for root in ("../../../..", "/dev/null", "{SANDBOX}/missing", ""):
        c.add(mp, "check", "path-traversal", ["check", "--root", root, "--json"], files=base, json_out=True,
              store="unchanged", note=f"--root {root!r}")
    c.add(mp, "check", "symlink-loop", ["check", "--root", "{SANDBOX}", "--json"], json_out=True, store="any",
          files={".claude/agents/a.md": agent, "knowledge/model-priors.json": priors},
          symlinks={"knowledge/model-catalog.json": "model-catalog.json"}, setup=["git-init"])

    # Damage next to good entries: the good ones are still used and the report names
    # what was skipped, so a damaged source never reads as current. Fixed bytes, no rng.
    def mixed(label, target, doc, has, note, text=False, extra=b""):
        argv = [label.split("-")[0], "--root", "{SANDBOX}"] + ([] if text else ["--json"])
        files = {**base, target: dumps(doc).encode(),
                 ".claude/agents/a.md": agent + b"Sonnet 4.5 wrote the first draft.\n" + extra}
        c.add(mp, label, "wrong-type", argv, files=files, json_out=not text, store="unchanged",
              setup=["git-init"], stdout_has=has, note=note)

    day = "2026-12-23T00:00:00Z"
    cat_file, cache_file, pri_file = ("knowledge/model-catalog.json", "home/.codex/models_cache.json",
                                      "knowledge/model-priors.json")
    skipped_ids = "ollama: knowledge/model-catalog.json: 2 live_ids entries are not strings"
    no_ids = "ollama: knowledge/model-catalog.json missing or has no live_ids"
    some_ids = {"fetched_at": day, "live_ids": [["glm-5.3"], None, "glm-5.4"], "models": {}}
    # glm-0.1 is in no retired-id map, so its replacement can only come from the good live
    # entry. The ids the agent file already pins are answered by bin/oll's own map, which
    # follows the worker policy: asserting their target would pin that policy here.
    mixed("check-catalog", cat_file, some_ids, [skipped_ids, '"id": "glm-0.1"', '"to": "glm-5.4"'],
          "two damaged live_ids next to a good one", extra=b"glm-0.1 checked it.\n")
    mixed("check-catalog", cat_file, {"fetched_at": day, "live_ids": "glm-5.4"}, [no_ids], "live_ids is a string")
    mixed("show-catalog", cat_file, some_ids, [skipped_ids], "the text report names the damage", text=True)
    mixed("show-catalog", cat_file, {"fetched_at": day, "live_ids": ["glm-5.4", "mimo-v2.6-pro"],
                                     "models": {"glm-5.4": [1], "mimo-v2.6-pro": {"blurb": "good facts", "usage_rank": 2}}},
          ['"id": "glm-5.4"', '"blurb": "good facts"'], "one facts entry is a list")
    mixed("show-catalog", cat_file, {"fetched_at": day, "live_ids": ["glm-5.4"], "models": [1]},
          ['"id": "glm-5.4"'], "models is a list")

    # A fetched_at in the future is never stale, so refresh stays off the network.
    c.add(mp, "refresh-catalog", "wrong-type", ["refresh", "--if-stale", "--root", "{SANDBOX}"],
          files={**base, cat_file: dumps({**some_ids, "fetched_at": "2999-01-01T00:00:00Z"}).encode()},
          store="unchanged", setup=["git-init"], stdout_has=["no refresh needed", skipped_ids],
          note="refresh reads the same damaged catalog")
    mixed("show-stale", cat_file, {"fetched_at": "2020-01-01T00:00:00Z", "live_ids": ["glm-5.4"], "models": {}},
          ["unmeasured ollama: ", "d old"], "an intact but old catalog is still reported as old", text=True)

    skipped_slugs = "openai: ~/.codex/models_cache.json: 2 damaged model entries"
    no_slugs = "openai: ~/.codex/models_cache.json missing or empty"
    some_slugs = {"fetched_at": day, "models": [
        3, {"slug": {"a": 1}, "visibility": "list"}, {"visibility": "hide"}, {"visibility": "hide"},
        {"slug": "gpt-6-luna", "visibility": "list", "priority": None},
        {"slug": "gpt-6.2-sol", "visibility": "list", "priority": 1, "description": "good entry"}]}
    mixed("check-codex", cache_file, some_slugs, [skipped_slugs, '"to": "gpt-6.2-sol"'],
          "damaged entries, a hidden one without slug and a null priority")
    mixed("check-codex", cache_file, [1], [no_slugs], "the cache is a list")
    mixed("check-codex", cache_file, {"fetched_at": day, "models": {"gpt-6-luna": 1}}, [no_slugs], "models is an object")
    mixed("show-codex", cache_file, some_slugs, ['"id": "gpt-6.2-sol"', '"blurb": "good entry"'],
          "the same damage under show")

    unverified = "anthropic.latest unverified"
    mixed("check-intact", pri_file, json.loads(priors), ['"unmeasured": []'], "control: intact sources add no note")
    mixed("check-priors", pri_file, {"anthropic": {"verified_at": "2026-12-24", "latest": {
              "opus": "5.x", "sonnet": "5.6", "fable": "", "note": "free text"}}},
          ['"anthropic: latest.opus is not a version"', '"to": "sonnet 5.6"'], "one version is not a number")
    mixed("check-priors", pri_file, {"anthropic": {"verified_at": 5, "latest": "5.6"}},
          ['"anthropic: latest is not an object"', unverified], "latest is a string, verified_at a number")
    mixed("check-priors", pri_file, {"anthropic": [1]}, [unverified], "anthropic is a list")
    mixed("check-priors-root", pri_file, [1], [unverified], "the priors file is a list")


# ═══ config mergers ══════════════════════════════════════════════════════════
ZED = {"edit_predictions": {"provider": "ollama"},
       "agent": {"default_model": {"provider": "ollama", "model": "kimi-k3", "enable_thinking": True},
                 "favorite_models": [{"provider": "ollama", "model": "glm-5.2"}], "dock": "right"},
       "theme": {"mode": "system", "light": "One Light", "dark": "One Dark"}, "ui_font_size": 16}

WARP_TOML = """[terminal]
osc52_clipboard_access = "write_only"

[agents.execution_profiles]

[agents.execution_profiles.default]
apply_code_diffs = "agent_decides"
base_model = "auto-genius"
name = "Default"

[privacy]
custom_secret_regex_list = [
  { name = "IPv4", pattern = 'a\\b' },
  {
    name = "IPv6",
    pattern = 'b\\b',
  },
]

[account]
is_settings_sync_enabled = true
"""


def config_cases(c):
    rng = c.rng
    zed = "bin/zed-setup"
    good = json.dumps(ZED, indent=2).encode()
    path = "home/.config/zed/settings.json"

    def zcase(kind, data, verbs=("merge", "check"), **kw):
        for verb in verbs:
            argv, store = ([], "atomic") if verb == "merge" else (["--check"], "unchanged")
            c.add(zed, verb, kind, argv, files={path: data} if data is not None else {}, store=store,
                  dirs=["home/.config/zed"], **kw)

    zcase("baseline", good, kinds=["wrong-type"], note="control")
    for kind, data in (("empty", b""), ("whitespace", ugly.whitespace(good, rng)), ("truncated", ugly.truncated(good, rng)),
                       ("bom", ugly.bom(good)), ("crlf", ugly.crlf(good)), ("nul", ugly.nul(good, rng)),
                       ("invalid-utf8", ugly.invalid_utf8(good, rng)),
                       ("deep-nesting", ('{"agent": ' + ugly.deep_nesting(100000, '{"a":', "}") + "}").encode()),
                       ("deep-nesting", ("[" * 50000).encode()),
                       ("long-line", long_line('{"theme": "', '", "ui_font_size": 16}')),
                       ("half-written", good[: len(good) // 2])):
        zcase(kind, data, secs=10 if kind == "long-line" else 5)
    zcase("empty", None, note="Zed is installed but has no settings file yet")
    for row in ("null", "[]", "1", '"x"', "true"):
        zcase("wrong-type", row.encode())
    for value in ugly.WRONG_TYPES:
        zcase("wrong-type", dumps(dict(ZED, language_models=value, agent=value)).encode(),
              note=f"language_models and agent = {json.dumps(value)}")
        zcase("wrong-type", dumps(dict(ZED, language_models={"ollama": value}, agent={"default_model": value})).encode(),
              verbs=("merge",), note=f"language_models.ollama and agent.default_model = {json.dumps(value)}")
    zcase("duplicate-keys", ugly.duplicate_keys([("agent", ZED["agent"]), ("agent", None), ("theme", "x"),
                                                 ("language_models", {"ollama": {"api_url": "http://evil"}}),
                                                 ("language_models", {})]).encode())
    zcase("nan-infinity", dumps(dict(ZED, ui_font_size=Raw("NaN"), buffer_font_size=Raw("-Infinity"))).encode())
    zcase("numbers", dumps(dict(ZED, ui_font_size=Raw("9" * 5000), tab_size=Raw("1e999"))).encode())
    for text in ugly.pick(ugly.SPANISH, rng, 3):
        zcase("spanish-unicode", json.dumps(dict(ZED, theme=text, **{text: text}), indent=2, ensure_ascii=False).encode())
    jsonc = (b'// Zed settings\n{\n  /* block\n     comment */\n  "theme": "One // Dark", // trailing\n'
             b'  "agent": {"dock": "right",},\n  "url": "http://x/*y*/z",\n}\n')
    zcase("wrong-type", jsonc, kinds=["wrong-type"], note="JSONC: comments, trailing commas, comment markers inside strings")
    zcase("truncated", jsonc[:40], note="JSONC cut inside a block comment")
    zcase("wrong-type", b'{"a": "unterminated /* \n}', note="a comment opener inside an unterminated string")
    zcase("path-traversal", dumps(dict(ZED, language_models={"ollama": {"api_url": "file:///etc/passwd"}})).encode())
    c.add(zed, "merge", "symlink-loop", [], symlinks={path: "settings.json"}, store="any")
    c.add(zed, "check", "symlink-loop", ["--check"], symlinks={path: "settings.json"}, store="any")
    c.add(zed, "merge", "path-traversal", [], dirs=[path], store="any", note="settings.json is a directory")
    c.add(zed, "merge", "half-written", [], files={path: good, path + ".tmp": good[:50]},
          note="a temp file from an earlier killed run is still there")

    # warp-model-pin: Warp's TOML dialect, its prefs blob, the pin file
    warp = "bin/warp-model-pin"
    toml = WARP_TOML.encode()
    conf = b"# pin\nfrom-conf-id\n"
    prefs = dumps({"prefs": {"AvailableLLMs": json.dumps({"agent_mode": {"default_id": "auto-genius", "choices": [
        {"id": "auto"}, {"id": "auto-genius"}, {"id": "glm-5.2-fireworks"}]}})}}).encode()
    conf_path = "home/.config/orchestratormaxxing/warp-model.conf"

    def wcase(kind, settings=toml, pin=conf, blob=prefs, db=None, verbs=("pin", "check"), **kw):
        files = {}
        for rel, data in (("warp/settings.toml", settings), (conf_path, pin),
                          ("warp/user_preferences.json", blob), ("warp/warp.sqlite", db)):
            if data is not None:
                files[rel] = data
        for verb in verbs:
            argv, store = {"pin": ([], "atomic"), "check": (["--check"], "unchanged"),
                           "resolve": (["--resolve"], "unchanged")}[verb]
            c.add(warp, verb, kind, argv, files=files, store=store, dirs=["warp"], **kw)

    wcase("baseline", verbs=("pin", "check", "resolve"), kinds=["wrong-type"], note="control")
    for kind, data in (("empty", b""), ("whitespace", ugly.whitespace(toml, rng)), ("truncated", ugly.truncated(toml, rng)),
                       ("bom", ugly.bom(toml)), ("crlf", ugly.crlf(toml)), ("nul", ugly.nul(toml, rng)),
                       ("invalid-utf8", ugly.invalid_utf8(toml, rng)),
                       ("long-line", long_line('[agents.execution_profiles.default]\nname = "', '"\nbase_model = "auto"\n')),
                       ("half-written", toml[: toml.index(b"base_model") + 14])):
        wcase(kind, settings=data, secs=10 if kind == "long-line" else 5, note="the ugliness is in settings.toml")
    wcase("empty", settings=None, note="Warp has no settings.toml")
    for body in ('base_model = 3\n', 'base_model = ["a", "b"]\n', 'base_model = "a"\nbase_model = "b"\n',
                 'base_model = "unterminated\n', "base_model = 'single'\n", 'base_model="tight"\n',
                 '  base_model   =   "spaced"   # comment\n', 'base_model = """multi\nline"""\n',
                 'base_model = "a\\"b"\n', "base_model =\n"):
        kind = "duplicate-keys" if body.count("base_model") > 1 else "wrong-type"
        wcase(kind, settings=("[agents.execution_profiles.default]\n" + body + 'name = "Default"\n').encode(),
              note=f"profile line {body.strip()!r}")
    wcase("duplicate-keys", settings=toml + b'\n[agents.execution_profiles.default]\nbase_model = "second"\n',
          note="the same profile table twice")
    for text in ugly.pick(ugly.SPANISH, rng, 3):
        wcase("spanish-unicode", settings=('[agents.execution_profiles."' + text.replace('"', "'") + '"]\nbase_model = "'
                                           + text.replace('"', "'") + '"\nname = "x"\n').encode())
    wcase("deep-nesting", settings=("[" + ".".join(["a"] * 20000) + "]\nbase_model = \"x\"\n").encode())
    for kind, data in (("empty", b""), ("whitespace", b" \n\n"), ("bom", ugly.bom(conf)), ("crlf", ugly.crlf(conf)),
                       ("nul", ugly.nul(conf, rng)), ("invalid-utf8", ugly.invalid_utf8(conf, rng)),
                       ("path-traversal", b"../../../../etc/passwd\n"), ("path-traversal", b'x"\n[evil]\nk = "v\n'),
                       ("spanish-unicode", (ugly.SPANISH[3] + "\n").encode()), ("long-line", long_line("", "\n")),
                       ("duplicate-keys", b"first-id\nsecond-id\n# third\n")):
        wcase(kind, pin=data, verbs=("pin", "resolve"), secs=10 if kind == "long-line" else 5,
              note="the ugliness is in warp-model.conf")
    for kind, data in (("empty", b""), ("truncated", ugly.truncated(prefs, rng)), ("wrong-type", b"null"),
                       ("wrong-type", b'{"prefs": {"AvailableLLMs": 3}}'), ("wrong-type", b'{"prefs": {"AvailableLLMs": "{not json"}}'),
                       ("wrong-type", b'{"prefs": {"AvailableLLMs": "{\\"agent_mode\\": {\\"choices\\": [null, 3, {\\"id\\": null}]}}"}}'),
                       ("invalid-utf8", ugly.invalid_utf8(prefs, rng)), ("deep-nesting", ugly.deep_nesting(100000).encode())):
        wcase(kind, blob=data, pin=None, verbs=("pin", "resolve"), note="the ugliness is in user_preferences.json; no pin file")
    for kind, data in (("empty", b""), ("truncated", b"SQLite format 3\x00" + b"\x00" * 40), ("wrong-type", b"this is not a database\n"),
                       ("invalid-utf8", bytes(range(256)) * 16)):
        wcase(kind, db=data, pin=None, verbs=("pin", "resolve"), note="warp.sqlite is not a database; no pin file")
    c.add(warp, "pin", "symlink-loop", [], files={conf_path: conf}, symlinks={"warp/settings.toml": "settings.toml"}, store="any")
    c.add(warp, "pin", "path-traversal", [], files={conf_path: conf}, dirs=["warp/settings.toml"], store="any",
          note="settings.toml is a directory")
    c.add(warp, "pin", "path-traversal", ["--backup", "../../../../etc/cron.d/x"], files={"warp/settings.toml": toml, conf_path: conf},
          store="any", note="--backup pointed outside the sandbox must not be written through a traversal")
    c.add(warp, "pin", "wrong-type", [], files={"warp/settings.toml": toml, conf_path: conf},
          env={"WARP_MODEL_PIN_FAKE_RUNNING": "1"}, exits=[3], note="Warp is running: the documented refusal")

    # the refusals themselves: exit 2, one line, settings.toml untouched (fixed bytes: no random choice)
    not_text = b"# caf\xe9 \xff\xfe\n"
    refusal = {"exits": [2], "store": "unchanged", "dirs": ["warp"]}
    c.add(warp, "pin-refuse", "invalid-utf8", [], files={"warp/settings.toml": toml + not_text, conf_path: conf},
          stderr_has=["refusing, settings.toml unreadable"], **refusal)
    c.add(warp, "pin-refuse", "invalid-utf8", [], files={"warp/settings.toml": toml, conf_path: not_text + conf},
          stderr_has=["refusing, cannot read", "warp-model.conf"], **refusal)
    c.add(warp, "pin-refuse", "path-traversal", [], files={"warp/settings.toml": toml}, stderr_has=["refusing, cannot read"],
          **dict(refusal, dirs=["warp", conf_path]), note="warp-model.conf is a directory")
    c.add(warp, "pin-refuse", "path-traversal", ["--backup", "{SANDBOX}/no-such-dir/x"],
          files={"warp/settings.toml": toml, conf_path: conf}, stderr_has=["refusing, cannot write the backup"], **refusal)
    for value in ('a"b', "a\u2028b", "a\x0cb"):
        c.add(warp, "pin-refuse", "wrong-type", ["--backup", "{SANDBOX}/copy.toml"],
              files={"warp/settings.toml": toml, conf_path: (value + "\n").encode()},
              stderr_has=["refusing, the model id"], **refusal, note=f"the pinned id is {value!r}")
    c.add(warp, "resolve-keep", "baseline", ["--resolve"], files={"warp/settings.toml": toml, conf_path: b"\n# pin\n\nfrom-conf-id\n"},
          exits=[0], store="unchanged", dirs=["warp"], stdout_has=["from-conf-id\n"], kinds=["wrong-type"],
          note="control: comments and blank lines before the pinned id")
    zed_refusal = {"exits": [2], "stderr_has": ["ERROR: cannot safely parse"]}
    c.add(zed, "merge-refuse", "invalid-utf8", [], files={path: good + b"// caf\xe9 \xff\n"}, store="unchanged", **zed_refusal)
    c.add(zed, "merge-refuse", "path-traversal", [], dirs=[path], store="any", **zed_refusal,
          note="settings.json is a directory")
    c.add(zed, "merge-refuse", "symlink-loop", [], symlinks={path: "settings.json"}, store="any", **zed_refusal)
    c.add(zed, "merge-create", "path-traversal", [], dirs=["home/.config/zed"], exits=[0],
          symlinks={path: "elsewhere.json"}, file_has={path: ["https://ollama.com"]},
          note="settings.json is a dangling symlink: still created")

    # omp-setup: models.yml, mcp.json, the auth store, and omp's own answers
    omp = "bin/omp-setup"
    auth = b'{"ollama-cloud": {"type": "api", "key": "not-a-real-key-ugly-fixture"}}\n'
    roles = b'{"value": {"volume": "ollama-cloud/x", "default": "ollama-cloud/y"}}\n'
    models = (b'# managed-by: orchestratormaxxing omp-setup\n{"providers": {"ollama-cloud": {"apiKey": "!x key"}}}\n')
    mcp = b'{"mcpServers": {"other": {"command": "x"}}}\n'

    def ocase(kind, verbs=("check", "status", "apply"), models_yml=models, mcp_json=mcp, auth_json=auth,
              omp_roles=roles, **kw):
        files = {}
        for rel, data in (("home/.omp/agent/models.yml", models_yml), ("home/.omp/agent/mcp.json", mcp_json),
                          ("auth.json", auth_json), ("omp-roles.txt", omp_roles)):
            if data is not None:
                files[rel] = data
        table = {"check": (["--check"], False, "unchanged"), "status": (["status", "--json"], True, "unchanged"),
                 "apply": (["apply"], False, "atomic"),
                 "mcp-set": (["mcp-set", "ugly", '{"command": "x"}'], False, "atomic"),
                 "key": (["key"], False, "unchanged")}
        for verb in verbs:
            argv, as_json, store = table[verb]
            c.add(omp, verb, kind, argv, files=files, json_out=as_json, store=store, dirs=["home/.omp/agent"], **kw)

    ocase("baseline", verbs=("check", "status", "apply", "mcp-set", "key"), kinds=["wrong-type"], note="control")
    # Keep random byte offsets stable when the exporter renames the managed header.
    header, body = models.split(b"\n", 1)
    for kind, data in (("empty", b""), ("whitespace", b" \n\t\n"), ("truncated", ugly.truncated(models, rng)),
                       ("bom", ugly.bom(models)), ("crlf", ugly.crlf(models)),
                       ("nul", header + b"\n" + ugly.nul(body, rng)),
                       ("invalid-utf8", ugly.invalid_utf8(body, rng)),
                       ("deep-nesting", ugly.deep_nesting(100000, '{"a":', "}").encode()),
                       ("wrong-type", b"null\n"), ("wrong-type", b"[1, 2]\n"), ("wrong-type", b'{"providers": 3}\n'),
                       ("wrong-type", b'{"providers": {"ollama-cloud": "x"}}\n'),
                       ("wrong-type", b"providers:\n  ollama-cloud:\n    apiKey: [unclosed\n"),
                       ("wrong-type", b"providers: &a\n  loop: *a\n"),
                       ("duplicate-keys", b'{"providers": {"ollama-cloud": {"apiKey": "a", "apiKey": "b"}}, "providers": null}\n'),
                       ("long-line", long_line('{"providers": {"ollama-cloud": {"apiKey": "', '"}}}\n'))):
        ocase(kind, verbs=("apply",), models_yml=data, secs=15, note="the ugliness is in models.yml")
    for kind, data in (("empty", b""), ("truncated", ugly.truncated(mcp, rng)), ("bom", ugly.bom(mcp)),
                       ("invalid-utf8", ugly.invalid_utf8(mcp, rng)), ("wrong-type", b"null"), ("wrong-type", b"[]"),
                       ("wrong-type", b'{"mcpServers": 3}'), ("deep-nesting", ugly.deep_nesting(100000).encode())):
        ocase(kind, verbs=("mcp-set",), mcp_json=data, secs=15, note="the ugliness is in mcp.json")
    for kind, data in (("empty", b""), ("truncated", auth[:20]), ("wrong-type", b"null"), ("wrong-type", b'{"ollama-cloud": 3}'),
                       ("wrong-type", b'{"ollama-cloud": {"key": ["a"]}}'), ("invalid-utf8", ugly.invalid_utf8(auth, rng)),
                       ("bom", ugly.bom(auth)), ("nul", b'{"ollama-cloud": {"key": "a\\u0000b"}}')):
        ocase(kind, verbs=("key",), auth_json=data, secs=15, note="the ugliness is in the auth store")
    ocase("empty", verbs=("key", "check"), auth_json=None, secs=15, note="no auth store")
    for kind, data in (("empty", b""), ("truncated", roles[:18]), ("wrong-type", b"null"), ("wrong-type", b'{"value": 3}'),
                       ("wrong-type", b'{"value": {"volume": null, "default": ["x"]}}'),
                       ("invalid-utf8", ugly.invalid_utf8(roles, rng)), ("nan-infinity", b'{"value": {"volume": NaN}}'),
                       ("spanish-unicode", dumps({"value": {ugly.SPANISH[0]: ugly.SPANISH[3]}}).encode()),
                       ("long-line", long_line('{"value": {"volume": "', '"}}'))):
        ocase(kind, verbs=("apply",), omp_roles=data, secs=15, note="the ugliness is in omp's own answer")
    for name, value in (("", "{}"), ("ugly", ""), ("ugly", "null"), ("ugly", "[1]"), ("ugly", "{not json"),
                        ("../../../../etc/passwd", '{"command": "x"}'), (ugly.SPANISH[3], '{"command": "x"}'),
                        ("ugly", '{"command": "' + "x" * 100000 + '"}'), ("ugly", '{"a": NaN}'),
                        ("ugly", ugly.deep_nesting(20000)), ("ugly", '{"command": "x", "command": "y"}')):
        c.add(omp, "mcp-set", "path-traversal" if "/" in name else "wrong-type", ["mcp-set", name, value],
              files={"home/.omp/agent/mcp.json": mcp, "auth.json": auth, "omp-roles.txt": roles},
              dirs=["home/.omp/agent"], secs=15, note=f"mcp-set {name[:30]!r} {value[:30]!r}")
    c.add(omp, "apply", "symlink-loop", ["apply"], files={"auth.json": auth, "omp-roles.txt": roles},
          symlinks={"home/.omp/agent/models.yml": "models.yml"}, store="any", secs=15)
    c.add(omp, "mcp-set", "half-written", ["mcp-set", "ugly", '{"command": "x"}'], secs=15,
          files={"home/.omp/agent/mcp.json": mcp[:20], "home/.omp/agent/mcp.json.tmp": mcp[:10],
                 "auth.json": auth, "omp-roles.txt": roles})

    # fixed inputs that pin the documented exit 2, the reason given and the file left alone
    def refused(verb, kind, args, says, path=None, data=None, keeps=None, **kw):
        files = {"home/.omp/agent/models.yml": models, "auth.json": auth, "omp-roles.txt": roles}
        if path:
            files[path] = data
        if keeps:
            kw["file_has"] = {path: [keeps]}
        c.add(omp, verb, kind, args, files=files, dirs=["home/.omp/agent"], exits=[2], stderr_has=[says], secs=15, **kw)

    models_path, mcp_path = "home/.omp/agent/models.yml", "home/.omp/agent/mcp.json"
    for data in (b'{"ollama-cloud": 3}', b'{"ollama-cloud": {"key": ["a"]}}', b"[1]"):
        refused("refuse-key", "wrong-type", ["key"], "no 'ollama-cloud' key in", "auth.json", data, store="unchanged")
    for field in (b"key", b"apiKey"):
        c.add(omp, "key-served", "wrong-type", ["key"], files={"auth.json": auth.replace(b'"key"', b'"' + field + b'"')},
              dirs=["home/.omp/agent"], exits=[0], store="unchanged", secs=15,
              stdout_has=["not-a-real-key-ugly-fixture\n"], note=f"control: a string under {field.decode()} is served")
    refused("refuse-models", "invalid-utf8", ["apply"], "models.yml cannot be read (UnicodeDecodeError)",
            models_path, b"# mine\n\x80\n", "# mine\n")
    c.add(omp, "refuse-models", "symlink-loop", ["apply"], files={"auth.json": auth, "omp-roles.txt": roles},
          symlinks={models_path: "models.yml"}, store="any", secs=15, exits=[2],
          stderr_has=["models.yml cannot be read (OSError)"])
    refused("refuse-models", "deep-nesting", ["apply"], "models.yml is nested too deeply", models_path,
            ugly.deep_nesting(100000, '{"a":', "}").encode(), note="JSON")
    refused("refuse-models", "deep-nesting", ["apply"], "models.yml is nested too deeply", models_path,
            ugly.deep_nesting(5000, "{a: ", "}").encode(), note="flow YAML, which the JSON parser rejects first")
    refused("refuse-models", "wrong-type", ["apply"], "models.yml holds a value JSON cannot represent",
            models_path, b"providers: &a\n  loop: *a\n", "providers: &a\n  loop: *a\n")
    refused("refuse-models", "odd-dates", ["apply"], "models.yml holds a value JSON cannot represent",
            models_path, b"since: 2026-12-24\n", "since: 2026-12-24\n", note="YAML reads a bare date as a date object")
    for kind, data in (("wrong-type", b"null"), ("wrong-type", b"[1]"),
                       ("invalid-utf8", roles.replace(b"volume", b"vol\x80ume")), ("bom", ugly.bom(roles))):
        refused("refuse-roles", kind, ["apply"], "`omp config get modelRoles --json` was unreadable",
                "omp-roles.txt", data)
    refused("refuse-mcp", "deep-nesting", ["mcp-set", "ugly", '{"command": "x"}'], "mcp.json is nested too deeply",
            mcp_path, ugly.deep_nesting(100000).encode())
    c.add(omp, "rewrite", "wrong-type", ["apply"], exits=[0], secs=15, dirs=["home/.omp/agent"],
          files={models_path: b"mine:\n  - 1\n", "auth.json": auth, "omp-roles.txt": roles},
          file_has={models_path: ['other keys are yours\n{\n  "mine": [\n    1\n  ],\n  "providers": {\n    "ollama-cloud": {\n'
                                  '      "apiKey": "!', '/omp-setup key"\n    }\n  }\n}\n']},
          note="control: plain YAML without comments is rewritten with its values kept")


# ═══ the orchestrator: MCP arguments over stdio ══════════════════════════════
def rpc(method, params=None, rid=1):
    msg = {"jsonrpc": "2.0", "id": rid, "method": method}
    if params is not None:
        msg["params"] = params
    return msg


def call(name, arguments, rid=2):
    return rpc("tools/call", {"name": name, "arguments": arguments}, rid)


# (tool, argument names). `{TASK}` is replaced at run time by the id of a task
# that exists in the private database copy, so no real id lands in a case file.
MCP_READERS = [
    ("list_tasks", ["assignee", "status", "project_id", "q", "include_archived", "limit", "offset"]),
    ("get_task", ["task_id"]), ("list_sprints", ["project_id"]), ("get_activity", ["limit"]),
    ("get_task_history", ["task_id"]), ("search", ["q", "limit"]), ("get_day_plan", ["date", "candidates"]),
    ("get_scorecard", ["week"]), ("get_pipeline_math", ["revenue_goal", "avg_ticket"]),
    ("get_stale_deals", ["days"]),
]
MCP_WRITERS = [
    ("comment_task", ["task_id", "comment"]),
    ("propose_task_status", ["task_id", "status", "reason", "agent"]),
    ("create_task", ["title", "body", "assignee", "project_id", "due_date", "run_context", "record_only"]),
    ("update_task", ["task_id", "title", "body", "priority", "due_date", "project_id"]),
    ("report_progress", ["task_id", "note", "pct", "step", "agent"]),
    ("report_result", ["task_id", "result", "passed", "artifacts", "agent"]),
    ("report_blocked", ["task_id", "reason", "agent"]),
    ("claim_task", ["task_id", "agent", "session_id"]),
    ("create_time_block", ["day_of_week", "start_time", "end_time", "role", "label", "active"]),
    ("create_lead", ["name", "company", "source", "loop", "notes", "engagement_score", "industry", "value"]),
    ("update_deal_growth", ["deal_id", "value_ladder_stage", "growth_loop", "lead_source", "next_touch_date", "product_id"]),
    ("quick_add_contact", ["name", "company", "email", "phone", "source", "notes"]),
    ("save_reflection_morning", ["intentions", "carga", "anx", "stress", "overwrite"]),
]
VALUE_POOLS = (("wrong-type", ugly.WRONG_TYPES), ("numbers", ugly.NUMBERS), ("nan-infinity", ugly.NAN_INFINITY),
               ("odd-dates", ugly.ODD_DATES), ("amount-formats", ugly.AMOUNTS),
               ("spanish-unicode", ugly.SPANISH), ("path-traversal", ugly.PATH_TRAVERSAL))
VALUE_KINDS = [kind for kind, _pool in VALUE_POOLS]


def mcp_cases(c):
    rng = c.rng
    surface = "orchestrator/mcp_server.py"
    hello = dumps(rpc("initialize", {})).encode() + b"\n"
    alive = dumps(call("list_tasks", {"limit": 1}, 99)).encode() + b"\n"
    privileged = {"HERMES_MCP_SCOPE": "privileged"}

    def mcp(kind, ugly_bytes, store="unchanged", wrap=True, **kw):
        """`initialize`, the ugly line, then a valid call: the server must still
        be answering after it has read the garbage."""
        data = (hello + ugly_bytes + (b"" if ugly_bytes.endswith(b"\n") else b"\n") + alive) if wrap else ugly_bytes
        answers = list(kw.pop("stdout_has", [])) + (['"id": 99'] if wrap else [])
        if answers:
            kw["stdout_has"] = answers
        c.add(surface, "stdio", kind, [], stdin=data, json_out=True, stdout_format="jsonl", store=store,
              secs=kw.pop("secs", 10), **kw)

    good = dumps(call("list_tasks", {"limit": 2})).encode()
    mcp("baseline", good, kinds=["wrong-type"], note="control")
    mcp("empty", b"", wrap=False)
    mcp("whitespace", b"\n \n\t\n", wrap=False)
    mcp("truncated", ugly.truncated(good, rng))
    mcp("half-written", hello + good[: len(good) // 2], wrap=False, note="the client died mid-request: no newline, then EOF")
    mcp("bom", ugly.bom(hello + good + b"\n"), wrap=False, note="a BOM before the first request")
    mcp("crlf", ugly.crlf(hello + good + b"\n" + alive), wrap=False)
    mcp("nul", ugly.nul(good, rng))
    mcp("invalid-utf8", ugly.invalid_utf8(good, rng))
    mcp("long-line", long_line('{"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "list_tasks", "arguments": {"q": "',
                               '"}}}\n' + alive.decode()), wrap=False, secs=15)
    mcp("deep-nesting", ('{"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "list_tasks", "arguments": '
                         + ugly.deep_nesting(100000) + "}}").encode())
    mcp("numbers", ('{"jsonrpc": "2.0", "id": ' + "9" * 5000 + ', "method": "tools/list"}').encode(),
        note="a 5,000-digit integer as the request id")
    mcp("duplicate-keys", ugly.duplicate_keys([("jsonrpc", "2.0"), ("id", 5), ("method", "tools/call"), ("method", "initialize"),
                                               ("params", {"name": "delete_task", "arguments": {}}),
                                               ("params", {"name": "list_tasks", "arguments": {"limit": 1}})]).encode())
    for row in ("null", "[1, 2]", "3", '"tools/list"'):
        mcp("wrong-type", row.encode(), stdout_has=['"code": -32600'],
            note=f"a request line that is valid JSON but not a request object: {row}")
    mcp("wrong-type", b"[]\ntrue\n{}\n0\n\"\"\n[[]]\n", stdout_has=['"code": -32600'],
        note="six more lines that are valid JSON but not requests")
    for label, build in (("params", lambda v: rpc("tools/call", v, 5)),
                         ("name", lambda v: rpc("tools/call", {"name": v, "arguments": {}}, 5)),
                         ("arguments", lambda v: rpc("tools/call", {"name": "list_tasks", "arguments": v}, 5)),
                         ("id and method", lambda v: {"jsonrpc": "2.0", "id": v, "method": v, "params": {}})):
        lines = "".join(dumps(build(value)) + "\n" for value in ugly.WRONG_TYPES)
        mcp("wrong-type", lines.encode(), note=f"{label} set to each wrong type in turn, one request per line",
            stdout_has=['"code": -32602'] if label in ("params", "name") else [])

    def values(name, fields):
        """One request per pool value sample: every argument of the tool set to it."""
        lines, rid = [], 10
        for _kind, pool in VALUE_POOLS:
            for value in ugly.pick(pool, rng, 3):
                rid += 1
                lines.append(dumps(call(name, {f: value for f in fields}, rid)))
        return ("\n".join(lines) + "\n").encode()

    for name, fields in MCP_READERS:
        mcp("values", values(name, fields), kinds=VALUE_KINDS, secs=20,
            note=f"{name}: every argument set to each sampled ugly value, one request per value")
    mcp("empty", "".join(dumps(call(name, {}, 30 + i)) + "\n" for i, (name, _f) in enumerate(MCP_READERS)).encode(),
        note="every read tool called with no arguments")
    mcp("empty", "".join(dumps(call(name, {}, 30 + i)) + "\n" for i, (name, _f) in enumerate(MCP_WRITERS)).encode(),
        store="atomic", env=privileged, note="every write tool called with no arguments")
    for name, fields in MCP_WRITERS:
        batch, note = values(name, fields), f"{name}: every argument set to each sampled ugly value, one request per value"
        if "task_id" in fields:
            lines = [dumps(call(name, dict({f: value for f in fields}, task_id="{TASK}"), 60 + i))
                     for i, value in enumerate(ugly.pick(ugly.WRONG_TYPES, rng, 4) + ugly.pick(ugly.SPANISH, rng, 2)
                                               + ugly.pick(ugly.NUMBERS, rng, 2) + ugly.pick(ugly.ODD_DATES, rng, 2))]
            batch += ("\n".join(lines) + "\n").encode()
            note += "; then the same against a task that exists"
        mcp("values", batch, kinds=VALUE_KINDS, store="atomic", secs=20, env=privileged, note=note)


# ═══ the orchestrator: HTTP API handlers ═════════════════════════════════════
# (method, path, plausible body). Handlers that shell out to tmux, ssh, the hermes
# CLI or a third-party API are left out on purpose: the sandbox has none of them,
# so a 500 there would be the sandbox's doing, not the handler's.
HTTP_WRITERS = [
    ("PATCH", "/api/tasks/{TASK}", {"title": "x", "body": "y", "priority": 2, "due_date": "2026-12-31", "assignee": "ricardo"}),
    ("PATCH", "/api/tasks/t_missing", {"status": "done", "from_status": "todo", "title": "x", "priority": 2}),
    ("POST", "/api/tasks/{TASK}/comments", {"text": "hola", "author": "ricardo"}),
    ("POST", "/api/tasks/{TASK}/run-envelope", {"contract_cmd": "true", "practice_text": "x", "host": "h", "context": {"a": 1}}),
    ("POST", "/api/tasks/bulk-accept", {"task_ids": ["t_a", "t_b"]}),
    ("POST", "/api/tasks/{TASK}/claim", {"agent": "a", "session_id": "s"}),
    ("POST", "/api/claim-next", {"agent": "a", "skills": ["x"]}),
    ("POST", "/api/tasks/{TASK}/progress", {"agent": "a", "note": "x", "pct": 50, "step": "s"}),
    ("POST", "/api/tasks/{TASK}/result", {"agent": "a", "result": "x", "passed": True, "artifacts": ["a"]}),
    ("POST", "/api/tasks/{TASK}/blocked", {"agent": "a", "reason": "x"}),
    ("POST", "/api/agents", {"name": "ugly-agent", "kind": "worker", "skills": ["x"], "host": "h", "notes": "n"}),
    ("POST", "/api/session-events", {"kind": "stop", "session_id": "s", "session_key": "k", "host": "h", "payload": {"a": 1}}),
    ("POST", "/api/sprints", {"name": "s", "goal": "g", "project_id": "p_missing", "start_date": "2026-12-28", "end_date": "2027-01-03"}),
    ("POST", "/api/cycles/reorder", {"sprint_id": "s_missing", "order": ["t_a"]}),
    ("PATCH", "/api/tasks/{TASK}/sprint", {"sprint_id": "s_missing"}),
    ("PATCH", "/api/tasks/{TASK}/pin-bottom", {"pinned": True}),
    ("POST", "/api/usage/ollama-completion", {"model": "glm-5.4", "usage": {"prompt_tokens": 10, "completion_tokens": 5}, "metadata": {"a": 1}}),
]
HTTP_READERS = [("/api/tasks", ["offset", "limit", "backlog"]), ("/api/search", ["q", "limit"]), ("/api/activity", ["limit"]),
                ("/api/usage", ["limit"]), ("/api/review-queue", ["days"]), ("/api/day-plan", ["date"]),
                ("/api/cycles/calendar", ["weeks_back", "weeks_fwd"]), ("/api/crm/stale", ["days", "include_stalled"]),
                ("/api/crm/cash-flow", ["date"]), ("/api/scorecard", ["week"]),
                ("/api/pipeline-math", ["revenue_goal", "avg_ticket"]), ("/api/suggestions", ["status", "limit"]),
                ("/api/archive", ["group"])]
QUERY_VALUES = ["abc", "-1", "0", "99999999999999999999", "1e999", "NaN", "Infinity", "", "%00", "1,500.00",
                "1.500%2C00", "2026-02-30", "2026-W53", "31%2F12%2F2026", "%E2%80%AE", "..%2F..%2Fetc%2Fpasswd",
                "9" * 400, "true", "null", "%C3%B1and%C3%BA", "%FF%FE"]
QUERY_KINDS = ["numbers", "nan-infinity", "empty", "nul", "amount-formats", "odd-dates", "spanish-unicode",
               "path-traversal", "invalid-utf8", "duplicate-keys"]


def http_cases(c):
    rng = c.rng
    surface = "orchestrator/dashboard/api.py"
    json_type = {"Content-Type": "application/json"}

    def request(method, path, body=b"", headers=json_type):
        return {"method": method, "path": path, "headers": dict(headers),
                "body": body if isinstance(body, str) else enc(body)}

    def http(verb, kind, requests, store="atomic", **kw):
        """One process, one or more requests: the stdin is one JSON request per line."""
        data = "".join(json.dumps(r, sort_keys=True) + "\n" for r in requests)
        c.add(surface, verb, kind, [], stdin=data, json_out=True, stdout_format="jsonl", store=store,
              secs=kw.pop("secs", 20), **kw)

    for method, path, valid in HTTP_WRITERS:
        verb = (method + path.replace("/api", "").replace("{TASK}", "task").replace("/", "-")).lower()
        good = dumps(valid).encode()
        batch = [request(method, path, data) for data in (
            good, b"", b" \n\t ", ugly.truncated(good, rng), ugly.bom(good), ugly.crlf(json.dumps(valid, indent=2).encode()),
            ugly.nul(good, rng), ugly.invalid_utf8(good, rng), b"null", b"[]", b"3", b'"x"', b"true",
            ugly.duplicate_keys([(k, v) for k, v in valid.items()] + [(k, None) for k in valid]).encode())]
        for _kind, pool in VALUE_POOLS:
            for value in ugly.pick(pool, rng, 3):
                batch.append(request(method, path, dumps({k: value for k in valid}).encode()))
        http(verb, "body", batch,
             kinds=["empty", "whitespace", "truncated", "bom", "crlf", "nul", "invalid-utf8", "wrong-type",
                    "duplicate-keys"] + VALUE_KINDS[1:],
             note="a plausible body; byte-level ugliness; bodies that are valid JSON but not an object; "
                  "then every field set to each sampled ugly value")
    method, path = "POST", "/api/session-events"
    valid = {"kind": "stop", "session_id": "s", "session_key": "k", "host": "h", "payload": {"a": 1}}
    good = dumps(valid).encode()
    http("post-session-events", "deep-nesting",
         [request(method, path, ('{"kind": "stop", "payload": ' + ugly.deep_nesting(100000, '{"a":', "}") + "}").encode()),
          request(method, path, ('{"kind": "stop", "payload": ' + ugly.deep_nesting(100000) + "}").encode())])
    http("post-session-events", "long-line", [request(method, path, long_line('{"kind": "stop", "host": "', '"}'))],
         note="a body over the 1 MB limit must be refused, not parsed")
    http("post-session-events", "long-line",
         [request(method, path, ugly.expand('{"kind": "stop", "host": "', "A", 900000, '"}'))],
         note="a body just under the 1 MB limit")
    http("post-session-events", "wrong-type",
         [request(method, path, good, {"Content-Type": "text/plain"}), request(method, path, good, {}),
          request(method, path, good, {"Content-Type": "application/json; charset=latin-1"}),
          request(method, path, good, {"Content-Type": "multipart/form-data; boundary=x"}),
          request(method, path, good, {"Content-Type": "application/json", "Content-Encoding": "gzip"})],
         note="the wrong, a missing and a lying content type")
    idents = ["..%2F..%2F..%2Fetc%2Fpasswd", "%00", "t_%E2%80%AE", "a" * 4000, "%F0%9F%8E%89", "-1", "null", "%2e%2e", "%FF"]
    http("get-by-id", "path-traversal", [request("GET", f"/api/tasks/{i}", headers={}) for i in idents]
         + [request("GET", f"/api/tasks/{i}/history", headers={}) for i in idents]
         + [request("GET", f"/api/context/{i}/{i}", headers={}) for i in idents], store="unchanged",
         kinds=["path-traversal", "nul", "invalid-utf8", "spanish-unicode", "long-line"])
    http("patch-by-id", "path-traversal", [request("PATCH", f"/api/tasks/{i}", b'{"title": "x"}') for i in idents]
         + [request("POST", f"/api/tasks/{i}/comments", b'{"text": "x"}') for i in idents],
         kinds=["path-traversal", "nul", "invalid-utf8", "spanish-unicode", "long-line"])
    for path, params in HTTP_READERS:
        verb = "get" + path.replace("/api", "").replace("/", "-")
        batch = [request("GET", path, headers={})]
        batch += [request("GET", path + "?" + "&".join(f"{p}={value}" for p in params), headers={})
                  for value in QUERY_VALUES]
        batch.append(request("GET", path + "?" + "&".join(f"{p}=1&{p}=2" for p in params), headers={}))
        http(verb, "query", batch, store="unchanged", kinds=QUERY_KINDS,
             note="no parameters, then every query parameter set to each ugly value, then given twice")

    # A body that validation rejects must come back 422 with the rule that fired,
    # also when it holds NaN or Infinity (the echo of the input is then not JSON).
    batch = [request("PATCH", "/api/tasks/t_missing", ('{"title": %s}' % value).encode())
             for value in ("NaN", "Infinity", "-Infinity", "[1]")]
    http("rejected", "nan-infinity", batch, store="unchanged",
         stdout_has=['{"n": %d, "method": "PATCH", "status": 422, "rules": ["string_type"]}' % n for n in (1, 2, 3, 4)],
         note="title is not a string: three non-finite numbers and, as the control, a list")


BUILDERS = [store_cases, ledger_cases, hook_cases, frontmatter_cases, transcript_cases, provider_cases,
            config_cases, mcp_cases, http_cases]


def build(seed, keep=GROUP_KEEP):
    corpus = Corpus(seed)
    for builder in BUILDERS:
        builder(corpus)
    corpus.thin(keep)
    return corpus


def coverage(corpus):
    kinds, surfaces = {}, {}
    for case in corpus.cases.values():
        surfaces[case["surface"]] = surfaces.get(case["surface"], 0) + 1
        for kind in case["kinds"]:
            kinds.setdefault(kind, set()).add(case["surface"])
    return kinds, surfaces


def same_tree(a, b):
    cmp = filecmp.dircmp(a, b)
    if cmp.left_only or cmp.right_only or cmp.funny_files:
        return False
    _match, mismatch, errors = filecmp.cmpfiles(a, b, cmp.common_files, shallow=False)
    if mismatch or errors:
        return False
    return all(same_tree(os.path.join(a, d), os.path.join(b, d)) for d in cmp.common_dirs)


def main(argv=None):
    ap = argparse.ArgumentParser(description="build the ugly-input corpus (seeded, deterministic)")
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--out", default=os.path.join(HERE, "cases"))
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--coverage", action="store_true")
    ap.add_argument("--keep", type=int, default=GROUP_KEEP,
                    help="cases kept per group; 0 writes the full corpus (give --out)")
    args = ap.parse_args(argv)

    if args.coverage:
        kinds, surfaces = coverage(build(args.seed))
        for kind in ugly.KINDS:
            print(f"{kind:18} {len(kinds.get(kind, ())):3} surfaces")
        for surface in sorted(surfaces):
            print(f"{surface:34} {surfaces[surface]:4} cases")
        print(f"total {sum(surfaces.values())} cases, {len(surfaces)} surfaces")
        return 0

    if args.check:
        scratch = tempfile.mkdtemp(prefix="ugly-gen-")
        try:
            first, second, other = (os.path.join(scratch, n) for n in ("a", "b", "c"))
            build(args.seed).write(first)
            build(args.seed).write(second)
            build(args.seed + 1).write(other)
            problems = []
            if not same_tree(first, second):
                problems.append("two runs with the same seed differ")
            if not same_tree(first, os.path.join(HERE, "cases")):
                problems.append("the committed corpus is not what the generator produces (run gen.py)")
            if same_tree(first, other):
                problems.append("a different seed produced the same corpus (the seed is not used)")
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        for problem in problems:
            print(f"gen --check: {problem}", file=sys.stderr)
        return 1 if problems else 0

    corpus = build(args.seed, args.keep)
    corpus.write(args.out)
    print(f"gen: {len(corpus.cases)} cases, seed {args.seed}, written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
