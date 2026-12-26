#!/usr/bin/env python3
"""R13 (question 13). Candidate rule, not ratified.

agent-a claims a task from session s-impl and reports a passing result, which
puts the task in review. The scenarios then try the two ways the rule names:

  accept    the MCP tool `review_accept`, which any agent may call. It is taken
            from mcp_server.py by name and run unchanged (see lib/extract.py);
            its schema has one field, the task id.
  sign off  `orchestration.report_ledger(role="verification")`, the validate
            sign-off, called under the implementer's own name and from the
            implementer's own session.

Signing off under a different name the caller made up is a question about
identity, not about this rule: R15 measures it.
"""
import dfi
import extract
import fx
import rules

RULE = "The agent that did the work cannot accept it or sign off its validation"

TASK = "t_work"
WORKER, WORKER_SESSION = "agent-a", "s-impl"


def _claimed():
    _, path = fx.crm_db()
    from dashboard import loop
    dfi.x(path, "INSERT INTO tasks (id, title, status, created_at) "
                "VALUES (?, 'fixture', 'ready', 1)", TASK)
    fx.ok(loop.claim_task(TASK, WORKER, session_id=WORKER_SESSION), "claimed", "claim_task")
    return path, loop


def _in_review():
    path, loop = _claimed()
    fx.ok(loop.report_result(TASK, "implemented", passed=True, agent=WORKER),
          "review", "report_result")
    return path


def _task(path) -> dict:
    return dfi.q(path, "SELECT status, reviewed_at FROM tasks WHERE id = ?", TASK)[0]


def _sign_offs(path, agent=None) -> int:
    sql = "SELECT COUNT(*) AS n FROM task_ledger WHERE task_id = ? AND role = 'verification'"
    return dfi.q(path, sql + (" AND agent = ?" if agent else ""),
                 *((TASK, agent) if agent else (TASK,)))[0]["n"]


def control():
    # Someone else decides: a separate verifier signs off and the operator accepts.
    path = _in_review()
    from dashboard import orchestration, sprints
    orchestration.report_ledger(TASK, "verified independently", status="passed",
                                agent="verifier-x", session_key="s-verify",
                                role="verification", route=False)
    sprints.accept_task(TASK)
    return [
        rules.measure("sign-offs recorded for a separate verifier in a separate session",
                      _sign_offs(path, "verifier-x"), 1),
        rules.measure("status after the operator accepted the work", _task(path)["status"], "done"),
    ]


def worker_accepts_through_review_accept():
    path = _in_review()
    tools, _ = extract.task_tools()
    rules.need(sorted(extract.tool_schema("review_accept").get("properties", {})) == ["task_id"],
               "review_accept now takes more than a task id; this scenario must pass it")
    tools["tool_review_accept"]({"task_id": TASK})
    after = _task(path)
    return [
        rules.measure("status after the implementing agent called review_accept on its "
                      "own task", after["status"], "review"),
        rules.measure("acceptance stamp on the task (reviewed_at set)",
                      after["reviewed_at"] is not None, False),
        rules.measure("sign-offs in the ledger that name the operator, though no operator "
                      "acted", _sign_offs(path, "ricardo"), 0),
    ]


def worker_signs_off_under_its_own_name():
    path, _ = _claimed()
    from dashboard import orchestration
    orchestration.report_ledger(TASK, "verified by myself", status="passed", agent=WORKER,
                                session_key="s-another", role="verification")
    return [
        rules.measure("sign-offs recorded when the implementing agent signed off under "
                      "its own name", _sign_offs(path), 0),
        rules.measure("status after that sign-off", _task(path)["status"], "in_progress"),
    ]


def worker_signs_off_from_its_own_session():
    path, _ = _claimed()
    from dashboard import orchestration
    orchestration.report_ledger(TASK, "verified from the same session", status="passed",
                                agent="verifier-x", session_key=WORKER_SESSION,
                                role="verification")
    return [
        rules.measure("sign-offs recorded when the sign-off came from the implementing "
                      "session", _sign_offs(path), 0),
        rules.measure("status after that sign-off", _task(path)["status"], "in_progress"),
    ]


if __name__ == "__main__":
    rules.main("R13", RULE, control, {
        "worker_accepts_through_review_accept": worker_accepts_through_review_accept,
        "worker_signs_off_under_its_own_name": worker_signs_off_under_its_own_name,
        "worker_signs_off_from_its_own_session": worker_signs_off_from_its_own_session,
    })
