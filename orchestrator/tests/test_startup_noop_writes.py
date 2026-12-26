"""Startup must not advance sync cursors when containment is already correct."""
import json
import shutil

from dashboard import db, orchestration, sprints
from dashboard.migrations import runner


def test_repeated_startup_does_not_log_unchanged_tasks(tmp_path, monkeypatch):
    path = tmp_path / "startup.db"
    shutil.copy(db.KANBAN_DB, path)
    monkeypatch.setattr(db, "KANBAN_DB", path)
    monkeypatch.setattr(sprints, "KANBAN_DB", path)
    monkeypatch.setattr(orchestration, "ORCH_DIR", tmp_path / "orchestration")
    monkeypatch.setattr(orchestration, "SPECS_DIR", tmp_path / "orchestration" / "specs")
    monkeypatch.setattr(runner, "run_backup", lambda: None)

    conn = db.get_conn()
    try:
        inbox = db.resolve_project("inbox", conn)
        assert inbox is not None
        for project in ("startup-root-project", "startup-other-project"):
            conn.execute(
                "INSERT INTO projects (id, slug, name, created_at) VALUES (?, ?, ?, 1)",
                (project, project, project),
            )
        # Seed historical events without the create-time inheritance trigger.
        conn.execute("DROP TRIGGER IF EXISTS trg_decompose_inherit")
        conn.execute("DELETE FROM task_events WHERE kind = 'decomposed'")
        rows = [
            ("startup-inbox-root", inbox),
            ("startup-inbox-a", inbox),
            ("startup-inbox-b", inbox),
            ("startup-project-root", "startup-root-project"),
            ("startup-null", None),
            ("startup-inherit", inbox),
            ("startup-explicit", "startup-other-project"),
        ]
        for task_id, project in rows:
            conn.execute(
                "INSERT INTO tasks (id, title, status, created_by, created_at, project_id) "
                "VALUES (?, ?, 'ready', 'test', 1, ?)",
                (task_id, task_id, project),
            )
        # The default-project INSERT trigger floors NULL to Inbox; restore the
        # historical NULL to exercise backfill's NULL branch independently.
        conn.execute("UPDATE tasks SET project_id = NULL WHERE id = 'startup-null'")
        for root, children in (
            ("startup-inbox-root", ["startup-inbox-a", "startup-inbox-b"]),
            ("startup-project-root", ["startup-null", "startup-inherit", "startup-explicit"]),
        ):
            conn.execute(
                "INSERT INTO task_events (task_id, kind, payload, created_at) VALUES (?, 'decomposed', ?, 1)",
                (root, json.dumps({"child_ids": children})),
            )
        conn.commit()
    finally:
        conn.close()

    assert runner.run()["status"] == "ok"
    conn = db.get_conn()
    try:
        actual = dict(conn.execute("SELECT id, project_id FROM tasks WHERE id LIKE 'startup-%'"))
        assert actual == {
            "startup-inbox-root": inbox,
            "startup-inbox-a": inbox,
            "startup-inbox-b": inbox,
            "startup-project-root": "startup-root-project",
            "startup-null": "startup-root-project",
            "startup-inherit": "startup-root-project",
            "startup-explicit": "startup-other-project",
        }
        parents = dict(conn.execute("SELECT id, parent_id FROM tasks WHERE id LIKE 'startup-%'"))
        assert parents == {
            "startup-inbox-root": None,
            "startup-inbox-a": "startup-inbox-root",
            "startup-inbox-b": "startup-inbox-root",
            "startup-project-root": None,
            "startup-null": "startup-project-root",
            "startup-inherit": "startup-project-root",
            "startup-explicit": "startup-project-root",
        }
        before = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM dashboard_change_log").fetchone()[0]
    finally:
        conn.close()

    assert runner.run()["status"] == "ok"
    conn = db.get_conn()
    try:
        after = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM dashboard_change_log").fetchone()[0]
        assert after == before, f"Second startup appended {after - before} change-log rows"
    finally:
        conn.close()
