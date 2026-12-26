#!/usr/bin/env python3
"""Pure-policy checks for bin/attention-budget (called by run.sh).

The policy is imported and called directly. The expected outcome of every event
comes from an oracle written here, independently of the tool: it marks each
protected minute of the week in a flat array and steps through it, where the
tool does interval arithmetic. Agreement between the two is the contract.

The schedule below is synthetic. It is nobody's calendar.
"""
from __future__ import annotations

import ast
import builtins
import importlib.machinery
import importlib.util
import random
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta

WEEK_MINUTES = 7 * 24 * 60
BASE = datetime(2026, 1, 5)          # a Monday; stream second 0 is its midnight
SEED = 20261224
DAYS = 14

POLICY = {
    "version": 1,
    "blocks": [
        {"name": "alpha", "days": ["mon", "tue", "wed", "thu", "fri"],
         "start": "10:10", "end": "16:40"},
        # Runs past midnight and holds needs-input.
        {"name": "beta", "days": [0, 1, 2, 3, 4, 5, 6],
         "start": "23:20", "end": "05:50", "needs_input": "hold"},
        # Starts the minute beta ends: one span on weekdays.
        {"name": "gamma", "days": ["mon", "tue", "wed", "thu", "fri"],
         "start": "05:50", "end": "07:15"},
        # A label only. It protects nothing.
        {"name": "label", "days": ["sat"], "start": "11:05", "end": "13:35",
         "protected": False},
    ],
    "engaged_minutes": 20,
    "max_hold_minutes": 720,
    "load_hold_minutes": 15,
    "echo_seconds": 90,
    "dedupe_seconds": 300,
}

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    if ok:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name}" + (f": {detail}" if detail else ""))
        failures.append(name)


def load_tool(path: str):
    sys.dont_write_bytecode = True
    loader = importlib.machinery.SourceFileLoader("attention_budget_under_test", path)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


# ── the oracle ──────────────────────────────────────────────────────────────

def _minutes(clock: str) -> int:
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


def _day(value) -> int:
    names = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    return value if isinstance(value, int) else names.index(value)


def build_oracle(policy: dict):
    """protected[m] and ask_mode[m] for every minute of the week."""
    protected = [False] * WEEK_MINUTES
    ask_mode: list[str | None] = [None] * WEEK_MINUTES
    for block in policy["blocks"]:            # earlier blocks win
        if not block.get("protected", True):
            continue
        start, end = _minutes(block["start"]), _minutes(block["end"])
        length = (end - start) % (24 * 60) or 24 * 60
        for day in block["days"]:
            first = _day(day) * 24 * 60 + start
            for step in range(length):
                minute = (first + step) % WEEK_MINUTES
                protected[minute] = True
                if ask_mode[minute] is None:
                    ask_mode[minute] = block.get("needs_input", "send")
    return protected, ask_mode


def minute_of_week(ts: float) -> int:
    return int(ts // 60) % WEEK_MINUTES


def span_end(protected, ts: float) -> float | None:
    """First instant at or after `ts` that is not protected."""
    minute = int(ts // 60)
    for _ in range(WEEK_MINUTES + 1):
        if not protected[minute % WEEK_MINUTES]:
            return minute * 60.0
        minute += 1
    return None


def next_protected(protected, ts: float) -> float | None:
    minute = int(ts // 60) + 1
    for _ in range(WEEK_MINUTES + 1):
        if protected[minute % WEEK_MINUTES]:
            return minute * 60.0
        minute += 1
    return None


def expected(event: dict, policy: dict, protected, ask_mode, load: str,
             duplicate: bool, echo: bool):
    """(action, release_ts) the policy must produce for this event."""
    if duplicate or echo:
        return "drop", None
    ts = event["ts"]
    kind = "needs_input" if event["kind"] == "idle" else event["kind"]
    cap = policy["max_hold_minutes"] * 60.0
    minute = minute_of_week(ts)
    if protected[minute]:
        end = span_end(protected, ts)
        release = ts + cap if end is None else min(end, ts + cap)
        if kind == "needs_input":
            return ("hold", release) if ask_mode[minute] == "hold" else ("send", None)
        engaged = event.get("engaged_s")
        if engaged is not None and 0 <= engaged <= policy["engaged_minutes"] * 60:
            return "send", None
        return "hold", release
    if kind == "needs_input":
        return "send", None
    hold = policy["load_hold_minutes"] * 60.0
    if hold > 0 and load == "high":
        upcoming = next_protected(protected, ts)
        if upcoming is None or ts + hold < upcoming:
            return "hold", ts + hold
    return "send", None


# ── the synthetic stream ────────────────────────────────────────────────────

def build_stream(rng: random.Random):
    """Events over DAYS days, with planted duplicates and idle echoes.

    Returns (events, load_by_id, planted_duplicates, planted_echoes).
    """
    sessions = [f"s{n}" for n in range(12)]
    events, loads, duplicates, echoes = [], {}, set(), set()
    used: set[float] = set()

    def stamp() -> float:
        while True:
            value = round(rng.uniform(0, DAYS * 86400 - 400), 3)
            if value not in used:
                used.add(value)
                return value

    for index in range(1800):
        roll = rng.random()
        kind = "done" if roll < 0.78 else "needs_input" if roll < 0.94 else "idle"
        event = {"id": f"ev{index}", "kind": kind, "session": rng.choice(sessions),
                 "ts": stamp()}
        if kind == "done" and rng.random() < 0.6:
            event["engaged_s"] = round(rng.choice([5, 40, 300, 1100, 1300, 4000, 90000])
                                       * rng.uniform(0.5, 1.0), 1)
        events.append(event)
        loads[event["id"]] = rng.choice(["high", "normal", "unknown", "high"])

    originals = list(events)
    # The same event submitted twice (a hook that fired twice).
    for event in rng.sample([e for e in originals if e["kind"] != "idle"], 140):
        copy = dict(event, ts=round(event["ts"] + rng.uniform(0.5, 200), 3))
        copy["_dup"] = True
        events.append(copy)
        duplicates.add(id(copy))
    # An idle prompt that repeats the "done" of the same session a minute on.
    done = [e for e in originals if e["kind"] == "done"]
    for number, event in enumerate(rng.sample(done, 90)):
        echo = {"id": f"echo{number}", "kind": "idle", "session": event["session"],
                "ts": round(event["ts"] + rng.uniform(55, 75), 3)}
        events.append(echo)
        loads[echo["id"]] = "normal"
        echoes.add(echo["id"])
    events.sort(key=lambda e: e["ts"])
    return events, loads, duplicates, echoes


def natural_echo(event: dict, events: list[dict], window: float) -> bool:
    """An idle event that happens to follow a delivered-or-held done of its
    own session inside the window, planted or not."""
    if event["kind"] != "idle":
        return False
    return any(o["kind"] == "done" and not o.get("_dup")
               and o["session"] == event["session"]
               and 0 <= event["ts"] - o["ts"] <= window
               for o in events)


# ── checks ──────────────────────────────────────────────────────────────────

PURE = ("decide", "_decide", "_decision", "_number", "parse_schedule", "week_second",
        "blocks_at", "span_end_offset", "next_protected_offset", "due",
        "level_from_rows", "simulate")
BANNED_NAMES = {"open", "os", "time", "sys", "socket", "subprocess", "Path", "_now_ts",
                "load_policy", "read_load", "_read_state", "_write_state", "print"}
BANNED_ATTRS = {"now", "today", "utcnow", "fromtimestamp", "read_text", "write_text"}


def check_purity(tool, path: str) -> None:
    tree = ast.parse(open(path, encoding="utf-8").read())
    found = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in PURE:
            bad = sorted({n.id for n in ast.walk(node)
                          if isinstance(n, ast.Name) and n.id in BANNED_NAMES}
                         | {n.attr for n in ast.walk(node)
                            if isinstance(n, ast.Attribute) and n.attr in BANNED_ATTRS})
            found[node.name] = bad
    missing = [name for name in PURE if name not in found]
    check("C1a every pure function exists", not missing, f"missing {missing}")
    dirty = {name: bad for name, bad in found.items() if bad}
    check("C1b pure functions name no clock, file or process API", not dirty, str(dirty))

    # Run the policy with the clock, the disk and the network made to explode.
    schedule = tool.parse_schedule(POLICY)

    def boom(*_args, **_kwargs):
        raise AssertionError("the policy touched the outside world")

    saved = (builtins.open, time.time, time.monotonic, socket.socket, subprocess.Popen)
    builtins.open = boom
    time.time = time.monotonic = boom
    socket.socket = subprocess.Popen = boom
    try:
        verdicts = [
            tool.decide({"id": "a", "kind": "done", "session": "s", "ts": 1.0},
                        BASE + timedelta(hours=11), schedule, {"level": "high"}, ()),
            tool.decide({"id": "b", "kind": "needs_input", "session": "s", "ts": 2.0},
                        BASE + timedelta(hours=2), schedule, None, ()),
            tool.decide({"id": "c", "kind": "done", "session": "s", "ts": 3.0},
                        BASE + timedelta(hours=20), schedule, {"level": "high"}, ()),
        ]
        result = tool.simulate(
            [{"id": "x", "kind": "done", "session": "s", "ts": 11 * 3600.0}],
            schedule, lambda ts: BASE + timedelta(seconds=ts))
    finally:
        (builtins.open, time.time, time.monotonic,
         socket.socket, subprocess.Popen) = saved
    check("C1c decide runs with clock, disk and network disabled",
          [v["action"] for v in verdicts] == ["hold", "hold", "hold"]
          and len(result["deliveries"]) == 1,
          str([v["action"] for v in verdicts]))


def check_stream(tool) -> None:
    schedule = tool.parse_schedule(POLICY)
    protected, ask_mode = build_oracle(POLICY)
    events, loads, duplicates, echoes = build_stream(random.Random(SEED))

    def to_local(ts):
        return BASE + timedelta(seconds=ts)

    def load_at_factory():
        by_ts = {e["ts"]: loads.get(e["id"], "normal") for e in events}
        return lambda ts: {"level": by_ts[ts]}

    result = tool.simulate(events, schedule, to_local, load_at_factory())
    again = tool.simulate(events, schedule, to_local, load_at_factory())
    check("C2a the simulation is deterministic", result == again)

    outcomes = result["outcomes"]
    check("C2b one outcome per submitted event", len(outcomes) == len(events),
          f"{len(outcomes)} outcomes for {len(events)} events")

    wrong, late, checked_holds = [], [], 0
    window = POLICY["echo_seconds"]
    for event, outcome in zip(events, outcomes):
        is_dup = id(event) in duplicates
        is_echo = (not is_dup) and natural_echo(event, events, window)
        action, release = expected(event, POLICY, protected, ask_mode,
                                   loads.get(event["id"], "normal"), is_dup, is_echo)
        if outcome["action"] != action:
            wrong.append((event["id"], event["kind"], outcome["action"], action,
                          outcome["reason"]))
            continue
        if action == "hold":
            checked_holds += 1
            if abs(outcome["release_ts"] - release) > 1e-3:
                late.append((event["id"], outcome["release_ts"] - release))
    check("C2c every decision matches the independent oracle", not wrong,
          f"{len(wrong)} differ, first {wrong[:3]}")
    check("C2d nothing is held past the end of its protected span", not late,
          f"{len(late)} holds off by seconds {late[:3]}")
    check("C2e the stream exercises holds, sends and drops",
          checked_holds > 200
          and sum(1 for o in outcomes if o["action"] == "send") > 200
          and sum(1 for o in outcomes if o["action"] == "drop") > 150,
          f"holds {checked_holds}")

    # Exactly once: every distinct id is in exactly one delivery, except an idle
    # echo, which is in none because the done it repeats is delivered.
    counts: dict[str, int] = {}
    for delivery in result["deliveries"]:
        for event_id in delivery["ids"]:
            counts[event_id] = counts.get(event_id, 0) + 1
    distinct = {e["id"]: e for e in events if id(e) not in duplicates}
    echo_ids = {e["id"] for e in distinct.values() if natural_echo(e, events, window)}
    check("C2f the planted echoes are all recognised", echoes <= echo_ids,
          f"{len(echoes - echo_ids)} planted echoes not recognised")
    twice = sorted(i for i, n in counts.items() if n > 1)
    missing = sorted(i for i in distinct if i not in echo_ids and counts.get(i, 0) == 0)
    stray = sorted(i for i in echo_ids if counts.get(i, 0) != 0)
    check("C2g no event is delivered twice", not twice, f"{len(twice)} ids, first {twice[:3]}")
    check("C2h every event is delivered", not missing,
          f"{len(missing)} ids never delivered, first {missing[:3]}")
    check("C2i a dropped echo is not delivered", not stray, f"{stray[:3]}")

    asks = [e for e in distinct.values() if e["kind"] == "needs_input"]
    lost = [e["id"] for e in asks if counts.get(e["id"], 0) != 1]
    dropped_asks = [d for d in result["drops"]
                    if d["kind"] == "needs_input" and d["reason"] != "duplicate-id"]
    dropped_ids = sorted(d["id"] for d in result["drops"])
    check("C2o the drop list names exactly the events that were dropped",
          dropped_ids == sorted(o["id"] for o in outcomes if o["action"] == "drop")
          and len(dropped_ids) > 150, f"{len(dropped_ids)} drops listed")
    check("C2j no needs-input event is dropped",
          len(asks) > 150 and not lost and not dropped_asks,
          f"{len(lost)} lost, {len(dropped_asks)} dropped, of {len(asks)}")

    # A needs-input event outside a hold block reaches the operator at once.
    at = {}
    for delivery in result["deliveries"]:
        for event_id in delivery["ids"]:
            at[event_id] = delivery["at"]
    delayed = [e["id"] for e in asks
               if ask_mode[minute_of_week(e["ts"])] != "hold" and at[e["id"]] != e["ts"]]
    check("C2k needs-input outside a hold block is not delayed", not delayed,
          f"{len(delayed)} delayed")

    # A digest never lands inside a protected minute.
    inside = [d["at"] for d in result["deliveries"]
              if d["type"] == "digest" and protected[minute_of_week(d["at"])]]
    check("C2l no digest is delivered inside a protected block", not inside,
          f"{len(inside)} digests inside")
    digests = [d for d in result["deliveries"] if d["type"] == "digest"]
    first = [d for d in digests if "needs_input" in d["kinds"] and "done" in d["kinds"]]
    ordered = all(d["kinds"].index("done") > max(i for i, k in enumerate(d["kinds"])
                                                 if k != "done") for d in first)
    check("C2m a digest lists needs-input before done", bool(first) and ordered,
          f"{len(first)} mixed digests")

    # A releaser that only runs every five minutes is never early and at most
    # one period late.
    ticked = tool.simulate(events, schedule, to_local, load_at_factory(), tick=300.0)
    release = {o["id"]: o["release_ts"] for o in ticked["outcomes"] if o["action"] == "hold"}
    slack = [d["at"] - release[i] for d in ticked["deliveries"] if d["type"] == "digest"
             for i in d["ids"]]
    on_the_tick = all(d["at"] % 300.0 == 0 for d in ticked["deliveries"]
                      if d["type"] == "digest")
    check("C2n a five-minute releaser fires on its ticks, never early, under one period late",
          bool(slack) and on_the_tick and min(slack) >= 0 and 0 < max(slack) < 300.0,
          f"min {min(slack) if slack else None} max {max(slack) if slack else None}")


def check_scenarios(tool) -> None:
    schedule = tool.parse_schedule(POLICY)

    def at(day: int, clock: str) -> datetime:
        return BASE + timedelta(days=day, minutes=_minutes(clock))

    def run(kind, when, **extra):
        event = {"id": "one", "kind": kind, "session": "s", "ts": 0.0}
        event.update(extra.pop("event", {}))
        return tool.decide(event, when, schedule, extra.get("load"), extra.get("pending", ()))

    cases = [
        ("done inside a block is held to its end",
         run("done", at(0, "12:00")), "hold", at(0, "16:40")),
        ("needs-input inside a send block goes out",
         run("needs_input", at(0, "12:00")), "send", None),
        ("needs-input inside a hold block waits for the span end",
         run("needs_input", at(1, "02:00")), "hold", at(1, "07:15")),
        ("adjoining blocks form one span",
         run("done", at(2, "23:45")), "hold", at(3, "07:15")),
        ("a span that does not adjoin ends at its own block",
         run("done", at(4, "23:45")), "hold", at(5, "05:50")),
        ("a span wraps from Sunday into Monday",
         run("done", at(6, "23:50")), "hold", at(7, "07:15")),
        ("the last minute of a block is still protected",
         run("done", at(0, "16:39")), "hold", at(0, "16:40")),
        ("the end minute of a block is open",
         run("done", at(0, "16:40")), "send", None),
        ("a label block protects nothing",
         run("done", at(5, "12:00")), "send", None),
        ("an engaged operator gets the done at once",
         run("done", at(0, "12:00"), event={"engaged_s": 600}), "send", None),
        ("engagement outside the window does not count",
         run("done", at(0, "12:00"), event={"engaged_s": 1201}), "hold", at(0, "16:40")),
        ("high load in open time holds for the configured minutes",
         run("done", at(0, "19:20"), load={"level": "high"}), "hold", at(0, "19:35")),
        ("high load is ignored when a block starts before the hold ends",
         run("done", at(0, "10:02"), load={"level": "high"}), "send", None),
        ("normal load in open time sends",
         run("done", at(0, "19:20"), load={"level": "normal"}), "send", None),
        ("an unknown load in open time sends",
         run("done", at(0, "19:20"), load=None), "send", None),
        ("needs-input ignores load",
         run("needs_input", at(0, "19:20"), load={"level": "high"}), "send", None),
        ("an id already pending is a duplicate",
         run("done", at(0, "19:20"), pending=({"id": "one", "kind": "done"},)), "drop", None),
        ("idle after a done of the same session is an echo",
         run("idle", at(0, "19:20"), event={"ts": 100.0},
             pending=({"id": "d", "kind": "done", "session": "s", "ts": 40.0},)), "drop", None),
        ("idle after a done of another session is a request",
         run("idle", at(0, "19:20"), event={"ts": 100.0},
             pending=({"id": "d", "kind": "done", "session": "other", "ts": 40.0},)),
         "send", None),
        ("idle long after a done is a request",
         run("idle", at(0, "19:20"), event={"ts": 400.0},
             pending=({"id": "d", "kind": "done", "session": "s", "ts": 40.0},)), "send", None),
        ("an idle request inside a hold block is held, not dropped",
         run("idle", at(1, "02:00")), "hold", at(1, "07:15")),
        ("an unknown kind is sent", run("mystery", at(0, "12:00")), "send", None),
        ("engagement of zero seconds counts",
         run("done", at(0, "12:00"), event={"engaged_s": 0}), "send", None),
        ("engagement exactly at the window counts",
         run("done", at(0, "12:00"), event={"engaged_s": 1200}), "send", None),
        ("a hold that would end exactly as a block starts is not taken",
         run("done", at(0, "09:55"), load={"level": "high"}), "send", None),
        ("a hold that ends a minute before a block starts is taken",
         run("done", at(0, "09:54"), load={"level": "high"}), "hold", at(0, "10:09")),
        ("an idle event with no timestamp is a request, not an error",
         run("idle", at(1, "02:00"), event={"ts": None},
             pending=({"id": "d", "kind": "done", "session": "s", "ts": 40.0},)),
         "hold", at(1, "07:15")),
        ("an echo exactly at the window edge is still an echo",
         run("idle", at(0, "19:20"), event={"ts": 130.0},
             pending=({"id": "d", "kind": "done", "session": "s", "ts": 40.0},)), "drop", None),
        ("an idle event at the same instant as the done is an echo",
         run("idle", at(0, "19:20"), event={"ts": 40.0},
             pending=({"id": "d", "kind": "done", "session": "s", "ts": 40.0},)), "drop", None),
        ("an idle event after a request of the same session is a request",
         run("idle", at(0, "19:20"), event={"ts": 100.0},
             pending=({"id": "d", "kind": "needs_input", "session": "s", "ts": 40.0},)),
         "send", None),
        ("an idle event before the done it would repeat is a request",
         run("idle", at(0, "19:20"), event={"ts": 30.0},
             pending=({"id": "d", "kind": "done", "session": "s", "ts": 40.0},)), "send", None),
    ]
    for name, verdict, action, release in cases:
        ok = verdict["action"] == action and verdict["release_at"] == release
        check(f"C3 {name}", ok, f"got {verdict['action']} {verdict['release_at']}")

    # Fail open: nothing the caller passes may raise or swallow the event.
    broken = [
        tool.decide(None, at(0, "12:00"), schedule),
        tool.decide({"kind": "done"}, at(0, "12:00"), {}),
        tool.decide({"kind": "done"}, "not a datetime", schedule),
        tool.decide({"kind": "done"}, at(0, "12:00"), schedule, "noise", [None, 7]),
    ]
    check("C3 malformed input is sent, never dropped or raised",
          [b["action"] for b in broken] == ["send", "send", "send", "hold"],
          str([(b["action"], b["reason"]) for b in broken]))

    near = run("done", at(0, "10:02"), load={"level": "high"})
    check("C3 the block-near send says why", near["reason"] == "load-high-block-near",
          near["reason"])
    plain = tool.parse_schedule(dict(POLICY, engaged_minutes=0, load_hold_minutes=0,
                                     echo_seconds=0))
    verdicts = [
        tool.decide({"id": "k", "kind": "done", "engaged_s": 0}, at(0, "12:00"), plain),
        tool.decide({"id": "k", "kind": "done"}, at(0, "19:20"), plain, {"level": "high"}),
        tool.decide({"id": "k", "kind": "idle", "session": "s", "ts": 40.0}, at(0, "19:20"),
                    plain, None, ({"id": "d", "kind": "done", "session": "s", "ts": 40.0},)),
    ]
    check("C3 a knob at zero switches its rule off",
          [v["action"] for v in verdicts] == ["hold", "send", "send"],
          str([(v["action"], v["reason"]) for v in verdicts]))
    single = tool.parse_schedule({"blocks": [
        {"name": "only", "days": ["wed"], "start": "13:25", "end": "24:00"}]})
    verdict = tool.decide({"id": "z", "kind": "done"}, at(2, "23:10"), single)
    check("C3 a one-block schedule ending at midnight holds to midnight",
          verdict["action"] == "hold" and verdict["release_at"] == at(3, "00:00"), str(verdict))
    check("C3 the minute before that block is open",
          tool.decide({"id": "z", "kind": "done"}, at(2, "13:24"), single)["action"] == "send")
    full_day = tool.parse_schedule({"max_hold_minutes": 2000, "blocks": [
        {"name": "day", "days": ["wed"], "start": "13:25", "end": "13:25"}]})
    verdicts = [tool.decide({"id": "z", "kind": "done"}, when, full_day)
                for when in (at(2, "14:00"), at(3, "13:24"), at(3, "13:25"))]
    check("C3 a block whose end equals its start lasts exactly one day",
          [(v["action"], v["release_at"]) for v in verdicts]
          == [("hold", at(3, "13:25")), ("hold", at(3, "13:25")), ("send", None)],
          str(verdicts))
    beside = tool.parse_schedule({"blocks": [
        {"name": "guard", "days": ["wed"], "start": "13:25", "end": "14:35"},
        {"name": "note", "days": ["wed"], "start": "14:35", "end": "15:45", "protected": False}]})
    verdict = tool.decide({"id": "z", "kind": "done"}, at(2, "14:00"), beside)
    check("C3 a label block beside a protected block does not extend the hold",
          verdict["action"] == "hold" and verdict["release_at"] == at(2, "14:35"), str(verdict))
    tight = tool.parse_schedule(dict(POLICY, echo_seconds=1))
    verdict = tool.decide({"id": "k", "kind": "idle", "session": "s", "ts": 40.5},
                          at(0, "19:20"), tight, None,
                          ({"id": "d", "kind": "done", "session": "s", "ts": 40.0},))
    check("C3 an echo window of one second still works", verdict["action"] == "drop",
          str(verdict))
    labelled = [b["name"] for b in tool.blocks_at(schedule, tool.week_second(at(5, "12:00")))]
    guarded = tool.blocks_at(schedule, tool.week_second(at(5, "12:00")), protected_only=True)
    check("C3 a label block is reported for measurement and never as protection",
          labelled == ["label"] and guarded == [], f"{labelled} {guarded}")

    always = tool.parse_schedule({"blocks": [
        {"name": "all", "days": list(range(7)), "start": "00:00", "end": "00:00"}],
        "max_hold_minutes": 90})
    verdict = tool.decide({"id": "z", "kind": "done"}, at(2, "09:05"), always)
    check("C3 protection that never ends is capped by max_hold",
          verdict["action"] == "hold" and verdict["release_at"] == at(2, "10:35"),
          str(verdict))
    capped = tool.parse_schedule(dict(POLICY, max_hold_minutes=30))
    verdict = tool.decide({"id": "z", "kind": "done"}, at(0, "12:00"), capped)
    check("C3 a long span is capped by max_hold",
          verdict["action"] == "hold" and verdict["release_at"] == at(0, "12:30"),
          str(verdict))


def check_load_and_simulation(tool) -> None:
    levels = [
        tool.level_from_rows([{"keys": 10}, {"keys": 30}], 20),
        tool.level_from_rows([{"keys": 10}, {"keys": 29}], 20),
        tool.level_from_rows([], 20),
        tool.level_from_rows([{"keys": 500}], 0),
        tool.level_from_rows([{"keys": None}, {"keys": "many"}, "noise", {"keys": 40}], 20),
        tool.level_from_rows([{"keys": 1}], 1),
    ]
    check("C3 load is high at the threshold, normal below, unknown without data",
          levels == [{"level": "high", "minutes": 2}, {"level": "normal", "minutes": 2},
                     {"level": "unknown", "minutes": 0}, {"level": "unknown", "minutes": 1},
                     {"level": "high", "minutes": 1}, {"level": "high", "minutes": 1}],
          str(levels))

    schedule = tool.parse_schedule(POLICY)

    def to_local(ts):
        return BASE + timedelta(seconds=ts)

    hour = 3600.0
    # Events without ids still get one each, and a digest fires at its release.
    plain = tool.simulate([{"kind": "done", "session": "a", "ts": 11 * hour + 0.25},
                           {"kind": "done", "session": "b", "ts": 11 * hour + 5}],
                          schedule, to_local)
    release = 16 * hour + 40 * 60
    check("C3 a digest is delivered at the release time, not after",
          [(d["type"], d["at"], len(d["ids"])) for d in plain["deliveries"]]
          == [("digest", release, 2)] and len(set(plain["deliveries"][0]["ids"])) == 2,
          str(plain["deliveries"]))
    # A hold that ends on a fraction of a second is released on that fraction.
    odd = tool.simulate([{"id": "f", "kind": "done", "session": "a", "ts": 19 * hour + 0.25}],
                        schedule, to_local, lambda ts: {"level": "high"})
    check("C3 the default releaser adds no delay of its own",
          [d["at"] for d in odd["deliveries"]] == [19 * hour + 0.25 + 900], str(odd["deliveries"]))
    # Two events in the same instant are taken in the order given.
    tie = tool.simulate([{"id": "t1", "kind": "needs_input", "session": "a", "ts": 19 * hour},
                         {"id": "t2", "kind": "done", "session": "b", "ts": 19 * hour}],
                        schedule, to_local)
    check("C3 events at the same instant keep their order",
          [o["id"] for o in tie["outcomes"]] == ["t1", "t2"], str(tie["outcomes"]))
    # An id is remembered for dedupe_seconds after delivery and then forgotten.
    again = tool.simulate([
        {"id": "x", "kind": "done", "session": "a", "ts": 11 * hour},
        {"id": "x", "kind": "done", "session": "a", "ts": release + 200},
        {"id": "x", "kind": "done", "session": "a", "ts": release + 800},
    ], schedule, to_local)
    check("C3 a delivered id is a duplicate inside the dedupe window and new after it",
          [o["action"] for o in again["outcomes"]] == ["hold", "drop", "send"]
          and [d["at"] for d in again["deliveries"]] == [release, release + 800]
          and again["drops"] == [{"id": "x", "kind": "done", "reason": "duplicate-id"}],
          str(again["outcomes"]) + str(again["drops"]))
    # Deliveries come back in time order even when a late hold was decided first.
    mixed = tool.simulate([
        {"id": "h", "kind": "done", "session": "a", "ts": 11 * hour},
        {"id": "n", "kind": "needs_input", "session": "a", "ts": 12 * hour},
    ], schedule, to_local)
    check("C3 deliveries are returned in time order",
          [d["ids"] for d in mixed["deliveries"]] == [["n"], ["h"]], str(mixed["deliveries"]))


def check_validation(tool) -> None:
    bad = [
        ("blocks missing", {}),
        ("blocks not a list", {"blocks": {}}),
        ("a time that is not a time", {"blocks": [
            {"name": "x", "days": ["mon"], "start": "25:10", "end": "11:00"}]}),
        ("a time without a colon", {"blocks": [
            {"name": "x", "days": ["mon"], "start": "1010", "end": "11:00"}]}),
        ("an unknown day", {"blocks": [
            {"name": "x", "days": ["someday"], "start": "10:10", "end": "11:00"}]}),
        ("no days", {"blocks": [{"name": "x", "days": [], "start": "10:10", "end": "11:00"}]}),
        ("no name", {"blocks": [{"days": ["mon"], "start": "10:10", "end": "11:00"}]}),
        ("a needs_input mode nobody defined", {"blocks": [
            {"name": "x", "days": ["mon"], "start": "10:10", "end": "11:00",
             "needs_input": "drop"}]}),
        ("an hour that is not a number", {"blocks": [
            {"name": "x", "days": ["mon"], "start": "1x:30", "end": "11:00"}]}),
        ("sixty minutes", {"blocks": [
            {"name": "x", "days": ["mon"], "start": "10:60", "end": "11:00"}]}),
        ("a time past the end of the day", {"blocks": [
            {"name": "x", "days": ["mon"], "start": "10:10", "end": "24:01"}]}),
        ("day seven", {"blocks": [
            {"name": "x", "days": [7], "start": "10:10", "end": "11:00"}]}),
        ("a boolean day", {"blocks": [
            {"name": "x", "days": [True], "start": "10:10", "end": "11:00"}]}),
        ("protected that is not a boolean", {"blocks": [
            {"name": "x", "days": ["mon"], "start": "10:10", "end": "11:00", "protected": "yes"}]}),
        ("a negative window", {"blocks": [], "echo_seconds": -1}),
        ("a zero cap", {"blocks": [], "max_hold_minutes": 0}),
        ("a boolean where a number goes", {"blocks": [], "engaged_minutes": True}),
    ]
    accepted = []
    for name, raw in bad:
        try:
            tool.parse_schedule(raw)
            accepted.append(name)
        except tool.PolicyError:
            pass
    check("C4a an invalid policy is refused", not accepted, f"accepted: {accepted}")
    edge = tool.parse_schedule({"blocks": [
        {"name": "x", "days": ["sun", 6], "start": "10:59", "end": "24:00"}]})
    named = tool.parse_schedule({"max_hold_minutes": 1, "blocks": [
        {"name": "x", "days": ["Monday", " TUE "], "start": "10:10", "end": "11:10"}]})
    check("C4d full day names and a one-minute cap are valid",
          [i["start"] // 86400 for i in named["intervals"]] == [0, 1]
          and named["max_hold_minutes"] == 1, str(named))
    check("C4c the last minute of an hour and midnight as an end are valid, days dedupe",
          [(i["start"], i["end"]) for i in edge["intervals"]]
          == [(6 * 86400 + 659 * 60, 7 * 86400)], str(edge["intervals"]))
    empty = tool.parse_schedule({"blocks": []})
    verdict = tool.decide({"id": "q", "kind": "done"}, BASE, empty)
    check("C4b a policy with no blocks sends everything", verdict["action"] == "send")


def main() -> int:
    path = sys.argv[1]
    tool = load_tool(path)
    check_purity(tool, path)
    check_stream(tool)
    check_scenarios(tool)
    check_load_and_simulation(tool)
    check_validation(tool)
    if failures:
        print(f"{len(failures)} check(s) failed")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
