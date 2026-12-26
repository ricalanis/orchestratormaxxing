"""Sprint editor contract: real rows, isolated DB, revision-checked arrangement."""
import json
import os
import shutil
import tempfile
import time

import pytest
from fastapi.testclient import TestClient

with tempfile.TemporaryDirectory(prefix='editor-bootstrap-backups-') as backup_dir:
    _prior_backup_dir = os.environ.get('HERMES_BACKUP_DIR')
    os.environ['HERMES_BACKUP_DIR'] = backup_dir
    try:
        from dashboard import api, db, sprints
    finally:
        if _prior_backup_dir is None:
            os.environ.pop('HERMES_BACKUP_DIR', None)
        else:
            os.environ['HERMES_BACKUP_DIR'] = _prior_backup_dir


@pytest.fixture
def editor(tmp_path, monkeypatch):
    path = tmp_path / "editor.db"
    shutil.copy(db.KANBAN_DB, path)
    monkeypatch.setattr(db, "KANBAN_DB", path)
    monkeypatch.setattr(sprints, "KANBAN_DB", path)
    conn = db.get_conn()
    conn.execute("UPDATE sprints SET status='planning' WHERE status='active'")
    now = int(time.time())
    conn.execute("INSERT INTO sprints (id,name,status,start_date,end_date,created_at) "
                 "VALUES ('editor-cycle','Editor week','active',?,?,?)",
                 (now - 60, now + 86400, now))
    for task_id, status in [("editor-a", "ready"), ("editor-b", "blocked"),
                            ("editor-done", "done"), ("editor-archived", "archived")]:
        conn.execute("INSERT INTO tasks (id,title,status,assignee,created_by,created_at,sprint_id) "
                     "VALUES (?,?,?,'ricardo','test',?,'editor-cycle')",
                     (task_id, task_id, status, now))
    conn.execute("INSERT INTO tasks (id,title,status,created_by,created_at) "
                 "VALUES ('editor-outsider','Other sprint','ready','test',?)", (now,))
    conn.commit()
    conn.close()
    with TestClient(api.app) as client:
        yield client, path


def test_landing_preserves_explicit_dashboard_routes(editor):
    client, _ = editor
    assert 'id="sprint-editor"' in client.get('/').text
    for url in ['/?tab=today', '/?tab=board', '/?entity=task:editor-a', '/sessions']:
        assert 'id="sprint-editor"' not in client.get(url).text


def test_reads_live_sprint_and_excludes_archived_tasks(editor):
    client, _ = editor
    data = client.get('/api/sprint-editor').json()
    assert data['cycle']['id'] == 'editor-cycle'
    assert {t['id'] for t in data['tasks']} == {'editor-a', 'editor-b', 'editor-done'}
    assert data['revision'] == 0


def test_layout_persists_without_changing_task_ownership(editor):
    client, path = editor
    data = client.get('/api/sprint-editor').json()
    original_project = next(t['project_id'] for t in data['tasks'] if t['id'] == 'editor-b')
    groups = [{'id': 'topic:5f0c7a52-2b8e-4c4e-9d55-1f7f3b6c2a10', 'name': 'Data quality',
               'task_ids': ['editor-b', 'editor-a', 'editor-done']}]
    response = client.put('/api/sprint-editor/layout', json={
        'sprint_id': data['cycle']['id'], 'revision': 0, 'groups': groups})
    assert response.status_code == 200, response.text
    saved = client.get('/api/sprint-editor').json()
    assert saved['groups'] == groups
    assert saved['revision'] == 1
    conn = db.get_conn()
    task = conn.execute("SELECT title,status,sprint_id,project_id FROM tasks WHERE id='editor-b'").fetchone()
    assert tuple(task) == ('editor-b', 'blocked', 'editor-cycle', original_project)
    conn.close()


@pytest.mark.parametrize('change', ['duplicate', 'foreign', 'missing', 'blank', 'oversized'])
def test_invalid_layout_is_atomic(editor, change):
    client, _ = editor
    data = client.get('/api/sprint-editor').json()
    groups = data['groups']
    if change == 'duplicate':
        groups[0]['task_ids'].append('editor-a')
    elif change == 'foreign':
        groups[0]['task_ids'].append('editor-outsider')
    elif change == 'missing':
        groups[0]['task_ids'].remove('editor-a')
    elif change == 'blank':
        groups[0]['name'] = ' '
    else:
        groups[0]['name'] = 'x' * 121
    result = client.put('/api/sprint-editor/layout', json={
        'sprint_id': data['cycle']['id'], 'revision': 0, 'groups': groups})
    assert result.status_code in (409, 422)
    assert client.get('/api/sprint-editor').json()['revision'] == 0


def test_stale_client_cannot_overwrite_saved_layout(editor):
    client, _ = editor
    data = client.get('/api/sprint-editor').json()
    payload = {'sprint_id': data['cycle']['id'], 'revision': 0, 'groups': data['groups']}
    assert client.put('/api/sprint-editor/layout', json=payload).status_code == 200
    assert client.put('/api/sprint-editor/layout', json=payload).status_code == 409


def test_cycle_roll_and_new_tasks_require_refresh(editor):
    client, _ = editor
    data = client.get('/api/sprint-editor').json()
    payload = {'sprint_id': data['cycle']['id'], 'revision': 0, 'groups': data['groups']}
    conn = db.get_conn()
    conn.execute("UPDATE tasks SET sprint_id='editor-cycle' WHERE id='editor-outsider'")
    conn.commit()
    conn.close()
    assert client.put('/api/sprint-editor/layout', json=payload).status_code == 409
    fresh = client.get('/api/sprint-editor').json()
    assert 'editor-outsider' in [tid for g in fresh['groups'] for tid in g['task_ids']]
    conn = db.get_conn()
    conn.execute("UPDATE sprints SET status='completed' WHERE id='editor-cycle'")
    conn.commit()
    conn.close()
    assert client.put('/api/sprint-editor/layout', json=payload).status_code == 409


def test_title_and_completion_use_existing_audited_writers(editor):
    client, _ = editor
    assert client.patch('/api/tasks/editor-a', json={'title': 'Edited inline'}).status_code == 200
    assert client.patch('/api/tasks/editor-a', json={'status': 'done'}).status_code == 200
    data = client.get('/api/sprint-editor').json()
    task = next(t for t in data['tasks'] if t['id'] == 'editor-a')
    assert task['title'] == 'Edited inline' and task['status'] == 'done'
    conn = db.get_conn()
    row = conn.execute("SELECT reviewed_at FROM tasks WHERE id='editor-a'").fetchone()
    kinds = {r[0] for r in conn.execute("SELECT kind FROM task_events WHERE task_id='editor-a'")}
    conn.close()
    assert row[0] and {'task_updated', 'status_changed'} <= kinds


def test_no_active_sprint_is_an_honest_empty_state(editor):
    client, _ = editor
    conn = db.get_conn()
    conn.execute("UPDATE sprints SET status='completed' WHERE status='active'")
    conn.commit()
    conn.close()
    data = client.get('/api/sprint-editor').json()
    assert data['cycle'] is None and data['tasks'] == []


def test_layout_write_inherits_bearer_auth(editor, monkeypatch):
    client, _ = editor
    data = client.get('/api/sprint-editor').json()
    payload = {'sprint_id': data['cycle']['id'], 'revision': 0, 'groups': data['groups']}
    monkeypatch.delenv('TESTING', raising=False)
    monkeypatch.setattr(api, '_DASH_TOKEN', 'isolated-editor-test-token')
    assert client.put('/api/sprint-editor/layout', json=payload).status_code == 401
    assert client.put('/api/sprint-editor/layout', json=payload,
                      headers={'Authorization': 'Bearer isolated-editor-test-token'}).status_code == 200


def test_migration_is_idempotent_and_preserves_saved_layout(editor):
    from dashboard.migrations.m36_sprint_editor import m36_sprint_editor
    client, _ = editor
    data = client.get('/api/sprint-editor').json()
    assert client.put('/api/sprint-editor/layout', json={
        'sprint_id': data['cycle']['id'], 'revision': 0, 'groups': data['groups']}).status_code == 200
    conn = db.get_conn()
    m36_sprint_editor(conn)
    m36_sprint_editor(conn)
    conn.commit()
    conn.close()
    assert client.get('/api/sprint-editor').json()['revision'] == 1


@pytest.fixture
def native_kanban(monkeypatch):
    """Exercise the installed Hermes readiness writer, never its live DB."""
    import importlib
    from pathlib import Path
    source = Path.home() / '.hermes' / 'hermes-agent'
    if not (source / 'hermes_cli' / 'kanban_db.py').is_file():
        pytest.skip('native Hermes checkout required for readiness integration')
    monkeypatch.syspath_prepend(str(source))
    return importlib.import_module('hermes_cli.kanban_db')


def test_dashboard_block_survives_native_readiness_ticks(editor, native_kanban):
    client, _ = editor
    assert client.patch('/api/tasks/editor-a', json={'status': 'blocked'}).status_code == 200
    conn = db.get_conn()
    try:
        for _ in range(2):
            native_kanban.recompute_ready(conn)
            data = client.get('/api/sprint-editor').json()
            assert next(t['status'] for t in data['tasks'] if t['id'] == 'editor-a') == 'blocked'
        assert conn.execute("SELECT kind FROM task_events WHERE task_id='editor-a' "
                            "AND kind IN ('blocked','unblocked') ORDER BY id DESC LIMIT 1").fetchone()[0] == 'blocked'
    finally:
        conn.close()


@pytest.mark.parametrize('destination', ['ready', 'backlog', 'in_progress', 'review', 'done', 'rejected', 'cancelled'])
def test_dashboard_unblock_releases_native_sticky_marker(editor, native_kanban, destination):
    client, _ = editor
    for status in ('blocked', destination):
        assert client.patch('/api/tasks/editor-a', json={'status': status}).status_code == 200
    conn = db.get_conn()
    try:
        assert conn.execute("SELECT kind FROM task_events WHERE task_id='editor-a' "
                            "AND kind IN ('blocked','unblocked') ORDER BY id DESC LIMIT 1").fetchone()[0] == 'unblocked'
        # A later automatic/dependency block must retain native auto-recovery.
        conn.execute("UPDATE tasks SET status='blocked' WHERE id='editor-a'")
        conn.commit()
        native_kanban.recompute_ready(conn)
        expected = 'review' if destination == 'review' else 'ready'
        assert conn.execute("SELECT status FROM tasks WHERE id='editor-a'").fetchone()[0] == expected
    finally:
        conn.close()


def test_reasserting_legacy_block_adds_native_protection(editor, native_kanban):
    client, _ = editor
    assert client.patch('/api/tasks/editor-b', json={'status': 'blocked'}).status_code == 200
    conn = db.get_conn()
    try:
        native_kanban.recompute_ready(conn)
        assert conn.execute("SELECT status FROM tasks WHERE id='editor-b'").fetchone()[0] == 'blocked'
        assert client.patch('/api/tasks/editor-b', json={'status': 'blocked'}).status_code == 200
        assert conn.execute("SELECT COUNT(*) FROM task_events WHERE task_id='editor-b' "
                            "AND kind='blocked'").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM task_events WHERE task_id='editor-b' "
                            "AND kind='status_changed'").fetchone()[0] == 0
    finally:
        conn.close()


@pytest.mark.parametrize('before,after', [('ready','blocked'), ('blocked','ready')])
def test_block_marker_failure_rolls_back_status_and_audit(editor, before, after):
    import sqlite3
    client, _ = editor
    assert client.patch('/api/tasks/editor-a', json={'status': before}).status_code == 200
    conn = db.get_conn()
    count = conn.execute("SELECT COUNT(*) FROM task_events WHERE task_id='editor-a'").fetchone()[0]
    conn.execute("CREATE TRIGGER refuse_block_marker BEFORE INSERT ON task_events "
                 "WHEN NEW.task_id='editor-a' AND NEW.kind IN ('blocked','unblocked') "
                 "BEGIN SELECT RAISE(ABORT, 'marker refused'); END")
    conn.commit()
    conn.close()
    with pytest.raises(sqlite3.IntegrityError, match='marker refused'):
        sprints.set_task_status('editor-a', after)
    conn = db.get_conn()
    try:
        assert conn.execute("SELECT status FROM tasks WHERE id='editor-a'").fetchone()[0] == before
        assert conn.execute("SELECT COUNT(*) FROM task_events WHERE task_id='editor-a'").fetchone()[0] == count
    finally:
        conn.close()


def test_native_dependency_recovery_and_failure_limit_remain_intact(editor, native_kanban):
    client, _ = editor
    conn = db.get_conn()
    try:
        conn.execute("UPDATE tasks SET status='blocked',consecutive_failures=0 WHERE id='editor-a'")
        conn.execute("INSERT INTO task_links (parent_id,child_id) VALUES ('editor-outsider','editor-a')")
        conn.commit()
        native_kanban.recompute_ready(conn)
        assert conn.execute("SELECT status FROM tasks WHERE id='editor-a'").fetchone()[0] == 'blocked'
        conn.execute("UPDATE tasks SET status='done' WHERE id='editor-outsider'")
        conn.commit()
        native_kanban.recompute_ready(conn)
        assert conn.execute("SELECT status FROM tasks WHERE id='editor-a'").fetchone()[0] == 'ready'
        conn.execute("UPDATE tasks SET status='blocked',consecutive_failures=2,max_retries=2 WHERE id='editor-a'")
        conn.commit()
        native_kanban.recompute_ready(conn)
        assert conn.execute("SELECT status FROM tasks WHERE id='editor-a'").fetchone()[0] == 'blocked'
        conn.execute("UPDATE tasks SET consecutive_failures=1 WHERE id='editor-a'")
        conn.commit()
        native_kanban.recompute_ready(conn)
        row = conn.execute("SELECT status,consecutive_failures FROM tasks WHERE id='editor-a'").fetchone()
        assert tuple(row) == ('ready', 1)
    finally:
        conn.close()


def test_dashboard_review_block_preserves_native_resume_phase(editor, native_kanban):
    client, _ = editor
    for status in ('review', 'blocked'):
        assert client.patch('/api/tasks/editor-a', json={'status': status}).status_code == 200
    conn = db.get_conn()
    try:
        assert native_kanban.unblock_task(conn, 'editor-a')
        assert conn.execute("SELECT status FROM tasks WHERE id='editor-a'").fetchone()[0] == 'review'
    finally:
        conn.close()
