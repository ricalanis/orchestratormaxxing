#!/usr/bin/env python3
"""R05 (question 5). Candidate rule, not ratified.

Each scenario makes the same call twice with the same arguments, the way a
caller does when the first answer never reached it, and counts the rows.

Deals, cost rows and failure strikes go through the real functions on a
scratch database. Task creation is different: the orchestrator shells out to
the Hermes kernel CLI, which lives outside this repository. That scenario puts
a stand-in CLI first on PATH. The stand-in stores one row per create and keeps
a single row for two creates that carry the same `--idempotency-key` (the
kernel's own tasks table has that column), so what the scenario measures is
the orchestrator's side: whether it sends a key or looks the task up first.
Whether the kernel de-duplicates creates that carry no key is not measured.
"""
import os
import stat
import subprocess
import sys
from pathlib import Path

import dfi
import fx
import rules

RULE = "A retry never creates a second row: creating the same deal, cost row, failure strike or task twice returns the first"

_STUB = r'''#!/usr/bin/env python3
"""Stand-in for `hermes kanban create`: one row per create, one row per key."""
import json, os, sqlite3, sys, uuid
a = sys.argv[1:]
if a[:2] != ["kanban", "create"] or len(a) < 3:
    sys.exit(64)
opt = lambda name: a[a.index(name) + 1] if name in a else None
key = opt("--idempotency-key")
conn = sqlite3.connect(os.environ["HERMES_KANBAN_DB"])
row = conn.execute("SELECT id FROM tasks WHERE idempotency_key = ?", (key,)).fetchone() if key else None
if row:
    tid = row[0]
else:
    tid = "t_" + uuid.uuid4().hex[:8]
    conn.execute("INSERT INTO tasks (id, title, body, assignee, status, created_by, created_at, "
                 "idempotency_key) VALUES (?,?,?,?,?,?,?,?)",
                 (tid, a[2], opt("--body"), opt("--assignee"), "ready", opt("--created-by"), 1, key))
    conn.commit()
print(json.dumps({"id": tid}))
'''


def _kernel_stub() -> str:
    """Install the stand-in CLI inside this fixture's sandbox, first on PATH."""
    bindir = Path(os.environ["DFI_SBX"]) / "stub-bin"
    bindir.mkdir(parents=True, exist_ok=True)
    dfi.guard(bindir)
    exe = bindir / "hermes"
    exe.write_text(_STUB)
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    os.environ["PATH"] = f"{bindir}{os.pathsep}{os.environ['PATH']}"
    from dashboard import db
    rules.need(db.hermes_bin() == str(exe), f"the orchestrator resolved {db.hermes_bin()}, "
                                            "not the stand-in CLI")
    return str(exe)


def _count(path, sql, *args) -> int:
    return dfi.q(path, sql, *args)[0]["n"]


def _claimed_task(path, tid: str, agent: str) -> None:
    from dashboard import loop
    dfi.x(path, "INSERT INTO tasks (id, title, status, created_at) VALUES (?, ?, 'ready', 1)",
          tid, f"fixture {tid}")
    fx.ok(loop.claim_task(tid, agent), "claimed", "claim_task")


DEAL = dict(title="Diagnóstico inicial", stage="lead", value=50_000)
COST = dict(source="linkedin", cost_mxn=5_000, month="2026-11", notes="anuncios")
FAILURE = "contract failed: 2 assertions"
TASK = dict(title="Revisar el contrato marco", body="Encontrado durante el trabajo.",
            reason="needs the operator", agent="agent-a")


def control():
    # One call each stores one row; the stand-in keeps one row for a repeated key.
    crm, path = fx.crm_db()
    from dashboard import growth, loop
    acct = fx.account(crm)
    fx.deal(crm, acct, **DEAL)
    fx.ok(growth.add_acquisition_cost(**COST), "ok", "add_acquisition_cost")
    _claimed_task(path, "t_strike", "agent-a")
    fx.ok(loop.report_result("t_strike", FAILURE, passed=False, agent="agent-a"),
          "failed", "report_result(failed)")
    exe = _kernel_stub()
    fx.ok(loop.escalate_discovery(**TASK), "created", "escalate_discovery")
    for _ in range(2):
        r = subprocess.run([exe, "kanban", "create", "Con llave", "--json",
                            "--idempotency-key", "k-1"], capture_output=True, text=True)
        rules.need(r.returncode == 0, f"stand-in CLI failed: {r.stderr}")
    return [
        rules.measure("deals stored after one create",
                      _count(path, "SELECT COUNT(*) AS n FROM deals WHERE title = ?",
                             DEAL["title"]), 1),
        rules.measure("cost rows stored after one create",
                      _count(path, "SELECT COUNT(*) AS n FROM acquisition_costs"), 1),
        rules.measure("failure strikes on the task after one failed result",
                      _count(path, "SELECT consecutive_failures AS n FROM tasks "
                                   "WHERE id = 't_strike'"), 1),
        rules.measure("tasks stored after one escalation",
                      _count(path, "SELECT COUNT(*) AS n FROM tasks WHERE title = ?",
                             TASK["title"]), 1),
        rules.measure("tasks the stand-in CLI stored for two creates with the same key",
                      _count(path, "SELECT COUNT(*) AS n FROM tasks WHERE title = 'Con llave'"), 1),
    ]


def deal_created_twice():
    crm, path = fx.crm_db()
    acct = fx.account(crm)
    for _ in range(2):
        crm.create_deal(acct, **DEAL)
    return [rules.measure("deals stored after the same create_deal call was made twice",
                          _count(path, "SELECT COUNT(*) AS n FROM deals WHERE title = ?",
                                 DEAL["title"]), 1)]


def cost_row_created_twice():
    _, path = fx.crm_db()
    from dashboard import growth
    for _ in range(2):
        growth.add_acquisition_cost(**COST)
    spend = dfi.q(path, "SELECT COALESCE(SUM(cost_mxn), 0) AS n FROM acquisition_costs")[0]["n"]
    return [
        rules.measure("cost rows stored after the same add_acquisition_cost call was made twice",
                      _count(path, "SELECT COUNT(*) AS n FROM acquisition_costs"), 1),
        rules.measure("acquisition spend those rows add up to", spend, COST["cost_mxn"]),
    ]


def failure_strike_recorded_twice():
    _, path = fx.crm_db()
    from dashboard import loop
    _claimed_task(path, "t_strike", "agent-a")
    for _ in range(2):
        loop.report_result("t_strike", FAILURE, passed=False, agent="agent-a")
    return [rules.measure("failure strikes on the task after the same failed result was "
                          "reported twice",
                          _count(path, "SELECT consecutive_failures AS n FROM tasks "
                                       "WHERE id = 't_strike'"), 1)]


def task_created_twice():
    _, path = fx.crm_db()
    from dashboard import loop
    _kernel_stub()
    for _ in range(2):
        loop.escalate_discovery(**TASK)
    return [rules.measure("tasks stored after the same escalation was sent twice "
                          "(stand-in kernel CLI that honours an idempotency key)",
                          _count(path, "SELECT COUNT(*) AS n FROM tasks WHERE title = ?",
                                 TASK["title"]), 1)]


if __name__ == "__main__":
    rules.main("R05", RULE, control, {
        "deal_created_twice": deal_created_twice,
        "cost_row_created_twice": cost_row_created_twice,
        "failure_strike_recorded_twice": failure_strike_recorded_twice,
        "task_created_twice": task_created_twice,
    })
