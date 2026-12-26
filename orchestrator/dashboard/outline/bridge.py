"""The only dashboard-dependent adapter. SQL here is read-only."""

import asyncio
import importlib
import os
import sys
import time
import uuid
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from dashboard import canvas, current_focus, db, sprints, sprint_editor, task_integration as ti
from . import core, proposals, batches


def _api():
    """The module that defines the running app.

    The service runs `python -m dashboard.api`, so that module is `__main__`;
    importing `dashboard.api` there would execute the whole file a second time.
    """
    main = sys.modules.get("__main__")
    spec = getattr(main, "__spec__", None)
    if spec is not None and spec.name == "dashboard.api":
        return main
    return importlib.import_module("dashboard.api")


class Payload(BaseModel):
    model_config = ConfigDict(extra="allow")


def read(can_write=True, *, include_starred=False, calendar=False):
    conn = db.get_conn()
    try:
        batches.ensure_schema(conn)
        conn.commit()
        conn.execute("BEGIN")
        active = sprints.get_active_cycle(conn)
        today, next_week = (core.calendar_today() if calendar else canvas._today(), sprints._iso_week_str(offset_weeks=1))
        focus = current_focus.read(conn)
        focus["timing"] = {
            record["task_id"]: dict(record)
            for record in conn.execute("SELECT task_id,accumulated_seconds,started_at FROM dashboard_task_focus_time")
        }
        rows = [
            dict(record)
            for record in conn.execute(
                'SELECT topic.id topic_id,t.id,t.title,t.status,t.archived_at,t.body,t.due_date,t.planned_for,'
                't.assignee,t.project_id,'
                't.sprint_id,t.scheduled_week,t.priority,t.created_at,t.plan_order,t.board_order,'
                'cycle.start_date cycle_start,cycle.end_date cycle_end,'
                "COALESCE(p.kind,'product') project_kind,p.name project_name,COALESCE(m.revision,0) "
                'revision,COALESCE(m.starred,0) starred,(SELECT COUNT(*) FROM dashboard_task_links l WHERE l.task_id=t.id) link_count,'
                '(SELECT thread_id FROM dashboard_task_links l WHERE l.task_id=t.id ORDER BY is_primary '
                'DESC,created_at,link_id LIMIT 1) primary_link FROM tasks t LEFT JOIN projects p ON '
                'p.id=t.project_id LEFT JOIN dashboard_task_meta m ON m.task_id=t.id '
                'LEFT JOIN dashboard_topics topic ON topic.id=m.topic_id AND topic.archived_at IS NULL '
                'LEFT JOIN sprints cycle ON cycle.id=t.sprint_id'
            )
        ]
        open_proposals = proposals.open_summary(conn)
        primary_links = {}
        for link in conn.execute(
            'SELECT * FROM dashboard_task_links ORDER BY is_primary DESC,created_at,link_id'
        ):
            if link['task_id'] not in primary_links:
                primary_links[link['task_id']] = ti._link_record(link)
        for row in rows:
            primary = primary_links.get(row["id"], {})
            row["primary_url"] = primary.get("url")
            row["primary_desktop_url"] = primary.get("desktop_url")
            row["proposal"] = open_proposals.get(row["id"])
        epoch, seq = ti._epoch_and_seq(conn)
        groups = {horizon_name: [] for horizon_name in ("today", "week", "next", "later")}
        focused = {record["task_id"] for record in focus["tasks"]}
        for row in rows:
            horizon_name = (core.calendar_horizon(row, today) if calendar else core.horizon(row, active, today, next_week, canvas._HUMAN, canvas._PERSONAL_PROJECT))
            if horizon_name:
                groups[horizon_name].append(row)
        groups["today"].sort(
            key=lambda record: (
                record["plan_order"] if record["plan_order"] is not None else 999,
                -record["priority"],
                record["created_at"],
            )
        )
        groups["week"].sort(
            key=lambda record: (
                record["board_order"] if record["board_order"] is not None else 2000000000,
                -record["priority"],
                record["created_at"],
            )
        )
        groups["next"].sort(key=lambda record: (record["scheduled_week"], -record["priority"], -record["created_at"]))
        groups["later"].sort(
            key=lambda record: (
                record["scheduled_week"] is None,
                record["scheduled_week"] or "",
                -record["priority"] if record["scheduled_week"] else 0,
                -record["created_at"],
            )
        )
        slim = {
            horizon_name: [core.slim(record, focused) for record in items] for horizon_name, items in groups.items()
        }
        return (
            {
                **({"starred": [
                    {**core.slim(row, focused), "horizon": (core.calendar_horizon(row, today) if calendar else core.horizon(row, active, today, next_week, canvas._HUMAN, canvas._PERSONAL_PROJECT))}
                    for row in rows
                    if row["starred"] and row["archived_at"] is None
                    and row["status"] not in ("done", "rejected", "cancelled", "canceled", "archived")
                ]} if include_starred else {}),
                "version": f"{epoch}.{seq}",
                "date": today,
                "can_write": can_write,
                "thread_launch": ti.thread_launch_available(),
                "proposals_open": len(open_proposals),
                "batches_open": batches.open_count(conn),
                "proposals_revision": proposals.revision(conn),
                "active_cycle": ti._sprint_record(active),
                "focus": focus,
                "projects": [
                    dict(record)
                    for record in conn.execute(
                        "SELECT id,name,repo_path FROM projects WHERE archived_at IS NULL ORDER BY name"
                    )
                ],
                "topics": sorted(
                    [dict(record) for record in conn.execute(
                        "SELECT id,name FROM dashboard_topics WHERE archived_at IS NULL"
                    )],
                    key=lambda record: (record["name"].casefold(), record["id"]),
                ),
                "default_project_id": next(
                    (record[0] for record in conn.execute("SELECT id FROM projects WHERE slug='inbox'")), None
                ),
                "horizons": {horizon_name: slim[horizon_name] for horizon_name in ("today", "week", "next")},
                "later": core.page_info(slim["later"]),
                "label": os.environ.get("HERMES_OUTLINE_LABEL", "Mis tareas"),
                "peer": {
                    "url": os.environ.get("HERMES_OUTLINE_PEER_URL", ""),
                    "label": os.environ.get("HERMES_OUTLINE_PEER_LABEL", "Otro tablero"),
                },
            },
            slim["later"],
        )
    finally:
        conn.close()


def capture_corpus():
    """Read at most 5000 eligible tasks, newest first, without changing state."""
    conn = db.get_conn()
    try:
        rows = [dict(row) for row in conn.execute(
            'SELECT t.title,t.body,t.project_id,m.topic_id FROM tasks t '
            'JOIN projects p ON p.id=t.project_id '
            'LEFT JOIN dashboard_task_meta m ON m.task_id=t.id '
            "WHERE t.status != 'archived' AND t.archived_at IS NULL "
            "AND p.archived_at IS NULL AND p.slug != 'inbox' "
            'ORDER BY t.created_at DESC,t.id DESC LIMIT 5000'
        )]
        projects = [dict(row) for row in conn.execute(
            "SELECT id,description FROM projects WHERE archived_at IS NULL AND description IS NOT NULL"
        )]
        return rows, projects
    finally:
        conn.close()


def checked(result):
    if result.get("status") == "error":
        raise HTTPException(
            409 if result.get("conflict") else 404 if "not found" in result.get("error", "") else 422, result["error"]
        )
    return result


def task(conn, task_id):
    record = ti._task(conn, task_id)
    if record["archived"]:
        raise HTTPException(409, "La tarea está archivada.")
    return record


def result(task_id):
    snapshot, later = read()
    row = next(
        (record for rows in [*snapshot["horizons"].values(), later] for record in rows if record["id"] == task_id), None
    )
    if row is None:
        conn = db.get_conn()
        try:
            record = task(conn, task_id)
            row = {
                "id": task_id,
                "title": record["title"],
                "status": record["status"],
                "revision": record["revision"],
                "checklist": core.checklist(record["description"]),
                "project": record["project_id"],
                "due_date": record["due_date"],
                "starred": record["starred"],
                "focused": False,
                "proposal": proposals.open_summary(conn).get(task_id),
                "links": {"count": 0, "primary": None},
            }
        finally:
            conn.close()
    return {"row": row, "version": snapshot["version"], "snapshot": snapshot}


def placement(task_id, body):
    snapshot, later = read()
    conn = db.get_conn()
    try:
        task(conn, task_id)
        row = dict(
            conn.execute("SELECT sprint_id,planned_for,scheduled_week FROM tasks WHERE id=?", (task_id,)).fetchone()
        )
    finally:
        conn.close()
    source = next(
        (
            horizon_name
            for horizon_name, rows in {**snapshot["horizons"], "later": later}.items()
            if any((record["id"] == task_id for record in rows))
        ),
        None,
    )
    horizon_name = body.get("horizon", source)
    if horizon_name in ("today", "week") and (not snapshot["active_cycle"]):
        raise HTTPException(409, "No hay un ciclo activo.")
    if "position" in body and horizon_name not in ("today", "week"):
        raise HTTPException(422, "Solo Hoy y Semana permiten ordenar.")
    if "horizon" in body:
        active = snapshot["active_cycle"]["id"] if snapshot["active_cycle"] else None
        if horizon_name == "today":
            if row["sprint_id"] != active:
                checked(sprints.assign_task_sprint(task_id, active))
            checked(canvas.plan_task(task_id, planned_for=snapshot["date"]))
        else:
            if row["planned_for"]:
                checked(canvas.plan_task(task_id, clear_plan=True))
            if horizon_name == "week" and row["sprint_id"] != active:
                checked(sprints.assign_task_sprint(task_id, active))
            elif horizon_name == "next":
                checked(sprints.set_scheduled_week(task_id, sprints._iso_week_str(offset_weeks=1)))
            elif horizon_name == "later":
                if row["sprint_id"]:
                    checked(sprints.assign_task_sprint(task_id, None))
                if row["scheduled_week"]:
                    checked(sprints.set_scheduled_week(task_id, None))
    if "position" in body or ("horizon" in body and horizon_name in ("today", "week") and (source != horizon_name)):
        after, _ = read()
        ids = [record["id"] for record in after["horizons"][horizon_name] if record["id"] != task_id]
        ids.insert(min(body.get("position", len(ids)), len(ids)), task_id)
        if horizon_name == "today":
            checked(canvas.plan_day(ids, snapshot["date"], replace=False))
        else:
            ids += [record["id"] for record in after["horizons"]["today"] if record["id"] not in ids]
            checked(sprints.reorder_cycle_tasks(snapshot["active_cycle"]["id"], ids))
    if body.get("status") == "done":
        checked(sprints.accept_task(task_id))
    if "focused" in body:
        current_focus.set_focus(
            current_focus.FocusChange(task_id=task_id, focused=body["focused"], revision=body["focus_revision"])
        )


def _capture_fields(conn, task_id, body):
    """Description, steps, due date and star given at creation, through the canonical field writer."""
    description = body.get("description") or ""
    for line in body.get("checklist", []):
        description = core.edit_checklist(description, {"op": "add", "text": line})
    if description or "due_date" in body or "starred" in body:
        checked(sprints.write_task_fields(
            conn, task_id, body=description or None,
            due_date=body.get("due_date"), starred=body.get("starred"), via="outline",
        ))


def create_problem(conn, body):
    """The single create and batch preflight share the same checks and sentences."""
    if body["horizon"] in ("today", "week") and (not sprints.get_active_cycle(conn)):
        return (409, "No hay un ciclo activo.")
    topic_id = body.get("topic_id")
    if topic_id is not None:
        topic = conn.execute(
            "SELECT id FROM dashboard_topics WHERE id=? AND archived_at IS NULL", (topic_id,)
        ).fetchone()
        if topic is None:
            return (422, "Elige un topic activo.")
    project_id = body.get("project_id")
    project = conn.execute(
        "SELECT id,COALESCE(kind,'product') kind FROM projects WHERE "
        + ("id=?" if project_id else "slug='inbox'")
        + " AND archived_at IS NULL",
        (project_id,) if project_id else (),
    ).fetchone()
    if project is None:
        return (422, "Elige un proyecto activo.")
    if body["horizon"] in ("next", "later") and project["kind"] in ("personal", "system", "sales"):
        return (422, "Ese proyecto se oculta en Próxima y Después. Elige otro proyecto.")
    return None


def mutate(request, task_id, body, key, if_match=None, create=False):
    payload = Payload(**body)
    is_text = (
        not create
        and any((field in body for field in ("title", "checklist")))
        or (not create and body.get("status") not in (None, "done"))
    )
    if is_text:
        changed = None
        with ti._Write(request, key, payload) as write_transaction:
            if (replay := write_transaction.replay()) is not None:
                return replay
            old = task(write_transaction.conn, task_id)
            ti._require_revision(if_match, old["revision"], old)
            try:
                description = (
                    core.edit_checklist(old["description"], body["checklist"]) if "checklist" in body else None
                )
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            checked(
                sprints.write_task_fields(
                    write_transaction.conn, task_id, title=body.get("title"), body=description, via="outline"
                )
            )
            if "status" in body:
                changed = sprints.write_task_status(write_transaction.conn, task_id, body["status"])
            updated = task(write_transaction.conn, task_id)
            epoch, seq = ti._epoch_and_seq(write_transaction.conn)
            response = write_transaction.finish(
                {
                    "row": {
                        "id": task_id,
                        "title": updated["title"],
                        "status": updated["status"],
                        "revision": updated["revision"],
                        "checklist": core.checklist(updated["description"]),
                    },
                    "version": f"{epoch}.{seq}",
                }
            )
        if changed is not None:
            sprints.after_task_status(task_id, body["status"], changed)
        return response
    with ti._Write(request, key, payload) as write_transaction:
        if (replay := write_transaction.replay()) is not None:
            return replay
        if create:
            problem = create_problem(write_transaction.conn, body)
            if problem:
                raise HTTPException(*problem)
            topic_id = body.get("topic_id")
            project_id = body.get("project_id")
            project = write_transaction.conn.execute(
                "SELECT id FROM projects WHERE " + ("id=?" if project_id else "slug='inbox'"),
                (project_id,) if project_id else (),
            ).fetchone()
            project_id = project["id"]
            if topic_id is not None:
                # The CLI commits independently; topic creates must be atomic.
                task_id = "t_" + uuid.uuid4().hex[:12]
                write_transaction.conn.execute(
                    "INSERT INTO tasks (id,title,assignee,status,priority,created_by,created_at,"
                    "workspace_kind,project_id) VALUES (?,?,?,'ready',0,'ricardo',?,'scratch',?)",
                    (task_id, body["title"].strip(), "ricardo", int(time.time()), project_id),
                )
                sprints._log_event(write_transaction.conn, task_id, "created", {
                    "assignee": "ricardo", "status": "ready", "project_id": project_id,
                })
                sprint_editor.set_task_topic(write_transaction.conn, task_id, topic_id)
                _capture_fields(write_transaction.conn, task_id, body)
                write_transaction.conn.commit()
    if create and body.get("topic_id") is None:
        # The personal dashboard's CLI and sidecar commit independently.
        created = asyncio.run(
            _api().api_create_task(
                _api().TaskCreate(
                    title=body["title"],
                    assignee="ricardo",
                    project_id=project_id,
                )
            )
        )
        task_id = created.get("task_id")
        if not task_id:
            raise HTTPException(500, "No se recibió el id de la tarea creada.")
        if any(field in body for field in ("description", "checklist", "due_date", "starred")):
            conn = db.get_conn()
            try:
                conn.execute("BEGIN IMMEDIATE")
                _capture_fields(conn, task_id, body)
                conn.commit()
            finally:
                conn.close()
    placement(task_id, {
        field: value for field, value in body.items()
        if field not in ("title", "description", "checklist", "due_date", "starred")
    })
    response = result(task_id)
    with ti._Write(request, key, payload) as write_transaction:
        if (replay := write_transaction.replay()) is not None:
            return replay
        return write_transaction.finish(response, 201 if create else 200)


def details(task_id):
    conn = db.get_conn()
    try:
        record = task(conn, task_id)
        # "row" is what T3 reads the open proposal from, as in the answers of the write routes.
        return {"description": record["description"], "links": record["conversation_links"],
                "row": {"id": task_id, "proposal": proposals.open_summary(conn).get(task_id)}}
    finally:
        conn.close()



def agent_token_path():
    from pathlib import Path
    return Path.home() / ".config" / "orchestratormaxxing" / "agent-tokens.json"


def proposal_create(task_id, body, author):
    conn = db.get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        result = proposals.open_proposal(conn, task_id, body, author)
        conn.commit()
        return result
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def proposal_list(task_id=None, state="open"):
    conn = db.get_conn()
    try:
        return proposals.listing(conn, task_id, state)
    finally:
        conn.close()


def proposal_resolve(proposal_id, action, author="operator"):
    conn = db.get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        result, previous = proposals.resolve(conn, proposal_id, action, author, sprints.write_task_status, task)
        conn.commit()
    except ValueError as exc:
        conn.rollback()
        raise HTTPException(422, str(exc)) from exc
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
    if previous is not None:
        sprints.after_task_status(result["task_id"], result["status"], previous)
    return result


def batch_connection():
    return db.get_conn()


def batch_catalog(conn):
    return {
        "label": os.environ.get("HERMES_OUTLINE_LABEL", "Mis tareas"),
        "projects": [{"id": row["id"], "name": row["name"],
                      "description": " ".join((row["description"] or "").split())[:300]}
                     for row in conn.execute(
                         "SELECT id,name,description FROM projects WHERE archived_at IS NULL AND slug!='inbox' "
                         "ORDER BY name")],
        "topics": [{"id": row["id"], "name": row["name"], "project_id": None}
                   for row in conn.execute("SELECT id,name FROM dashboard_topics WHERE archived_at IS NULL")],
        "horizons": ["today", "week", "next", "later"],
        "cycle_active": bool(sprints.get_active_cycle(conn)),
    }
