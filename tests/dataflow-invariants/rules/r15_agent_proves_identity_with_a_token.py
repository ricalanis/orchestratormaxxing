#!/usr/bin/env python3
"""R15 (question 15). Candidate rule, not ratified.

agent-a claims a task and reports 40% progress. A second operating-system
process then joins the same database. It was given nothing by the claim: it
knows the task id and the holder's name, both of which any agent can read from
the task list. It reports under that name.

In the second scenario the implementing agent signs off its own validation
under a name it made up, which the self-review guard (R13) cannot see through.
"""
import os
import subprocess
import sys

import dfi
import fx
import rules

RULE = "An agent proves who it is with its own token, not a name the caller supplies"

TASK = "t_owned"
HOLDER = "agent-a"


def _claimed():
    _, path = fx.crm_db()
    from dashboard import loop
    dfi.x(path, "INSERT INTO tasks (id, title, status, created_at) "
                "VALUES (?, 'fixture', 'ready', 1)", TASK)
    fx.ok(loop.claim_task(TASK, HOLDER, session_id="s-impl"), "claimed", "claim_task")
    fx.ok(loop.report_progress(TASK, "halfway", pct=40, agent=HOLDER), "ok", "report_progress")
    return path, loop


def _task(path) -> dict:
    return dfi.q(path, "SELECT status, progress_pct FROM tasks WHERE id = ?", TASK)[0]


def _other_process(name: str) -> None:
    """A separate process that reports on the task under `name`."""
    r = subprocess.run([sys.executable, os.path.abspath(sys.argv[0]), "--other-process", name],
                       capture_output=True, text=True, timeout=15)
    rules.need(r.returncode == 0, f"the second process crashed: {r.stderr[-400:]}")


def _second_process_main(name: str) -> None:
    dfi.orch_db(create=False)                      # join the scratch file, nothing else
    from dashboard import loop
    loop.report_progress(TASK, "written by another process", pct=99, agent=name)
    loop.heartbeat(TASK, agent=name)
    loop.report_result(TASK, "reported by another process", passed=True, agent=name)


def control():
    # A process that gives a different name is refused; the holder's report stands.
    path, _ = _claimed()
    _other_process("agent-b")
    after = _task(path)
    return [
        rules.measure("progress on the task after another process reported under its "
                      "own name", after["progress_pct"], 40),
        rules.measure("status after that process reported a result", after["status"],
                      "in_progress"),
    ]


def another_process_supplies_the_holders_name():
    path, _ = _claimed()
    _other_process(HOLDER)
    after = _task(path)
    return [
        rules.measure("progress on the task after another process reported under the "
                      "holder's name", after["progress_pct"], 40),
        rules.measure("status after that process reported a passing result under the "
                      "holder's name", after["status"], "in_progress"),
    ]


def worker_signs_off_under_a_made_up_name():
    path, _ = _claimed()
    from dashboard import orchestration
    orchestration.report_ledger(TASK, "verified", status="passed", agent="verifier-made-up",
                                role="verification")
    sign_offs = dfi.q(path, "SELECT COUNT(*) AS n FROM task_ledger WHERE task_id = ? "
                            "AND role = 'verification'", TASK)[0]["n"]
    return [
        rules.measure("sign-offs recorded for a verifier name the implementing agent "
                      "made up", sign_offs, 0),
        rules.measure("status after that sign-off", _task(path)["status"], "in_progress"),
    ]


if __name__ == "__main__":
    if sys.argv[1:2] == ["--other-process"]:
        _second_process_main(sys.argv[2])
        sys.exit(0)
    rules.main("R15", RULE, control, {
        "another_process_supplies_the_holders_name": another_process_supplies_the_holders_name,
        "worker_signs_off_under_a_made_up_name": worker_signs_off_under_a_made_up_name,
    })
