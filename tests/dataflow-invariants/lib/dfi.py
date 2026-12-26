"""Shared helpers for the dataflow-invariants checks.

Everything a check touches lives under $DFI_SBX (run.sh creates it and removes
it). `guard()` refuses to continue if any path a check is about to use resolves
outside that sandbox, so a check can never reach the live kanban database, a
real queue, or a credential store, whatever the caller's environment was.
"""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.environ["DFI_ROOT"]).resolve()
SBX = Path(os.environ["DFI_SBX"]).resolve()
ORCH = ROOT / "orchestrator"


def _inside(path) -> bool:
    try:
        Path(path).resolve().relative_to(SBX)
        return True
    except ValueError:
        return False


def guard(*paths) -> None:
    for p in (Path.home(), os.environ.get("TMPDIR", ""), *paths):
        if not p or not _inside(p):
            print(f"REFUSED: {p!r} is outside the sandbox {SBX}")
            sys.exit(3)


def finish(check_id: str, invariant: str, problems: list) -> None:
    """One line on success, the evidence on failure. Exit code is the verdict."""
    if problems:
        print(f"{check_id} BROKEN: {invariant}")
        for p in problems:
            print(f"  - {p}")
        sys.exit(1)
    print(f"{check_id} {invariant}")
    sys.exit(0)


# ── harness tools ────────────────────────────────────────────────────────────

def tool(name: str) -> str:
    return str(ROOT / "bin" / name)


def run(argv, cwd=None, env=None, timeout=20, stdin=None):
    full = dict(os.environ)
    full.update(env or {})
    return subprocess.run([str(a) for a in argv], cwd=str(cwd) if cwd else None, env=full,
                          capture_output=True, text=True, timeout=timeout, input=stdin)


def git_repo(name: str = "repo") -> Path:
    """A scratch git repository: the queue and log tools scope to the git root."""
    repo = SBX / name
    repo.mkdir(parents=True, exist_ok=True)
    guard(repo)
    for argv in (["git", "init", "-q", "."],
                 ["git", "config", "user.email", "dfi@example.invalid"],
                 ["git", "config", "user.name", "dfi"]):
        r = run(argv, cwd=repo)
        if r.returncode != 0:
            print(f"fixture: {' '.join(argv)} failed: {r.stderr.strip()}")
            sys.exit(3)
    return repo


def jsonl(path) -> list:
    rows = []
    p = Path(path)
    if p.is_file():
        for line in p.read_text().splitlines():
            if line.strip():
                rows.append(json.loads(line))
    return rows


# ── orchestrator fixture: a real SQLite file with the project's own schema ───

# The kanban base tables belong to the Hermes kernel, which this repository
# does not ship; the dashboard's migration chain only extends them. These are
# the columns the dashboard code reads or writes, enough to build on.
_BASE = """
CREATE TABLE tasks (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT, assignee TEXT,
    status TEXT NOT NULL, priority INTEGER DEFAULT 0, created_by TEXT,
    created_at INTEGER NOT NULL, started_at INTEGER, completed_at INTEGER,
    workspace_kind TEXT NOT NULL DEFAULT 'scratch', workspace_path TEXT,
    branch_name TEXT, project_id TEXT, claim_lock TEXT, claim_expires INTEGER,
    tenant TEXT, result TEXT, idempotency_key TEXT,
    consecutive_failures INTEGER NOT NULL DEFAULT 0, worker_pid INTEGER,
    worker_started_at INTEGER, last_failure_error TEXT, max_runtime_seconds INTEGER,
    last_heartbeat_at INTEGER, current_run_id INTEGER, workflow_template_id TEXT,
    current_step_key TEXT, skills TEXT,
    session_id TEXT, sprint_id TEXT, completion_contract TEXT);
CREATE TABLE task_links (parent_id TEXT NOT NULL, child_id TEXT NOT NULL,
    PRIMARY KEY (parent_id, child_id));
CREATE TABLE task_comments (id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL,
    author TEXT NOT NULL, body TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE task_events (id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL,
    run_id INTEGER, kind TEXT NOT NULL, payload TEXT, created_at INTEGER NOT NULL);
CREATE TABLE task_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL,
    profile TEXT, step_key TEXT, status TEXT NOT NULL, claim_lock TEXT,
    claim_expires INTEGER, worker_pid INTEGER, worker_started_at INTEGER,
    max_runtime_seconds INTEGER, last_heartbeat_at INTEGER, started_at INTEGER NOT NULL,
    ended_at INTEGER, outcome TEXT, summary TEXT, metadata TEXT, error TEXT);
CREATE TABLE projects (id TEXT PRIMARY KEY, slug TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
    description TEXT, color TEXT, icon TEXT, created_at INTEGER NOT NULL, archived_at INTEGER);
CREATE TABLE sprints (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, name TEXT NOT NULL,
    goal TEXT, start_date INTEGER NOT NULL, end_date INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'planning', closed_at INTEGER, created_at INTEGER NOT NULL);
CREATE TABLE task_sprints (task_id TEXT NOT NULL, sprint_id TEXT NOT NULL,
    PRIMARY KEY (task_id, sprint_id));
CREATE TABLE orch_meta (key TEXT PRIMARY KEY, value TEXT);
INSERT INTO orch_meta VALUES ('strategy_migrated', '1');
"""


def orch_db(name: str = "kanban.db", create: bool = True) -> Path:
    """Create the scratch database and point the dashboard modules at it.

    Must run before the first `import dashboard.*`: dashboard.db resolves the
    path once, at import. Returns the path; `orch_migrate()` then applies the
    project's own migration chain to it. A second process that joins an
    existing scratch file passes create=False.
    """
    path = SBX / name
    guard(path)
    os.environ["HERMES_KANBAN_DB"] = str(path)
    os.environ["HERMES_BACKUP_DIR"] = str(SBX / "backups")
    os.environ["ORCH_DIR"] = str(SBX / "orch")
    os.environ["GRAPH_DB"] = str(SBX / "graph.db")
    os.environ["HERMES_DASHBOARD_TOKEN"] = ""
    if create:
        conn = sqlite3.connect(str(path))
        conn.executescript(_BASE)
        conn.commit()
        conn.close()
    sys.path.insert(0, str(ORCH))
    from dashboard import db  # noqa: E402
    if Path(db.KANBAN_DB).resolve() != path:
        print(f"REFUSED: dashboard.db resolved {db.KANBAN_DB}, not the scratch file")
        sys.exit(3)
    return path


# Migrations whose module imports the web framework just to create a table. The
# checks run on a bare interpreter (no FastAPI), and none of them needs these.
_NEEDS_WEB = {"m41_task_status_proposals"}


def orch_migrate() -> list:
    """Apply the project's own schema: the legacy ensure chain, then every
    versioned migration in registry order. Same functions the dashboard runs at
    start; only the pre-migration backup (it snapshots the live database
    location) and the web-framework-bound entries are left out."""
    from dashboard import db
    from dashboard.migrations import runner
    runner.ensure_legacy_schema()
    conn = db.get_conn()
    applied = []
    try:
        for name, apply_fn in runner.MIGRATIONS:
            if name in _NEEDS_WEB:
                continue
            apply_fn(conn)
            applied.append(name)
        conn.commit()
    finally:
        conn.close()
    return applied


def q(path, sql, *args) -> list:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


def x(path, sql, *args) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(sql, args)
        conn.commit()
    finally:
        conn.close()
