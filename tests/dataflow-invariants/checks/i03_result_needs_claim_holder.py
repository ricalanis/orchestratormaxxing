#!/usr/bin/env python3
"""I03 — task state.

Flow: MCP `report_result` / POST /api/tasks/{id}/result -> loop.report_result
-> tasks.status, tasks.result, claim released, `result_reported` event.

The documented guard (loop._check_owner): "live claim, no agent id given ->
reject (identify yourself)". The VALIDATE sign-off (orchestration.report_ledger)
is the one caller allowed to report on the claim holder's behalf, and it must
keep working.

Real boundary: a SQLite file on disk through the project's own functions.
"""
import dfi

ID = "I03"
INVARIANT = "a task under a live claim is finished only by the agent that holds the claim, or by the validate sign-off acting for it"

path = dfi.orch_db()
dfi.orch_migrate()
from dashboard import loop, orchestration  # noqa: E402


def task(tid):
    dfi.x(path, "INSERT INTO tasks (id, title, status, created_at) VALUES (?, ?, 'ready', 1)",
          tid, f"fixture {tid}")


def state(tid):
    return dfi.q(path, "SELECT status, claim_lock, result FROM tasks WHERE id = ?", tid)[0]


def events(tid, kind):
    return len(dfi.q(path, "SELECT 1 FROM task_events WHERE task_id = ? AND kind = ?", tid, kind))


problems = []
task("t_a")
claimed = loop.claim_task("t_a", "agent-a")
if claimed.get("status") != "claimed":
    problems.append(f"fixture: claim failed: {claimed}")

# 1. A caller that does not identify itself must not finish agent-a's task.
res = loop.report_result("t_a", "bogus done from an unidentified caller", passed=True)
after = state("t_a")
if res.get("status") != "error":
    problems.append(f"unidentified caller finished a claimed task: returned {res.get('status')!r}")
if after["status"] != "in_progress" or after["claim_lock"] != "agent-a":
    problems.append(f"task left as status={after['status']!r} claim_lock={after['claim_lock']!r} "
                    "(expected in_progress, held by agent-a)")
if events("t_a", "result_reported"):
    problems.append("a result_reported event was written for the unidentified caller")
if after["status"] != "in_progress":      # restore, so the next cases still measure something
    dfi.x(path, "UPDATE tasks SET status='in_progress', claim_lock='agent-a', "
                "claim_expires=4102444800 WHERE id='t_a'")

# 1b. Nor may it fail the task: a failed result adds a strike and frees the claim.
strikes = dfi.q(path, "SELECT COALESCE(consecutive_failures, 0) AS n FROM tasks WHERE id='t_a'")[0]["n"]
res = loop.report_result("t_a", "bogus failure from an unidentified caller", passed=False)
after = state("t_a")
now_strikes = dfi.q(path, "SELECT COALESCE(consecutive_failures, 0) AS n FROM tasks WHERE id='t_a'")[0]["n"]
if res.get("status") != "error" or now_strikes != strikes or after["claim_lock"] != "agent-a":
    problems.append(f"unidentified caller failed a claimed task: returned {res.get('status')!r}, "
                    f"strikes {strikes} -> {now_strikes}, claim_lock={after['claim_lock']!r}")
    dfi.x(path, "UPDATE tasks SET status='in_progress', claim_lock='agent-a', "
                "claim_expires=4102444800 WHERE id='t_a'")

# 2. Another agent is refused (already true before the fix; pinned here).
res = loop.report_result("t_a", "not mine", passed=True, agent="agent-b")
if res.get("status") != "error" or state("t_a")["status"] != "in_progress":
    problems.append(f"another agent finished the task: {res}")

# 3. The holder can finish it.
if state("t_a")["status"] == "in_progress":
    res = loop.report_result("t_a", "real result", passed=True, agent="agent-a")
    if res.get("status") not in ("review", "done"):
        problems.append(f"the claim holder could not report its own result: {res}")
    elif state("t_a")["claim_lock"] is not None:
        problems.append("the claim was not released after the holder's result")

# 4. The validate sign-off still routes the task for the holder.
task("t_v")
loop.claim_task("t_v", "agent-a")
res = orchestration.report_ledger("t_v", "verified independently", status="passed",
                                  agent="verifier-x", session_key="s-verify",
                                  role="verification")
routing = (res or {}).get("routing") or {}
if routing.get("status") not in ("review", "done"):
    problems.append(f"validate sign-off no longer routes a claimed task: {res}")

# 5. With no live claim there is nothing to protect: an unidentified close-out
#    (the operator, a legacy direct write) still lands.
task("t_free")
res = loop.report_result("t_free", "closed out by hand", passed=True)
if res.get("status") not in ("review", "done"):
    problems.append(f"an unclaimed task can no longer be closed out: {res}")

dfi.finish(ID, INVARIANT, problems)
