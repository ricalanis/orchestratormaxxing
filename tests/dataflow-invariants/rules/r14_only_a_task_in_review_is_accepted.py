#!/usr/bin/env python3
"""R14 (question 14). Candidate rule, not ratified.

`sprints.accept_task` is what the dashboard's accept route and the privileged
MCP tool `accept_task` both call. Each scenario puts a task in a state other
than review through the real functions, calls it, and reads the task row. The
last scenario does the same through `review_accept`, the accept tool any agent
may call (taken from mcp_server.py unchanged, see lib/extract.py).
"""
import dfi
import extract
import fx
import rules

RULE = "Only a task in review can be accepted"

TASK = "t_state"


def _ready():
    _, path = fx.crm_db()
    from dashboard import loop, sprints
    dfi.x(path, "INSERT INTO tasks (id, title, status, created_at) "
                "VALUES (?, 'fixture', 'ready', 1)", TASK)
    return path, loop, sprints


def _in_progress():
    path, loop, sprints = _ready()
    fx.ok(loop.claim_task(TASK, "agent-a"), "claimed", "claim_task")
    return path, loop, sprints


def _in_review():
    path, loop, sprints = _in_progress()
    fx.ok(loop.report_result(TASK, "implemented", passed=True, agent="agent-a"),
          "review", "report_result")
    return path, loop, sprints


def _status(path) -> str:
    return dfi.q(path, "SELECT status FROM tasks WHERE id = ?", TASK)[0]["status"]


def _accept_from(state: str, path, sprints):
    rules.need(_status(path) == state, f"the fixture task is {_status(path)!r}, not {state!r}")
    sprints.accept_task(TASK)
    return _status(path)


def control():
    path, _, sprints = _in_review()
    return [rules.measure("status after accepting a task that was in review",
                          _accept_from("review", path, sprints), "done")]


def accepted_while_an_agent_is_working():
    path, _, sprints = _in_progress()
    return [rules.measure("status after accept_task on a task an agent holds and has not "
                          "finished", _accept_from("in_progress", path, sprints), "in_progress")]


def accepted_before_any_work():
    path, _, sprints = _ready()
    return [rules.measure("status after accept_task on a task nobody started",
                          _accept_from("ready", path, sprints), "ready")]


def accepted_after_a_reject():
    path, _, sprints = _in_review()
    rules.need(sprints.reject_task(TASK, "no cumple").get("result") == "rejected", "reject_task")
    return [rules.measure("status after accept_task on a task the operator rejected",
                          _accept_from("rejected", path, sprints), "rejected")]


def review_accept_on_a_task_not_in_review():
    path, _, _ = _in_progress()
    tools, _ = extract.task_tools()
    tools["tool_review_accept"]({"task_id": TASK})
    return [rules.measure("status after review_accept on a task an agent holds and has "
                          "not finished", _status(path), "in_progress")]


if __name__ == "__main__":
    rules.main("R14", RULE, control, {
        "accepted_while_an_agent_is_working": accepted_while_an_agent_is_working,
        "accepted_before_any_work": accepted_before_any_work,
        "accepted_after_a_reject": accepted_after_a_reject,
        "review_accept_on_a_task_not_in_review": review_accept_on_a_task_not_in_review,
    })
