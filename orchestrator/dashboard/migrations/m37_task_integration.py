"""Global topics, task side records, conversation links and the change journal.

Native Hermes owns `tasks`, `task_links`, `task_comments` and `task_runs`; their
columns stay untouched. Everything the integration API adds lives in
dashboard-owned tables keyed by task id, with no foreign keys into native tables.

Triggers own the change journal, so a write made by any process (native Hermes,
the dashboard, the MCP server) advances the cursor. `install_tracking` is also
the repair path: the sync API calls it when a trigger is missing.
"""
import json
import uuid

NOW = "CAST(strftime('%s','now') AS INTEGER)"

# Task columns whose change is an edit a client could conflict with. Run,
# claim and heartbeat columns advance the journal but never the revision.
REVISION_COLUMNS = ("title", "body", "status", "priority", "assignee", "owner", "due_date",
                    "sprint_id", "project_id", "archived_at", "reviewed_at", "completion_contract",
                    "workspace_kind", "workspace_path", "branch_name")


def _log(entity, entity_id, op):
    return (f"INSERT INTO dashboard_change_log (entity, entity_id, op, at) "
            f"VALUES ('{entity}', {entity_id}, '{op}', {NOW});")


def _bump(task_id):
    return (f"INSERT INTO dashboard_task_meta (task_id, revision, updated_at) VALUES ({task_id}, 1, {NOW}) "
            f"ON CONFLICT(task_id) DO UPDATE SET revision = revision + 1, updated_at = excluded.updated_at;")


def _triggers():
    changed = " OR ".join(f"OLD.{col} IS NOT NEW.{col}" for col in REVISION_COLUMNS)
    return {
        "dti_task_insert": f"AFTER INSERT ON tasks BEGIN {_log('task', 'NEW.id', 'upsert')} END",
        "dti_task_update": f"AFTER UPDATE ON tasks BEGIN {_log('task', 'NEW.id', 'upsert')} END",
        "dti_task_revision": f"AFTER UPDATE ON tasks WHEN {changed} BEGIN {_bump('NEW.id')} END",
        "dti_task_delete": ("AFTER DELETE ON tasks BEGIN "
                            "DELETE FROM dashboard_task_meta WHERE task_id = OLD.id; "
                            "DELETE FROM dashboard_task_links WHERE task_id = OLD.id; "
                            f"{_log('task', 'OLD.id', 'delete')} END"),
        "dti_dependency_insert": f"AFTER INSERT ON task_links BEGIN {_bump('NEW.child_id')} "
                                 f"{_log('task', 'NEW.child_id', 'upsert')} END",
        "dti_dependency_delete": f"AFTER DELETE ON task_links BEGIN {_bump('OLD.child_id')} "
                                 f"{_log('task', 'OLD.child_id', 'upsert')} END",
        "dti_comment_insert": f"AFTER INSERT ON task_comments BEGIN {_log('task', 'NEW.task_id', 'upsert')} END",
        "dti_run_insert": f"AFTER INSERT ON task_runs BEGIN {_log('task', 'NEW.task_id', 'upsert')} END",
        "dti_run_update": f"AFTER UPDATE ON task_runs BEGIN {_log('task', 'NEW.task_id', 'upsert')} END",
        "dti_meta_insert": f"AFTER INSERT ON dashboard_task_meta BEGIN {_log('task', 'NEW.task_id', 'upsert')} END",
        "dti_meta_update": f"AFTER UPDATE ON dashboard_task_meta BEGIN {_log('task', 'NEW.task_id', 'upsert')} END",
        "dti_link_insert": f"AFTER INSERT ON dashboard_task_links BEGIN {_log('task', 'NEW.task_id', 'upsert')} END",
        "dti_link_update": f"AFTER UPDATE ON dashboard_task_links BEGIN {_log('task', 'NEW.task_id', 'upsert')} END",
        "dti_link_delete": f"AFTER DELETE ON dashboard_task_links BEGIN {_log('task', 'OLD.task_id', 'upsert')} END",
        "dti_topic_insert": f"AFTER INSERT ON dashboard_topics BEGIN {_log('topic', 'NEW.id', 'upsert')} END",
        "dti_topic_update": f"AFTER UPDATE ON dashboard_topics BEGIN {_log('topic', 'NEW.id', 'upsert')} END",
        "dti_topic_delete": f"AFTER DELETE ON dashboard_topics BEGIN {_log('topic', 'OLD.id', 'delete')} END",
        "dti_layout_insert": f"AFTER INSERT ON sprint_editor_layouts BEGIN {_log('outline', 'NEW.sprint_id', 'upsert')} END",
        "dti_layout_update": f"AFTER UPDATE ON sprint_editor_layouts BEGIN {_log('outline', 'NEW.sprint_id', 'upsert')} END",
        "dti_sprint_insert": f"AFTER INSERT ON sprints BEGIN {_log('sprint', 'NEW.id', 'upsert')} END",
        "dti_sprint_update": f"AFTER UPDATE ON sprints BEGIN {_log('sprint', 'NEW.id', 'upsert')} END",
    }


TRIGGER_NAMES = tuple(_triggers())


def missing_triggers(conn):
    present = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
    return [name for name in TRIGGER_NAMES if name not in present]


def install_tracking(conn, rotate_epoch=False):
    """Create any missing trigger. A repair (or `rotate_epoch`) starts a new epoch:
    changes made while a trigger was missing are lost, so clients must resnapshot."""
    missing = missing_triggers(conn)
    for name, body in _triggers().items():
        if name in missing:
            conn.execute(f"CREATE TRIGGER {name} {body}")
    if missing or rotate_epoch:
        conn.execute("INSERT INTO dashboard_sync_state (key, value) VALUES ('epoch', ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (uuid.uuid4().hex[:12],))
    return missing


def _backfill_topics(conn):
    """Lift saved `topic:*` groups out of per-sprint layouts into global topics.

    Ids are kept as saved; topics are never merged by name. The newest layout
    names a topic. A task's membership comes from the active sprint's layout
    first, then its newest historical placement. `project:*` groups stay views.
    """
    rows = conn.execute(
        "SELECT l.sprint_id, l.layout_json, l.updated_at, s.status FROM sprint_editor_layouts l "
        "LEFT JOIN sprints s ON s.id = l.sprint_id "
        "ORDER BY (s.status = 'active') DESC, l.updated_at DESC, l.sprint_id DESC").fetchall()
    known_tasks = {row[0] for row in conn.execute("SELECT id FROM tasks")}
    topics, members = {}, {}
    for sprint_id, layout_json, updated_at, _status in rows:
        for group in json.loads(layout_json):
            if group["id"].startswith("project:"):
                continue
            topics.setdefault(group["id"], (group["name"], updated_at))
            for task_id in group["task_ids"]:
                if task_id in known_tasks:
                    members.setdefault(task_id, group["id"])
    for topic_id, (name, updated_at) in topics.items():
        conn.execute("INSERT OR IGNORE INTO dashboard_topics (id, name, created_at, updated_at, revision) "
                     "VALUES (?, ?, ?, ?, 1)", (topic_id, name, updated_at, updated_at))
    for task_id, topic_id in members.items():
        conn.execute("INSERT INTO dashboard_task_meta (task_id, topic_id, revision, updated_at) "
                     f"VALUES (?, ?, 0, {NOW}) ON CONFLICT(task_id) DO UPDATE SET topic_id = excluded.topic_id",
                     (task_id, topic_id))


SCHEMA = """
        CREATE TABLE IF NOT EXISTS dashboard_topics (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 120),
            archived_at INTEGER,
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL,
            revision INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS dashboard_task_meta (
            task_id TEXT PRIMARY KEY,
            topic_id TEXT REFERENCES dashboard_topics(id),
            revision INTEGER NOT NULL DEFAULT 0,
            updated_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_dashboard_task_meta_topic ON dashboard_task_meta(topic_id);
        CREATE TABLE IF NOT EXISTS dashboard_task_links (
            link_id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            environment_id TEXT NOT NULL,
            thread_id TEXT NOT NULL,
            role TEXT,
            is_primary INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0, 1)),
            created_at INTEGER NOT NULL,
            UNIQUE (task_id, provider, environment_id, thread_id)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_dashboard_task_links_primary
            ON dashboard_task_links(task_id) WHERE is_primary = 1;
        CREATE TABLE IF NOT EXISTS dashboard_change_log (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            entity TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            op TEXT NOT NULL CHECK (op IN ('upsert', 'delete')),
            at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS dashboard_idempotency (
            key TEXT PRIMARY KEY,
            request_hash TEXT NOT NULL,
            status_code INTEGER NOT NULL,
            response_json TEXT NOT NULL,
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS dashboard_sync_state (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
"""


def m37_task_integration(conn) -> None:
    # One statement per execute: executescript would commit the runner's transaction.
    for statement in SCHEMA.split(";"):
        if statement.strip():
            conn.execute(statement)
    # Legacy bootstrap issues zero-row writes on later boots. SQLite creates
    # this sequence row even when their tracking triggers insert no events.
    # Initialize it now so the first and subsequent boots are identical.
    conn.execute("INSERT INTO sqlite_sequence (name, seq) "
                 "SELECT 'dashboard_change_log', 0 WHERE NOT EXISTS "
                 "(SELECT 1 FROM sqlite_sequence WHERE name = 'dashboard_change_log')")
    _backfill_topics(conn)
    install_tracking(conn, rotate_epoch=True)
