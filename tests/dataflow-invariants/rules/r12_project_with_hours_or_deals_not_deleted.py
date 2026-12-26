#!/usr/bin/env python3
"""R12 (question 12). Candidate rule, not ratified.

A project is created by delivering a won deal into it (`crm.deliver_deal`),
hours are logged against it (`consulting_time.create_manual`), and
`db.delete_project` is called. The check counts what is left: the project
row, and rows that point at a project that no longer exists.
"""
import datetime

import dfi
import fx
import rules

RULE = "A project that has hours or deals cannot be deleted"

ORPHAN_HOURS = ("SELECT COUNT(*) AS n FROM consulting_time_entries e "
                "WHERE NOT EXISTS (SELECT 1 FROM projects p WHERE p.id = e.project_id)")
ORPHAN_DEALS = ("SELECT COUNT(*) AS n FROM deals d WHERE d.project_id IS NOT NULL "
                "AND NOT EXISTS (SELECT 1 FROM projects p WHERE p.id = d.project_id)")


def _count(path, sql, *args) -> int:
    return dfi.q(path, sql, *args)[0]["n"]


def _project(with_hours: bool, with_deal: bool):
    crm, path = fx.crm_db()
    from dashboard import consulting_time, db
    if with_deal:
        d = fx.deal(crm, fx.account(crm), "Trato entregado", 90_000)
        pid = fx.ok(crm.deliver_deal(d, new_project_name="Entrega del cliente"),
                    "delivered", "deliver_deal")["project_id"]
    else:
        pid = "proj_fixture"
        dfi.x(path, "INSERT INTO projects (id, slug, name, created_at) "
                    "VALUES (?, 'fixture', 'Proyecto de prueba', 1)", pid)
    if with_hours:
        entry = consulting_time.create_manual(pid, datetime.date.today().isoformat(), 120,
                                              "Sesión de trabajo")
        rules.need(entry.get("project_id") == pid, f"create_manual: {entry}")
    rules.need(_count(path, "SELECT COUNT(*) AS n FROM tasks WHERE project_id = ?", pid) == 0,
               "the fixture project owns tasks, which is the one case the code refuses")
    db.delete_project(pid)                # the answer is read from the tables below
    return path, pid


def control():
    # A project with no hours and no deals deletes cleanly and leaves nothing behind.
    path, pid = _project(with_hours=False, with_deal=False)
    return [
        rules.measure("project rows left after deleting an empty project",
                      _count(path, "SELECT COUNT(*) AS n FROM projects WHERE id = ?", pid), 0),
        rules.measure("hours entries pointing at a missing project", _count(path, ORPHAN_HOURS), 0),
        rules.measure("deals pointing at a missing project", _count(path, ORPHAN_DEALS), 0),
    ]


def project_with_hours():
    path, pid = _project(with_hours=True, with_deal=False)
    return [
        rules.measure("project rows left after delete_project on a project with two "
                      "hours logged",
                      _count(path, "SELECT COUNT(*) AS n FROM projects WHERE id = ?", pid), 1),
        rules.measure("hours entries pointing at a missing project", _count(path, ORPHAN_HOURS), 0),
    ]


def project_with_a_deal():
    path, pid = _project(with_hours=False, with_deal=True)
    return [
        rules.measure("project rows left after delete_project on a project a won deal "
                      "was delivered into",
                      _count(path, "SELECT COUNT(*) AS n FROM projects WHERE id = ?", pid), 1),
        rules.measure("deals pointing at a missing project", _count(path, ORPHAN_DEALS), 0),
    ]


if __name__ == "__main__":
    rules.main("R12", RULE, control, {
        "project_with_hours": project_with_hours,
        "project_with_a_deal": project_with_a_deal,
    })
