"""Regression: a non-numeric created_at must not 500 the task firehose.

The 2026-10 incident (172+ errors/24h on GET /api/tasks?status=done): task
t_80fafbb0 was written with created_at='ricardo' / created_by='1790831104'
(swapped at insert). `Task.age_seconds` did `time.time() - self.created_at`
raw, so `to_dict()` raised TypeError('float' and 'str') and — because
`GET /api/tasks` is a firehose over every row — ONE bad row 500'd the whole
endpoint, including ?status=done (whose filter param the firehose ignores).

Two layers are asserted here, matching the fix:

  * data repair: the DB now holds integer created_at / 'ricardo' created_by;
  * the guard: even with a corrupt row re-introduced, /api/tasks answers 200
    and the corrupt card degrades to age_seconds=null instead of raising.

DB isolation: per-test tmp copy (conftest's $HERMES_KANBAN_DB sandbox is the
base — never the live DB), repointed the suite-standard way.

Run: .venv/bin/python -m pytest tests/test_age_seconds_guard.py
"""
import os
import shutil
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

import sys
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from dashboard import db as _db  # noqa: E402  (sandbox-safe via conftest)

_NOW = int(time.time())


class _SandboxCase(unittest.TestCase):
    """Per-test tmp copy of the session sandbox DB, repointed like the suite."""

    def setUp(self):
        base = Path(os.environ["HERMES_KANBAN_DB"])
        fd, tmp = tempfile.mkstemp(prefix="kanban_age_guard_", suffix=".db")
        os.close(fd)
        shutil.copy(base, tmp)
        self.tmp = Path(tmp)
        self._orig = _db.KANBAN_DB
        _db.KANBAN_DB = self.tmp

    def tearDown(self):
        _db.KANBAN_DB = self._orig
        try:
            self.tmp.unlink()
        except OSError:
            pass

    def _conn(self):
        c = sqlite3.connect(self.tmp)
        c.row_factory = sqlite3.Row
        return c

    def _insert_corrupt_row(self, task_id="t_corrupt01"):
        """Re-introduce the exact incident shape: created_at='ricardo'."""
        c = self._conn()
        try:
            c.execute(
                "INSERT INTO tasks (id, title, status, created_by, created_at, "
                "workspace_kind) VALUES (?, 'corrupt row', 'ready', ?, ?, 'scratch')",
                (task_id, str(_NOW), "ricardo"),
            )
            c.commit()
        finally:
            c.close()


@unittest.skipUnless(Path(_db.KANBAN_DB).exists(), "kanban.db unavailable")
class DataRepairVerified(unittest.TestCase):
    """Layer 1: the repaired incident row is integer/'ricardo' in the sandbox."""

    def test_incident_row_is_repaired(self):
        c = sqlite3.connect(_db.KANBAN_DB)
        c.row_factory = sqlite3.Row
        try:
            row = c.execute(
                "SELECT created_at, created_by FROM tasks WHERE id = ?",
                ("t_80fafbb0",),
            ).fetchone()
            if row is None:
                self.skipTest("t_80fafbb0 not in this DB copy")
        finally:
            c.close()
        self.assertIsInstance(row["created_at"], int,
                              f"created_at must be int, got {row['created_at']!r}")
        self.assertEqual(row["created_by"], "ricardo")

    def test_no_non_numeric_created_at_rows_anywhere(self):
        c = sqlite3.connect(_db.KANBAN_DB)
        try:
            n = c.execute(
                "SELECT COUNT(*) FROM tasks "
                "WHERE typeof(created_at) NOT IN ('integer','real')"
            ).fetchone()[0]
        finally:
            c.close()
        self.assertEqual(n, 0, f"{n} task rows hold a non-numeric created_at")


class AgeSecondsGuard(_SandboxCase):
    """Layer 2: age_seconds degrades to None, never raises."""

    def test_numeric_created_at_returns_float(self):
        c = self._conn()
        try:
            c.execute(
                "INSERT INTO tasks (id, title, status, created_by, created_at, "
                "workspace_kind) VALUES ('t_numeric01', 'ok row', 'ready', "
                "'ricardo', ?, 'scratch')", (_NOW,))
            c.commit()
        finally:
            c.close()
        task = _db.get_task("t_numeric01")
        self.assertIsNotNone(task)
        age = task.age_seconds
        self.assertIsInstance(age, float)
        self.assertGreaterEqual(age, 0.0)

    def test_string_created_at_degrades_to_none(self):
        self._insert_corrupt_row()
        task = _db.get_task("t_corrupt01")
        self.assertIsNotNone(task)
        self.assertIsNone(task.age_seconds,
                          "corrupt created_at must degrade to None, not raise")

    def test_to_dict_with_corrupt_row_survives(self):
        self._insert_corrupt_row()
        all_tasks = _db.get_all_tasks()
        # The firehose must not raise for ANY row, corrupt included.
        dicts = [t.to_dict() for t in all_tasks]
        corrupt = next(d for d in dicts if d["id"] == "t_corrupt01")
        self.assertIsNone(corrupt["age_seconds"])
        sane = [d for d in dicts if d["id"] != "t_corrupt01"]
        self.assertTrue(sane, "sandbox base DB must have other tasks")
        for d in sane:
            if d["age_seconds"] is not None:
                self.assertIsInstance(d["age_seconds"], float)


@unittest.skipUnless(Path(getattr(_db, "KANBAN_DB", "/nonexistent")).exists(),
                    "dashboard API stack unavailable")
class ApiFirehoseSurvivesCorruptRow(_SandboxCase):
    """Layer 2, HTTP edge: GET /api/tasks (and ?status=done) answer 200 even
    when a corrupt row exists — the original 172-errors/24h failure mode."""

    def test_get_api_tasks_200_with_corrupt_row(self):
        self._insert_corrupt_row()
        from starlette.testclient import TestClient
        from dashboard.api import app
        with TestClient(app, raise_server_exceptions=False) as client:
            r = client.get("/api/tasks")
            self.assertEqual(r.status_code, 200, r.text[:300])
            self.assertIn("tasks", r.json())
            r2 = client.get("/api/tasks?status=done")
            self.assertEqual(r2.status_code, 200, r2.text[:300])


if __name__ == "__main__":
    unittest.main()