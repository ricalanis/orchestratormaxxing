"""The home task selection lasts Monday–Sunday; SQLite is real and isolated."""
import sqlite3

import pytest

from dashboard import brief, canvas, db, orchestration, sessions


@pytest.fixture
def plan_db(tmp_path, monkeypatch):
    path = tmp_path / "weekly-plan.db"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT, color TEXT,
                               icon TEXT, kind TEXT);
        INSERT INTO projects VALUES ('work', 'Work', NULL, NULL, 'product');
        CREATE TABLE tasks (
            id TEXT PRIMARY KEY, title TEXT, status TEXT DEFAULT 'todo',
            priority INTEGER DEFAULT 1, assignee TEXT, delegate TEXT, origin TEXT,
            project_id TEXT DEFAULT 'work', planned_for TEXT, plan_order INTEGER,
            due_date TEXT, progress_pct INTEGER, progress_note TEXT,
            reviewed_at INTEGER, rejection_reason TEXT, created_at INTEGER DEFAULT 1,
            started_at INTEGER, completed_at INTEGER, last_failure_error TEXT,
            sprint_id TEXT, scheduled_week TEXT, pinned_bottom INTEGER, result TEXT,
            deal_id TEXT);
        CREATE TABLE task_events (task_id TEXT, kind TEXT, payload TEXT, created_at INTEGER);
        CREATE TABLE sprints (id TEXT, status TEXT, start_date INTEGER);
    """)
    conn.commit()
    conn.close()
    monkeypatch.setattr(db, "KANBAN_DB", path)
    monkeypatch.setattr(canvas, "_today", lambda: "2026-09-25")
    monkeypatch.setattr(canvas.sprints, "get_active_sprint", lambda: None)
    monkeypatch.setattr(sessions, "get_all_sessions", lambda: {})
    monkeypatch.setattr(orchestration, "resolve_superseded_inputs", lambda _: None)
    monkeypatch.setattr(orchestration, "pending_input", lambda: [])

    def seed(task_id, planned_for=None, order=0, status="todo", due=None):
        with sqlite3.connect(path) as conn:
            conn.execute("INSERT INTO tasks (id,title,planned_for,plan_order,status,due_date) "
                         "VALUES (?,?,?,?,?,?)",
                         (task_id, task_id, planned_for, order, status, due))
    return seed


def ids(rows):
    return [row["id"] for row in rows]


@pytest.mark.parametrize("start,last,next_week", [
    ("2026-09-21", "2026-09-27", "2026-09-28"),
    ("2026-12-28", "2027-01-03", "2027-01-04"),
])
def test_selection_and_completion_survive_until_next_monday(plan_db, start, last, next_week):
    plan_db("first", start, 0)
    plan_db("finished", start, 1, status="done")
    for day in (start, last):
        plan = canvas.get_day_plan(day)
        assert ids(plan["do"]) == ["first", "finished"]
        assert plan["counts"]["do_done"] == 1
    assert canvas.get_day_plan(next_week)["do"] == []
    assert ids(canvas.plan_candidates(next_week)["candidates"]) == ["first"]


def test_legacy_midweek_dates_stay_selected_without_duplicate_candidates(plan_db):
    plan_db("monday", "2026-09-21", 0, due="2026-09-01")
    plan_db("wednesday", "2026-09-23", 1, due="2026-09-01")
    plan_db("next-week", "2026-09-28", 2)
    for day in ("2026-09-24", "2026-09-27"):
        plan = canvas.get_day_plan(day, include_candidates=True)
        assert ids(plan["do"]) == ["monday", "wednesday"]
        assert set(ids(plan["do"])).isdisjoint(ids(plan["later"]) + ids(plan["overdue"]))
        assert set(ids(plan["do"])).isdisjoint(ids(plan["candidates"]["candidates"]))


def test_replacing_from_friday_removes_earlier_week_selection_only(plan_db):
    plan_db("remove", "2026-09-21")
    plan_db("keep", "2026-09-23", 1, status="done")
    plan_db("future", "2026-09-28")
    result = canvas.plan_day(["keep"], "2026-09-25")
    assert result["unplanned"] == ["remove"]
    assert ids(canvas.get_day_plan("2026-09-27")["do"]) == ["keep"]
    assert canvas.get_day_plan("2026-09-27")["counts"]["do_done"] == 1
    assert ids(canvas.get_day_plan("2026-09-28")["do"]) == ["future"]


def test_morning_brief_does_not_replace_a_plan_selected_earlier_in_week(plan_db):
    plan_db("chosen", "2026-09-21")
    plan_db("urgent", due="2026-09-01")
    conn = db.get_conn()
    try:
        result = brief.compose_next(conn, "2026-09-25", "morning")
        assert result["plan_committed"] is False
        assert ids(result["tasks"]) == ["chosen"]
        assert conn.execute("SELECT planned_for FROM tasks WHERE id='urgent'").fetchone()[0] is None
    finally:
        conn.close()


def test_reordering_and_single_task_removal_keep_completion(plan_db):
    plan_db("a", "2026-09-21", 0, status="done")
    plan_db("b", "2026-09-22", 1)
    assert canvas.plan_day(["b", "a"], "2026-09-25")["status"] == "ok"
    plan = canvas.get_day_plan("2026-09-27")
    assert ids(plan["do"]) == ["b", "a"]
    assert [t["planned_for"] for t in plan["do"]] == ["2026-09-22", "2026-09-21"]
    assert plan["counts"]["do_done"] == 1
    assert canvas.plan_task("b", clear_plan=True)["status"] == "ok"
    assert ids(canvas.get_day_plan("2026-09-27")["do"]) == ["a"]


def test_wrap_reads_weekly_membership_and_keeps_daily_completion_dates(plan_db):
    plan_db("ongoing", "2026-09-21")
    plan_db("finished", "2026-09-22", 1, status="done")
    with db.get_conn() as conn:
        conn.execute("UPDATE tasks SET completed_at = strftime('%s', '2026-09-24 12:00:00', 'utc') "
                     "WHERE id='finished'")
    wrap = canvas.wrap_day("2026-09-25")
    assert wrap["digest"]["planned"] == 2
    assert ids(wrap["carried"]) == ["ongoing"]
    assert wrap["digest"]["done_today_total"] == 0
    assert canvas.get_day_plan("2026-09-24")["counts"]["done_today"] == 1
    assert canvas.get_day_plan("2026-09-25")["counts"]["done_today"] == 0
