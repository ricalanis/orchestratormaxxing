#!/usr/bin/env python3
"""R09 (question 9). Candidate rule, not ratified.

A task asked for by the operator is committed to this week's cycle and claimed
by an agent. In the violating scenario the cycle is finished with the task
still open (the Finish Sprint button), which carries it into the next cycle;
the agent then delivers it and the operator accepts it. The check reads the
velocity the dashboard reports for each cycle.
"""
import dfi
import fx
import rules

RULE = "A carried task counts once in velocity, in the cycle where it is delivered"

TASK = "t_carried"


def _committed_task():
    _, path = fx.crm_db()
    from dashboard import loop, sprints
    first = sprints.create_cycle()
    rules.need(first.get("id"), f"create_cycle: {first}")
    sprints.start_sprint(first["id"])
    dfi.x(path, "INSERT INTO tasks (id, title, status, created_at, origin) "
                "VALUES (?, 'fixture', 'ready', 1, 'ricardo')", TASK)
    fx.ok(sprints.assign_task_sprint(TASK, first["id"]), "assigned", "assign_task_sprint")
    fx.ok(loop.claim_task(TASK, "agent-a"), "claimed", "claim_task")
    return path, loop, sprints, first["id"]


def _deliver(loop, sprints) -> None:
    fx.ok(loop.report_result(TASK, "delivered", passed=True, agent="agent-a"),
          "review", "report_result")
    rules.need(sprints.accept_task(TASK).get("result") == "accepted", "accept_task refused")


def _velocity(sprints) -> dict:
    return {r["sprint_id"]: r["velocity"] or 0 for r in sprints.get_velocity()}


def control():
    # Delivered and accepted in the cycle it was committed to.
    _, loop, sprints, first = _committed_task()
    _deliver(loop, sprints)
    v = _velocity(sprints)
    return [
        rules.measure("velocity of the cycle the task was committed to and delivered in",
                      v[first], 1),
        rules.measure("velocity summed over every cycle", sum(v.values()), 1),
    ]


def carried_into_the_next_cycle():
    path, loop, sprints, first = _committed_task()
    done = fx.ok(sprints.finish_sprint(), "ok", "finish_sprint")
    second = done["activated"]["id"]
    rules.need(done["moved"] == 1 and second != first, f"the task was not carried: {done}")
    ledger = {r["sprint_id"]: r["outcome"] for r in dfi.q(
        path, "SELECT sprint_id, outcome FROM task_sprints WHERE task_id = ?", TASK)}
    rules.need(ledger.get(first) == "carried" and second in ledger,
               f"the commit ledger does not show the carry: {ledger}")
    _deliver(loop, sprints)
    v = _velocity(sprints)
    return [
        rules.measure("velocity of the cycle the task was delivered in", v[second], 1),
        rules.measure("velocity of the earlier cycle, whose ledger row says carried",
                      v[first], 0),
        rules.measure("velocity summed over every cycle, for one delivered task",
                      sum(v.values()), 1),
    ]


if __name__ == "__main__":
    rules.main("R09", RULE, control, {
        "carried_into_the_next_cycle": carried_into_the_next_cycle,
    })
