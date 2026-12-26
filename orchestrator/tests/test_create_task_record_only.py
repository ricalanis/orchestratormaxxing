"""``record_only`` create_task births a card the dispatcher can never claim.

The 2026-09-30 incident (t_3610f473): the AE Briefing cron session created the
episodic record via ``hermes kanban create`` (born ``ready``), the dispatcher's
60s tick claimed it and spawned a duplicate worker while the cron session did
the same work; the session's raw force-close then stranded the dispatcher's run.

The 2026-11-06 regression this file now pins (t_9c58af28): the fix crossed as
``--initial-status done``, which the Hermes CLI does NOT accept — its choices are
``kb.VALID_INITIAL_STATUSES == {"running", "blocked"}`` — so every record_only
call died on a usage error and the caller's unflagged retry produced a born
``ready`` card that was claimed 46 s later. The previous version of this file
passed *while that was broken*, because it stubbed the CLI: a stub cannot
disagree with the argv it is handed, so "the tool passes `done`" was asserted as
if it proved "the CLI accepts `done`".

So the boundary here is real: tests 1-2 spawn the actual `hermes kanban` binary
against a private board (``HERMES_KANBAN_HOME`` + ``HERMES_KANBAN_DB`` +
``HERMES_KANBAN_WORKSPACES_ROOT`` all under ``tmp_path``) and assert on the
stored ``tasks`` row plus the card's event stream — never on CLI stdout. Tests
3-4 keep the cheap argv-level pin (a stubbed CLI) so a dropped flag is caught
without a subprocess.

The operator's live ~/.hermes/kanban.db is never opened for writing: the fixture
takes a read-only sqlite backup snapshot, so nothing can land there even by
accident (conftest's own sandbox copy is the first, preferred source).
"""
import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mcp_server as mcp
from dashboard import db, sprints


# --- fixtures ---------------------------------------------------------------

@pytest.fixture()
def board(tmp_path, monkeypatch):
    """A private board the real CLI can write: schema copied, paths redirected.

    The snapshot must be *WAL-consistent*: conftest hands the suite a
    ``shutil.copy`` of the live DB taken at import time, and a plain file copy
    silently omits everything still living in ``-wal`` — measured on this host,
    that copy carried the migration bookkeeping for ``initiatives`` without the
    table itself, so the CLI's create path died on ``no such table: main.
    initiatives`` (a stubbed CLI can never show this, which is precisely how the
    defect in this file survived). So: prefer the sandbox when it is complete,
    else take a READ-ONLY sqlite backup snapshot of the live file (read-only —
    the suite's rule is that nothing may ever *write* there).
    """
    home = tmp_path / "hermes-home"
    home.mkdir()
    dbpath = home / "kanban.db"
    _snapshot_schema(dbpath)

    monkeypatch.setenv("HERMES_KANBAN_HOME", str(home))
    monkeypatch.setenv("HERMES_KANBAN_DB", str(dbpath))
    monkeypatch.setenv("HERMES_KANBAN_WORKSPACES_ROOT", str(home / "workspaces"))
    monkeypatch.delenv("HERMES_KANBAN_BOARD", raising=False)
    # The CLI refuses mutations from a delegate_task child context. The MCP
    # server is its own process, so the test must not inherit a worker's mark —
    # otherwise every CLI call below would be rejected by that guard instead of
    # exercising the behaviour under test.
    monkeypatch.delenv("HERMES_DELEGATED_CHILD_CONTEXT", raising=False)

    monkeypatch.setattr(db, "KANBAN_DB", dbpath)
    monkeypatch.setattr(sprints, "KANBAN_DB", dbpath)
    monkeypatch.setattr(mcp, "KANBAN_DB", dbpath)
    return dbpath


_REQUIRED_TABLES = ("tasks", "task_events", "projects", "initiatives")


def _snapshot_schema(target):
    """Write a complete schema+data snapshot to ``target``; fail loud if partial."""
    sources = [db.KANBAN_DB, Path.home() / ".hermes" / "kanban.db"]
    for src in sources:
        if not Path(src).exists():
            continue
        try:
            conn = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
        except sqlite3.Error:
            continue
        try:
            conn.backup(sqlite3.connect(target))
        finally:
            conn.close()
        if not _missing_tables(target):
            return
    missing = _missing_tables(target)
    raise AssertionError(
        f"no usable kanban schema snapshot (missing {missing}); "
        f"tried {[str(s) for s in sources]}")


def _missing_tables(path):
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error:
        return list(_REQUIRED_TABLES)
    try:
        names = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")}
    finally:
        conn.close()
    return [t for t in _REQUIRED_TABLES if t not in names]


def _row(path, task_id):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT status, completed_at, claim_lock, claim_expires, worker_pid, result "
        "FROM tasks WHERE id = ?", (task_id,),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def _event_kinds(path, task_id):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    kinds = [r["kind"] for r in conn.execute(
        "SELECT kind FROM task_events WHERE task_id = ? ORDER BY created_at, id",
        (task_id,),
    )]
    conn.close()
    return kinds


def _cli(*argv):
    """The real binary, in the redirected board the fixture installed."""
    return subprocess.run(["hermes", "kanban", *argv],
                          capture_output=True, text=True, timeout=60)


# --- 1. the real boundary: record_only ---------------------------------------

def test_record_only_stores_a_done_row_that_no_lane_can_claim(board):
    """AC: the stored status is ``done`` and the card is unreachable to the dispatcher."""
    out = json.loads(mcp.tool_create_task({
        "title": "AE Briefing Wed (episodic record)",
        "record_only": True,
        "assignee": "default",
    }))

    assert "error" not in out, out
    task_id = out["task_id"]
    assert task_id.startswith("t_"), out

    row = _row(board, task_id)
    assert row is not None
    assert row["status"] == "done", row          # the defect's exact symptom
    assert row["completed_at"] is not None
    assert row["claim_lock"] is None and row["claim_expires"] is None
    assert row["worker_pid"] is None

    # The create response agrees with the row it just wrote.
    assert out["task_status"] == "done"
    assert out["record_only_closed"] is True

    kinds = _event_kinds(board, task_id)
    assert "created" in kinds and "completed" in kinds
    assert "spawned" not in kinds and "claimed" not in kinds, kinds

    # Negative proof from the dispatcher's own side: the claim verb — the exact
    # thing that spawns a worker — refuses the card.
    claim = _cli("claim", task_id)
    assert claim.returncode != 0, claim.stdout
    assert _row(board, task_id)["status"] == "done"
    assert "spawned" not in _event_kinds(board, task_id)
    assert "claimed" not in _event_kinds(board, task_id)


# --- 2. the real boundary: delegation ---------------------------------------

def test_delegation_create_lands_ready_and_stays_claimable(board):
    """AC: record_only absent → born ``ready`` and dispatch still works."""
    out = json.loads(mcp.tool_create_task({
        "title": "Delegated research",
        "assignee": "default",
    }))

    assert "error" not in out, out
    task_id = out["task_id"]
    row = _row(board, task_id)
    assert row["status"] == "ready", row
    assert row["completed_at"] is None
    assert out.get("record_only_closed") is None      # untouched path

    # Dispatchability, proven where it matters: the claim verb takes it.
    claim = _cli("claim", task_id)
    assert claim.returncode == 0, claim.stderr
    assert _row(board, task_id)["status"] == "running"
    assert "claimed" in _event_kinds(board, task_id)


# --- 3. argv pin (stubbed CLI, no subprocess) -------------------------------

def _stub_cli(monkeypatch, path):
    """Record argv; mirror the kernel (create→row, complete→done)."""
    calls = []

    def fake_cli(argv):
        calls.append(list(argv))
        now = int(time.time())
        conn = sqlite3.connect(path)
        if argv[0] == "create":
            task_id = f"t_stub{len(calls):04d}"
            status = "blocked" if "--initial-status" in argv else "ready"
            conn.execute(
                "INSERT INTO tasks (id, title, assignee, status, priority, "
                "created_by, created_at, workspace_kind, consecutive_failures, goal_mode) "
                "VALUES (?, ?, 'default', ?, 0, 'test', ?, 'scratch', 0, 0)",
                (task_id, argv[1], status, now),
            )
            conn.commit()
            conn.close()
            return 0, json.dumps({"id": task_id, "status": status}), ""
        if argv[0] == "complete":
            conn.execute("UPDATE tasks SET status = 'done', completed_at = ? WHERE id = ?",
                         (now, argv[1]))
            conn.commit()
            conn.close()
            return 0, f"Completed {argv[1]}", ""
        conn.close()
        return 1, "", f"unexpected verb {argv[0]}"

    monkeypatch.setattr(mcp, "run_hermes_cli", fake_cli)
    return calls


def test_record_only_never_crosses_the_unsupported_done_flag(board, monkeypatch):
    """The defect: ``--initial-status done`` is not a CLI choice. Pin its absence."""
    calls = _stub_cli(monkeypatch, board)

    out = json.loads(mcp.tool_create_task({
        "title": "SDR Briefing Mon", "record_only": True, "assignee": "default",
    }))
    assert "error" not in out, out

    create = calls[0]
    assert create[0] == "create"
    assert "--initial-status" in create, create
    status_value = create[create.index("--initial-status") + 1]
    assert status_value == "blocked", create
    assert "done" not in [a for i, a in enumerate(create)
                          if i and create[i - 1] == "--initial-status"], create

    # ...and the card is then closed through the lifecycle, not by a raw write.
    assert calls[1][0] == "complete" and calls[1][1] == out["task_id"], calls
    assert _row(board, out["task_id"])["status"] == "done"


def test_explicit_record_only_false_is_the_default_dispatchable_path(board, monkeypatch):
    """Explicit record_only=False must behave exactly like omission."""
    calls = _stub_cli(monkeypatch, board)

    out = json.loads(mcp.tool_create_task({
        "title": "Explicit delegation", "record_only": False, "assignee": "ricardo",
    }))

    assert "error" not in out, out
    assert [c[0] for c in calls] == ["create"], calls     # no closing call
    assert "--initial-status" not in calls[0], calls[0]
    assert _row(board, out["task_id"])["status"] == "ready"
