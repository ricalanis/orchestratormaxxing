#!/usr/bin/env python3
"""I04 — task state.

Flow: MCP `report_blocked` -> loop.report_blocked -> tasks.status='blocked',
claim released, run closed, `blocked` event. The dashboard's board move and
Today "block" reach the same function through POST /api/tasks/{id}/blocked
with no agent: that caller is the operator and may block any card.

The defect this catches: the function had no ownership check at all, so an
agent could block a task another agent held (releasing that claim and closing
its run) or move a task the operator had already accepted back to blocked.

Real boundary: a SQLite file on disk through the project's own functions. The
HTTP route cannot be imported without the web framework, so the one line that
separates the operator from an agent is asserted on the route's source.
"""
import re

import dfi

ID = "I04"
INVARIANT = "an agent can block only a task it holds or one nobody holds, never one already accepted; the operator's board can block any"

path = dfi.orch_db()
dfi.orch_migrate()
from dashboard import loop  # noqa: E402

FAR = 4102444800


def task(tid, status="ready", **cols):
    dfi.x(path, "INSERT INTO tasks (id, title, status, created_at) VALUES (?, ?, ?, 1)",
          tid, f"fixture {tid}", status)
    for k, v in cols.items():
        dfi.x(path, f"UPDATE tasks SET {k} = ? WHERE id = ?", v, tid)


def state(tid):
    return dfi.q(path, "SELECT status, claim_lock, reviewed_at FROM tasks WHERE id = ?", tid)[0]


def as_operator(tid, reason):
    try:
        return loop.report_blocked(tid, reason, operator=True)
    except TypeError:            # a tree with no operator path: every caller was one
        return loop.report_blocked(tid, reason)


problems = []
task("t_a")
loop.claim_task("t_a", "agent-a")

# 1. Another agent, and an agent that does not say who it is, are refused.
for label, agent in (("another agent", "agent-b"), ("an agent that gave no id", None)):
    res = loop.report_blocked("t_a", "not really blocked", agent=agent)
    after = state("t_a")
    if res.get("status") != "error" or after["status"] != "in_progress" \
            or after["claim_lock"] != "agent-a":
        problems.append(f"{label} blocked a task held by agent-a: returned "
                        f"{res.get('status')!r}, status={after['status']!r}, "
                        f"claim_lock={after['claim_lock']!r}")
        dfi.x(path, "UPDATE tasks SET status='in_progress', claim_lock='agent-a', "
                    "claim_expires=? WHERE id='t_a'", FAR)

# 2. Accepted work (done + reviewed) is not an agent's to reopen.
task("t_done", status="done", reviewed_at=1, completed_at=1)
res = loop.report_blocked("t_done", "reopening by accident", agent="agent-b")
after = state("t_done")
if res.get("status") != "error" or after["status"] != "done":
    problems.append(f"an agent moved an accepted task to {after['status']!r} "
                    f"(call returned {res.get('status')!r})")

# 3. The holder can block its own task, and the claim is released.
res = loop.report_blocked("t_a", "real wall: need credentials", agent="agent-a")
after = state("t_a")
if res.get("status") != "blocked" or after["status"] != "blocked" or after["claim_lock"]:
    problems.append(f"the claim holder could not block its own task: {res} / {dict(after)}")

# 4. A task nobody holds can be blocked by any agent (nothing to protect).
task("t_free")
res = loop.report_blocked("t_free", "blocked before anyone claimed it", agent="agent-b")
if res.get("status") != "blocked" or state("t_free")["status"] != "blocked":
    problems.append(f"an unclaimed task can no longer be reported blocked: {res}")

# 5. The operator's board blocks a card an agent holds.
task("t_op")
loop.claim_task("t_op", "agent-a")
res = as_operator("t_op", "operator parked this")
after = state("t_op")
if res.get("status") != "blocked" or after["status"] != "blocked" or after["claim_lock"]:
    problems.append(f"the operator's board could not block a claimed card: {res} / {dict(after)}")

# 6. The route treats a post with no agent as the operator, and only that.
src = (dfi.ORCH / "dashboard" / "api.py").read_text()
m = re.search(r"def api_blocked\(.*?(?=\n@app\.|\ndef )", src, re.S)
body = m.group(0) if m else ""
if "report_blocked(" not in body:
    problems.append("fixture: POST /api/tasks/{id}/blocked no longer calls loop.report_blocked")
elif "operator=" in body and not re.search(r"operator\s*=\s*not\s+agent\b", body):
    problems.append("the blocked route grants the operator path on some other condition than "
                    "'the request named no agent'")

dfi.finish(ID, INVARIANT, problems)
