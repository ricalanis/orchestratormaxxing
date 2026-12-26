"""Integration API (/api/v1) contract: stable topics, canonical tasks, sync cursor,
safe edits, conversation links. Real rows on an isolated DB copy."""
import json
import os
import shutil
import tempfile
import time

import pytest
from fastapi.testclient import TestClient

with tempfile.TemporaryDirectory(prefix='integration-bootstrap-backups-') as backup_dir:
    _prior_backup_dir = os.environ.get('HERMES_BACKUP_DIR')
    os.environ['HERMES_BACKUP_DIR'] = backup_dir
    try:
        from dashboard import api, db, sprints
        from dashboard.migrations import m37_task_integration as m37
    finally:
        if _prior_backup_dir is None:
            os.environ.pop('HERMES_BACKUP_DIR', None)
        else:
            os.environ['HERMES_BACKUP_DIR'] = _prior_backup_dir


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / "integration.db"
    shutil.copy(db.KANBAN_DB, path)
    monkeypatch.setattr(db, "KANBAN_DB", path)
    monkeypatch.setattr(sprints, "KANBAN_DB", path)
    conn = db.get_conn()
    conn.execute('DELETE FROM dashboard_focused_tasks')
    conn.execute('DELETE FROM dashboard_task_focus_time')
    conn.execute('UPDATE dashboard_focus_state SET revision=0 WHERE id=1')
    conn.execute("UPDATE sprints SET status='planning' WHERE status='active'")
    now = int(time.time())
    conn.execute("INSERT INTO sprints (id,name,status,start_date,end_date,created_at) "
                 "VALUES ('int-cycle','Integration week','active',?,?,?)", (now - 60, now + 86400, now))
    for task_id, status in [("int-a", "ready"), ("int-b", "in_progress"), ("int-c", "ready")]:
        conn.execute("INSERT INTO tasks (id,title,body,status,assignee,created_by,created_at,sprint_id) "
                     "VALUES (?,?,?,?,'ricardo','test',?,'int-cycle')",
                     (task_id, task_id, f"Body of {task_id}\n\n## Acceptance\nIt works.\n", status, now))
    conn.commit()
    conn.close()
    with TestClient(api.app) as c:
        yield c


def _sql(statement, params=()):
    """A write from outside the dashboard, as native Hermes makes it."""
    conn = db.get_conn()
    try:
        conn.execute(statement, params)
        conn.commit()
    finally:
        conn.close()


def _topic(client, name, key=None):
    response = client.post('/api/v1/topics', json={'name': name}, headers={'Idempotency-Key': key or name})
    assert response.status_code == 201, response.text
    return response.json()


def _patch(client, task_id, body, revision=None, key=None):
    if revision is None:
        revision = client.get(f'/api/v1/tasks/{task_id}').json()['revision']
    headers = {'If-Match': str(revision)}
    if key:
        headers['Idempotency-Key'] = key
    return client.patch(f'/api/v1/tasks/{task_id}', json=body, headers=headers)


def test_folder_catalog_pages_across_sprints_without_changing_membership(client):
    for task_id, sprint_id, status in [('catalog-a', 'int-cycle', 'ready'),
                                       ('catalog-b', None, 'blocked'),
                                       ('catalog-c', None, 'done'),
                                       ('catalog-d', None, 'archived')]:
        _sql('INSERT INTO tasks (id,title,status,created_by,created_at,sprint_id) '
             'VALUES (?,?,?,?,?,?)', (task_id, task_id, status, 'test', 1, sprint_id))
    before = client.get('/api/v1/sync/snapshot').json()['cursor']
    first = client.get('/api/v1/task-catalog', params={'q': 'catalog-', 'limit': 2})
    assert first.status_code == 200, first.text
    first = first.json()
    assert [t['task_id'] for t in first['tasks']] == ['catalog-a', 'catalog-b']
    assert first['total'] == 3 and first['next_cursor']
    assert all('description' not in t for t in first['tasks'])
    second = client.get('/api/v1/task-catalog', params={
        'q': 'catalog-', 'limit': 2, 'cursor': first['next_cursor']}).json()
    assert [t['task_id'] for t in second['tasks']] == ['catalog-c']
    assert second['next_cursor'] is None
    assert client.get('/api/v1/sync/snapshot').json()['cursor'] == before
    conn = db.get_conn()
    assert dict(conn.execute("SELECT id,sprint_id FROM tasks WHERE id LIKE 'catalog-%'")) == {
        'catalog-a': 'int-cycle', 'catalog-b': None, 'catalog-c': None, 'catalog-d': None}
    conn.close()


def test_folder_catalog_handles_topic_other_and_stale_cursors(client):
    topic = _topic(client, 'Catalog topic')['topic_id']
    _patch(client, 'int-a', {'topic_id': topic})
    first = client.get('/api/v1/task-catalog', params={'q': 'int-', 'limit': 1}).json()
    assert client.get('/api/v1/task-catalog', params={
        'topic_id': topic, 'cursor': first['next_cursor']}).status_code == 400
    assert client.get('/api/v1/task-catalog', params={'cursor': 'broken'}).status_code == 400
    assert client.get('/api/v1/task-catalog', params={'limit': 101}).status_code == 422
    assert client.get('/api/v1/task-catalog', params={'limit': 0}).status_code == 422
    _patch(client, 'int-b', {'title': 'Updated task'})
    assert client.get('/api/v1/task-catalog', params={
        'q': 'int-', 'limit': 1, 'cursor': first['next_cursor']}).status_code == 409
    topical = client.get('/api/v1/task-catalog', params={'topic_id': topic}).json()
    assert [t['task_id'] for t in topical['tasks']] == ['int-a']
    client.delete(f'/api/v1/topics/{topic}', headers={
        'If-Match': str(client.get(f'/api/v1/topics/{topic}').json()['revision'])})
    other = client.get('/api/v1/task-catalog', params={'other': True, 'q': 'int-a'}).json()
    assert [t['task_id'] for t in other['tasks']] == ['int-a']


def test_current_focus_keeps_multiple_tasks_and_removes_only_the_selected_one(client):
    assert client.get('/api/v1/current-focus').json() == {'tasks': [], 'revision': 0}
    first = client.put('/api/v1/current-focus', json={
        'task_id': 'int-a', 'focused': True, 'revision': 0})
    assert first.status_code == 200, first.text
    assert first.json() == {'tasks': [{'task_id': 'int-a', 'title': 'int-a'}], 'revision': 1}
    assert client.put('/api/v1/current-focus', json={
        'task_id': 'int-b', 'focused': True, 'revision': 0}).status_code == 409
    second = client.put('/api/v1/current-focus', json={
        'task_id': 'int-b', 'focused': True, 'revision': 1})
    assert [task['task_id'] for task in second.json()['tasks']] == ['int-a', 'int-b']
    assert client.put('/api/v1/current-focus', json={
        'task_id': 'missing', 'focused': True, 'revision': 2}).status_code == 404
    removed = client.put('/api/v1/current-focus', json={
        'task_id': 'int-a', 'focused': False, 'revision': 2})
    assert removed.json() == {'tasks': [{'task_id': 'int-b', 'title': 'int-b'}], 'revision': 3}
    repeated = client.put('/api/v1/current-focus', json={
        'task_id': 'int-b', 'focused': True, 'revision': 3})
    assert repeated.json() == removed.json()
    cleared = client.put('/api/v1/current-focus', json={
        'task_id': None, 'focused': False, 'revision': 3})
    assert cleared.json() == {'tasks': [], 'revision': 4}


def test_current_focus_syncs_without_task_changes_and_survives_sprint_move(client):
    before = client.get('/api/v1/sync/snapshot').json()
    client.put('/api/v1/current-focus', json={'task_id': 'int-a', 'focused': True, 'revision': 0})
    delta = client.get('/api/v1/sync/changes', params={'cursor': before['cursor']}).json()
    changed = next(c['record'] for c in delta['changes'] if c['id'] == 'int-a')
    assert changed['native_status'] == 'in_progress'
    assert delta['current_focus']['tasks'][0]['task_id'] == 'int-a'
    _sql("UPDATE tasks SET sprint_id=NULL WHERE id='int-a'")
    snapshot = client.get('/api/v1/sync/snapshot').json()
    assert 'int-a' not in [task['task_id'] for task in snapshot['tasks']]
    assert snapshot['current_focus']['tasks'][0]['task_id'] == 'int-a'
    assert client.get('/api/sprint-editor').json()['current_focus']['tasks'][0]['task_id'] == 'int-a'


@pytest.mark.parametrize('mutation', [
    "UPDATE tasks SET archived_at=1 WHERE id='int-a'",
    "UPDATE tasks SET status='archived' WHERE id='int-a'",
    "DELETE FROM tasks WHERE id='int-a'",
])
def test_current_focus_keeps_other_tasks_when_one_is_archived_or_deleted(client, mutation):
    client.put('/api/v1/current-focus', json={'task_id': 'int-a', 'focused': True, 'revision': 0})
    client.put('/api/v1/current-focus', json={'task_id': 'int-b', 'focused': True, 'revision': 1})
    _sql(mutation)
    assert client.get('/api/v1/current-focus').json() == {
        'tasks': [{'task_id': 'int-b', 'title': 'int-b'}], 'revision': 3}


def test_current_focus_remains_available_without_an_active_sprint(client):
    client.put('/api/v1/current-focus', json={'task_id': 'int-a', 'focused': True, 'revision': 0})
    _sql("UPDATE sprints SET status='completed' WHERE id='int-cycle'")
    assert client.get('/api/sprint-editor').json()['current_focus']['tasks'][0]['task_id'] == 'int-a'
    assert client.put('/api/v1/current-focus', json={
        'task_id': None, 'focused': False, 'revision': 1}).status_code == 200


def test_current_focus_rejects_archived_tasks_and_requires_auth(client, monkeypatch):
    _sql("UPDATE tasks SET archived_at=1 WHERE id='int-b'")
    assert client.put('/api/v1/current-focus', json={
        'task_id': 'int-b', 'focused': True, 'revision': 0}).status_code == 409
    monkeypatch.delenv('TESTING', raising=False)
    monkeypatch.setattr(api, '_DASH_TOKEN', 'test-focus-token')
    assert client.put('/api/v1/current-focus', json={
        'task_id': 'int-a', 'focused': True, 'revision': 0}).status_code == 401


@pytest.fixture
def focus_clock(monkeypatch):
    clock = [100]
    original = db.get_conn

    def connection():
        conn = original()
        conn.create_function('strftime', 2, lambda _format, _value: str(clock[0]))
        return conn

    monkeypatch.setattr(db, 'get_conn', connection)
    return clock


def _focus_timing(client):
    response = client.get('/api/sprint-editor/focus-time')
    assert response.status_code == 200, response.text
    return response.json()['focus_timing']['tasks']


def test_focus_time_accumulates_pauses_and_resumes_across_connections(client, focus_clock):
    client.put('/api/v1/current-focus', json={'task_id': 'int-a', 'focused': True, 'revision': 0})
    focus_clock[0] = 130
    assert _focus_timing(client)['int-a'] == {'elapsed_seconds': 30, 'running': True}
    client.put('/api/v1/current-focus', json={'task_id': 'int-a', 'focused': False, 'revision': 1})
    focus_clock[0] = 200
    assert _focus_timing(client)['int-a'] == {'elapsed_seconds': 30, 'running': False}
    client.put('/api/v1/current-focus', json={'task_id': 'int-a', 'focused': True, 'revision': 2})
    focus_clock[0] = 215
    assert _focus_timing(client)['int-a'] == {'elapsed_seconds': 45, 'running': True}
    outline = client.get('/api/sprint-editor').json()
    assert outline['focus_timing']['tasks']['int-a']['elapsed_seconds'] == 45
    assert 'focus_timing' not in client.get('/api/v1/sync/snapshot').json()
    assert 'focus_timing' not in client.get('/api/v1/current-focus').json()


def test_focus_time_tracks_multiple_tasks_and_clear_all_atomically(client, focus_clock):
    client.put('/api/v1/current-focus', json={'task_id': 'int-a', 'focused': True, 'revision': 0})
    focus_clock[0] = 110
    client.put('/api/v1/current-focus', json={'task_id': 'int-b', 'focused': True, 'revision': 1})
    client.put('/api/v1/current-focus', json={'task_id': 'int-a', 'focused': True, 'revision': 2})
    assert client.put('/api/v1/current-focus', json={
        'task_id': 'int-c', 'focused': True, 'revision': 0}).status_code == 409
    focus_clock[0] = 130
    client.put('/api/v1/current-focus', json={'task_id': None, 'focused': False, 'revision': 2})
    focus_clock[0] = 160
    timing = _focus_timing(client)
    assert timing['int-a'] == {'elapsed_seconds': 30, 'running': False}
    assert timing['int-b'] == {'elapsed_seconds': 20, 'running': False}
    assert 'int-c' not in timing


@pytest.mark.parametrize('mutation,kept', [
    ("UPDATE tasks SET archived_at=1 WHERE id='int-a'", True),
    ("DELETE FROM tasks WHERE id='int-a'", False),
])
def test_focus_time_stops_on_archive_and_cleans_up_deleted_tasks(client, focus_clock, mutation, kept):
    client.put('/api/v1/current-focus', json={'task_id': 'int-a', 'focused': True, 'revision': 0})
    focus_clock[0] = 125
    _sql(mutation)
    conn = db.get_conn()
    row = conn.execute('SELECT accumulated_seconds,started_at FROM dashboard_task_focus_time WHERE task_id=?',
                       ('int-a',)).fetchone()
    conn.close()
    assert (tuple(row) if row else None) == ((25, None) if kept else None)


def test_focus_time_migration_preserves_existing_focus_without_inventing_history():
    import sqlite3
    from dashboard.migrations.m39_focus_time import m39_focus_time
    conn = sqlite3.connect(':memory:')
    conn.create_function('strftime', 2, lambda _format, _value: '500')
    conn.executescript("CREATE TABLE tasks(id TEXT PRIMARY KEY);"
                       "CREATE TABLE dashboard_focused_tasks(task_id TEXT PRIMARY KEY);"
                       "INSERT INTO tasks VALUES('already-focused');"
                       "INSERT INTO dashboard_focused_tasks VALUES('already-focused');")
    m39_focus_time(conn)
    assert conn.execute('SELECT * FROM dashboard_focused_tasks').fetchall() == [('already-focused',)]
    assert conn.execute('SELECT accumulated_seconds,started_at FROM dashboard_task_focus_time').fetchone() == (0, 500)
    conn.execute('UPDATE dashboard_task_focus_time SET accumulated_seconds=10')
    m39_focus_time(conn)
    assert conn.execute('SELECT accumulated_seconds,started_at FROM dashboard_task_focus_time').fetchone() == (10, 500)
    conn.close()


def test_topic_identity_survives_rename_archive_and_sprint_roll(client):
    topic = _topic(client, 'Quality')
    assert _patch(client, 'int-a', {'topic_id': topic['topic_id']}).status_code == 200
    renamed = client.patch(f"/api/v1/topics/{topic['topic_id']}", json={'name': 'Data quality'},
                           headers={'If-Match': str(topic['revision'])}).json()
    assert renamed['topic_id'] == topic['topic_id'] and renamed['revision'] == topic['revision'] + 1
    archived = client.delete(f"/api/v1/topics/{topic['topic_id']}", headers={'If-Match': str(renamed['revision'])})
    assert archived.json()['archived'] is True
    assert client.get('/api/v1/tasks/int-a').json()['topic_id'] == topic['topic_id']
    assert topic['topic_id'] not in [g['id'] for g in client.get('/api/sprint-editor').json()['groups']]
    restored = client.patch(f"/api/v1/topics/{topic['topic_id']}", json={'archived': False},
                            headers={'If-Match': str(archived.json()['revision'])}).json()
    assert restored['archived'] is False
    now = int(time.time())
    _sql("UPDATE sprints SET status='completed' WHERE id='int-cycle'")
    _sql("INSERT INTO sprints (id,name,status,start_date,end_date,created_at) VALUES "
         "('int-next','Next week','active',?,?,?)", (now - 30, now + 86400, now))
    _sql("UPDATE tasks SET sprint_id='int-next' WHERE id='int-a'")
    task = client.get('/api/v1/tasks/int-a').json()
    assert task['sprint_id'] == 'int-next' and task['topic_id'] == topic['topic_id']
    groups = client.get('/api/sprint-editor').json()['groups']
    assert {'id': topic['topic_id'], 'name': 'Data quality', 'task_ids': ['int-a']} in groups


def test_topic_create_needs_a_key_and_replays_it(client):
    assert client.post('/api/v1/topics', json={'name': 'X'}).status_code == 428
    first = _topic(client, 'Once', key='k-1')
    again = client.post('/api/v1/topics', json={'name': 'Once'}, headers={'Idempotency-Key': 'k-1'})
    assert again.status_code == 201 and again.json() == first
    names = [t['name'] for t in client.get('/api/v1/topics').json()['topics']]
    assert names.count('Once') == 1
    assert client.post('/api/v1/topics', json={'name': 'Other'},
                       headers={'Idempotency-Key': 'k-1'}).status_code == 409
    assert first['topic_id'] in [g['id'] for g in client.get('/api/sprint-editor').json()['groups']]


def test_task_record_shape_and_honest_status(client):
    task = client.get('/api/v1/tasks/int-b').json()
    for key in ('task_id', 'topic_id', 'sprint_id', 'title', 'description', 'status', 'priority', 'owner',
                'acceptance_criteria', 'due_date', 'dependencies', 'blocker_reason', 'created_at',
                'updated_at', 'revision', 'execution', 'acceptance', 'workspace', 'conversation_links'):
        assert key in task
    assert task['acceptance_criteria'] == 'It works.'
    assert task['status'] == 'in_progress' and task['execution']['state'] == 'idle'
    _sql("UPDATE tasks SET status='done', reviewed_at=NULL WHERE id='int-c'")
    record = client.get('/api/v1/tasks/int-c').json()
    assert (record['status'], record['native_status'], record['acceptance']['accepted']) == ('review', 'done', False)
    now = int(time.time())
    _sql("UPDATE tasks SET reviewed_at=? WHERE id='int-c'", (now,))
    _sql("INSERT INTO task_events (task_id,kind,payload,created_at) VALUES ('int-c','auto_accepted',?,?)",
         (json.dumps({'agent': 'w', 'via': 'loop'}), now))
    assert client.get('/api/v1/tasks/int-c').json()['acceptance'] == {'accepted': True, 'reviewed_at': now, 'by': 'auto'}
    _sql("INSERT INTO task_links (parent_id,child_id) VALUES ('int-a','int-b')")
    assert client.get('/api/v1/tasks/int-b').json()['dependencies'] == [{'task_id': 'int-a', 'status': 'ready'}]


def test_patch_requires_current_revision(client):
    assert client.patch('/api/v1/tasks/int-a', json={'title': 'x'}).status_code == 428
    revision = client.get('/api/v1/tasks/int-a').json()['revision']
    ok = _patch(client, 'int-a', {'title': 'New title', 'priority': 3}, revision)
    assert ok.status_code == 200 and ok.json()['revision'] > revision
    stale = _patch(client, 'int-a', {'title': 'Lost update'}, revision)
    assert stale.status_code == 412
    assert stale.json()['detail']['current']['title'] == 'New title'
    assert client.get('/api/v1/tasks/int-a').json()['title'] == 'New title'


def test_native_write_conflicts_with_a_stale_edit(client):
    revision = client.get('/api/v1/tasks/int-a').json()['revision']
    _sql("UPDATE tasks SET status='blocked' WHERE id='int-a'")
    assert _patch(client, 'int-a', {'title': 'x'}, revision).status_code == 412


def test_patch_cannot_mark_done_and_rolls_back_on_error(client):
    assert _patch(client, 'int-a', {'status': 'done'}).status_code == 422
    before = client.get('/api/v1/tasks/int-a').json()
    bad = _patch(client, 'int-a', {'title': 'Half', 'due_date': '2026-02-30'}, before['revision'])
    assert bad.status_code == 422
    after = client.get('/api/v1/tasks/int-a').json()
    assert after['title'] == before['title'] and after['revision'] == before['revision']


def test_patch_replay_returns_the_first_response(client):
    revision = client.get('/api/v1/tasks/int-a').json()['revision']
    first = _patch(client, 'int-a', {'status': 'blocked'}, revision, key='p-1')
    again = _patch(client, 'int-a', {'status': 'blocked'}, revision, key='p-1')
    assert first.status_code == again.status_code == 200 and first.json() == again.json()


def test_archived_topic_rejects_new_members(client):
    topic = _topic(client, 'Old')
    client.delete(f"/api/v1/topics/{topic['topic_id']}", headers={'If-Match': str(topic['revision'])})
    assert _patch(client, 'int-a', {'topic_id': topic['topic_id']}).status_code == 422


def test_snapshot_cursor_is_consistent_and_native_writes_advance_it(client):
    snap = client.get('/api/v1/sync/snapshot').json()
    assert snap['active_sprint']['id'] == 'int-cycle'
    assert {t['task_id'] for t in snap['tasks']} == {'int-a', 'int-b', 'int-c'}
    assert client.get('/api/v1/sync/changes', params={'cursor': snap['cursor']}).json()['changes'] == []
    revision = next(t['revision'] for t in snap['tasks'] if t['task_id'] == 'int-b')
    _sql("UPDATE tasks SET title='Renamed by native Hermes' WHERE id='int-b'")
    delta = client.get('/api/v1/sync/changes', params={'cursor': snap['cursor']}).json()
    [change] = [c for c in delta['changes'] if c['entity'] == 'task']
    assert change['id'] == 'int-b' and change['record']['title'] == 'Renamed by native Hermes'
    assert change['record']['revision'] > revision
    _sql("UPDATE tasks SET last_heartbeat_at=? WHERE id='int-b'", (int(time.time()),))
    beat = client.get('/api/v1/sync/changes', params={'cursor': delta['cursor']}).json()
    assert beat['cursor'] != delta['cursor']
    assert beat['changes'][0]['record']['revision'] == change['record']['revision']


def test_moves_archives_and_deletions_reach_the_feed(client):
    cursor = client.get('/api/v1/sync/snapshot').json()['cursor']
    topic = _topic(client, 'Feed')
    _patch(client, 'int-a', {'topic_id': topic['topic_id']})
    client.delete(f"/api/v1/topics/{topic['topic_id']}", headers={'If-Match': str(topic['revision'])})
    _sql("DELETE FROM tasks WHERE id='int-c'")
    changes = {(c['entity'], c['id']): c for c in
               client.get('/api/v1/sync/changes', params={'cursor': cursor}).json()['changes']}
    assert changes[('task', 'int-a')]['record']['topic_id'] == topic['topic_id']
    assert changes[('topic', topic['topic_id'])]['record']['archived'] is True
    assert changes[('task', 'int-c')] | {'seq': 0} == {'entity': 'task', 'id': 'int-c', 'seq': 0,
                                                       'op': 'delete', 'record': None}
    assert changes[('outline', 'int-cycle')]['op'] == 'upsert'


def test_lost_tracking_is_repaired_under_a_new_epoch(client):
    cursor = client.get('/api/v1/sync/snapshot').json()['cursor']
    _sql("DROP TRIGGER dti_task_update")
    assert client.get('/api/v1/sync/changes', params={'cursor': cursor}).status_code == 410
    conn = db.get_conn()
    try:
        assert m37.missing_triggers(conn) == []
    finally:
        conn.close()
    fresh = client.get('/api/v1/sync/snapshot').json()['cursor']
    assert fresh.split('.')[0] != cursor.split('.')[0]


def test_conversation_links_keep_exactly_one_primary(client):
    url = '/api/v1/tasks/int-a/conversation-links'
    first = client.put(url, json={'environment_id': 'env', 'thread_id': 't1', 'role': 'build'}).json()['link']
    second = client.put(url, json={'environment_id': 'env', 'thread_id': 't2', 'role': 'review'}).json()['link']
    assert first['primary'] and not second['primary']
    again = client.put(url, json={'environment_id': 'env', 'thread_id': 't1', 'role': 'build'}).json()['link']
    assert again['link_id'] == first['link_id']
    moved = client.put(url, json={'environment_id': 'env', 'thread_id': 't2', 'primary': True}).json()['link']
    assert moved['primary']
    links = client.get(url).json()['links']
    assert [l['primary'] for l in links] == [True, False] and links[0]['link_id'] == second['link_id']
    assert client.delete(f"{url}/{second['link_id']}").json()['deleted'] is True
    assert client.get(url).json()['links'][0] | {} == {**first, 'primary': True}
    assert client.delete(f"{url}/{second['link_id']}").json()['deleted'] is False
    task = client.get('/api/v1/tasks/int-a').json()
    assert task['conversation_links'][0]['thread_id'] == 't1' and task['revision'] > 0


BROWSER_TOPIC = 'topic:0b6d2f3e-7c1a-4f2e-8a9b-3c4d5e6f7a8b'


def test_browser_save_feeds_global_topics_and_v1_edits_stale_it(client):
    data = client.get('/api/sprint-editor').json()
    groups = [{'id': BROWSER_TOPIC, 'name': 'From browser', 'task_ids': ['int-a', 'int-b', 'int-c']}]
    saved = client.put('/api/sprint-editor/layout', json={'sprint_id': 'int-cycle', 'revision': data['revision'],
                                                          'groups': groups})
    assert saved.status_code == 200, saved.text
    topic = client.get('/api/v1/topics/' + BROWSER_TOPIC).json()
    assert topic['name'] == 'From browser'
    assert client.get('/api/v1/tasks/int-b').json()['topic_id'] == BROWSER_TOPIC
    client.patch('/api/v1/topics/' + BROWSER_TOPIC, json={'name': 'Renamed'}, headers={'If-Match': str(topic['revision'])})
    stale = client.put('/api/sprint-editor/layout', json={'sprint_id': 'int-cycle',
                                                          'revision': saved.json()['revision'], 'groups': groups})
    assert stale.status_code == 409
    assert client.get('/api/sprint-editor').json()['groups'][0]['name'] == 'Renamed'


def test_migration_lifts_saved_layout_topics(client):
    now = int(time.time())
    layout = [{'id': 'topic-legacy', 'name': 'Legacy', 'task_ids': ['int-c', 'gone-task']},
              {'id': 'project:other', 'name': 'Other work', 'task_ids': ['int-a', 'int-b']}]
    conn = db.get_conn()
    try:
        conn.execute("INSERT INTO sprint_editor_layouts (sprint_id,layout_json,revision,updated_at) "
                     "VALUES ('int-cycle',?,1,?) ON CONFLICT(sprint_id) DO UPDATE SET layout_json=excluded.layout_json",
                     (json.dumps(layout), now))
        m37._backfill_topics(conn)
        m37._backfill_topics(conn)
        conn.commit()
    finally:
        conn.close()
    assert client.get('/api/v1/topics/topic-legacy').json()['name'] == 'Legacy'
    assert client.get('/api/v1/tasks/int-c').json()['topic_id'] == 'topic-legacy'
    assert client.get('/api/v1/tasks/int-a').json()['topic_id'] is None
    assert not any(t['topic_id'].startswith('project:') for t in client.get('/api/v1/topics').json()['topics'])


def test_v1_writes_inherit_bearer_auth(client, monkeypatch):
    monkeypatch.delenv('TESTING', raising=False)
    monkeypatch.setattr(api, '_DASH_TOKEN', 'isolated-integration-token')
    assert client.post('/api/v1/topics', json={'name': 'X'}, headers={'Idempotency-Key': 'a'}).status_code == 401
    assert client.post('/api/v1/topics', json={'name': 'X'}, headers={
        'Idempotency-Key': 'a', 'Authorization': 'Bearer isolated-integration-token'}).status_code == 201


@pytest.mark.parametrize('topic_id', ['topic-made-up', 'topic:not-a-uuid', 'anything'])
def test_layout_save_cannot_invent_topic_ids(client, topic_id):
    data = client.get('/api/sprint-editor').json()
    groups = [{'id': topic_id, 'name': 'Sneaky', 'task_ids': ['int-a', 'int-b', 'int-c']}]
    response = client.put('/api/sprint-editor/layout', json={'sprint_id': 'int-cycle', 'revision': data['revision'],
                                                             'groups': groups})
    assert response.status_code == 422
    assert client.get(f'/api/v1/topics/{topic_id}').status_code == 404


def test_unknown_topic_in_task_patch_is_a_clean_404(client):
    before = client.get('/api/v1/tasks/int-a').json()
    response = _patch(client, 'int-a', {'topic_id': 'topic:missing', 'title': 'Not written'}, before['revision'])
    assert response.status_code == 404 and 'topic:missing' in response.json()['detail']
    assert client.get('/api/v1/tasks/int-a').json() == before


@pytest.fixture
def mcp(client, monkeypatch):
    """mcp_server's topic tools wired to the test dashboard instead of curl."""
    import mcp_server

    def dash(method, path, body=None, timeout=30, headers=None):
        response = client.request(method, path, json=body, headers=headers or {})
        data = response.json() if response.content else {}
        if response.status_code >= 300:
            detail = data.get('detail') if isinstance(data, dict) else None
            return json.dumps({'error': detail or f'HTTP {response.status_code}', 'status': response.status_code})
        return json.dumps(data)

    monkeypatch.setattr(mcp_server, '_dash', dash)
    return mcp_server


def test_mcp_current_focus_uses_shared_state_and_operator_scope(mcp, client):
    assert 'set_current_focus' in mcp.PRIVILEGED_TOOLS
    assert 'get_current_focus' not in mcp.PRIVILEGED_TOOLS
    assert json.loads(mcp.tool_get_current_focus({}))['tasks'] == []
    result = json.loads(mcp.tool_set_current_focus({'task_id': 'int-a', 'focused': True, 'revision': 0}))
    assert result['tasks'][0]['task_id'] == 'int-a'
    assert client.get('/api/v1/sync/snapshot').json()['current_focus'] == result


def test_mcp_topic_tools_organize_a_sprint(mcp):
    created = json.loads(mcp.tool_create_topic({'name': 'ESI - Maintenance', 'position': 0}))
    assert created['topic_id'].startswith('topic:')
    again = json.loads(mcp.tool_create_topic({'name': 'ESI - Maintenance'}))
    assert again['existing'] is True and again['topic_id'] == created['topic_id']
    moved = json.loads(mcp.tool_set_task_topic({'task_ids': ['int-a', 'int-b', 'nope'],
                                                'topic_id': created['topic_id']}))
    assert (moved['updated'], moved['failed']) == (2, 1) and moved['results']['nope']['status'] == 404
    renamed = json.loads(mcp.tool_update_topic({'topic_id': created['topic_id'], 'name': 'ESI Maintenance'}))
    assert renamed['name'] == 'ESI Maintenance'
    listed = json.loads(mcp.tool_list_topics({}))['topics']
    assert [t['name'] for t in listed if t['topic_id'] == created['topic_id']] == ['ESI Maintenance']
    cleared = json.loads(mcp.tool_set_task_topic({'task_ids': ['int-b'], 'topic_id': None}))
    assert cleared['results']['int-b']['topic_id'] is None
    archived = json.loads(mcp.tool_update_topic({'topic_id': created['topic_id'], 'archived': True}))
    assert archived['archived'] is True
    assert json.loads(mcp.tool_list_topics({})) == {'topics': [t for t in listed if t['topic_id'] != created['topic_id']]}
    assert json.loads(mcp.tool_update_topic({'topic_id': 'topic:none', 'name': 'x'}))['status'] == 404


def test_mcp_topic_tools_registration_and_scope(mcp):
    names = {tool['name'] for tool in mcp.TOOLS}
    for name in ('list_topics', 'create_topic', 'update_topic', 'set_task_topic'):
        assert name in names and name in mcp.TOOL_HANDLERS
    saved = mcp.ACTIVE_SCOPE
    try:
        mcp.ACTIVE_SCOPE = 'default'
        assert mcp._scope_allows('list_topics')
        assert not any(mcp._scope_allows(n) for n in ('create_topic', 'update_topic', 'set_task_topic'))
        mcp.ACTIVE_SCOPE = 'privileged'
        assert all(mcp._scope_allows(n) for n in ('create_topic', 'update_topic', 'set_task_topic'))
    finally:
        mcp.ACTIVE_SCOPE = saved


def test_dash_sends_extra_headers(monkeypatch):
    import subprocess
    import mcp_server
    seen = {}

    def run(cmd, **kwargs):
        seen['cmd'] = cmd
        return subprocess.CompletedProcess(cmd, 0, stdout='{}\n200', stderr='')

    monkeypatch.setattr(mcp_server.subprocess, 'run', run)
    mcp_server._dash('PATCH', '/api/v1/tasks/x', {'topic_id': None}, headers={'If-Match': '3'})
    assert 'If-Match: 3' in seen['cmd']
