"""E1 wire parity with custom/main hermesCache.ts and HermesService.contract.test.ts."""
import pytest

from test_task_integration import client, _patch, _sql


def test_t3_task_record_fields(client):
    _sql("UPDATE tasks SET workspace_kind='repo',workspace_path='/tmp/e1',branch_name='e1' WHERE id='int-a'")
    record = client.get('/api/v1/tasks/int-a').json()
    fields = {
        'task_id', 'title', 'description', 'status', 'native_status', 'priority', 'starred',
        'execution', 'acceptance', 'archived', 'revision', 'topic_id', 'sprint_id', 'assignee',
        'acceptance_criteria', 'due_date', 'blocker_reason', 'workspace', 'conversation_links',
    }
    assert fields <= record.keys()
    assert {'state'} <= record['execution'].keys()
    assert {'accepted', 'by'} <= record['acceptance'].keys()
    assert {'path', 'branch'} <= record['workspace'].keys()


def test_starred_strict_replay_snapshot_changes_outline(client):
    before = client.get('/api/v1/sync/snapshot').json()
    for bad in (1, 'true', None):
        assert _patch(client, 'int-a', {'starred': bad}).status_code == 422
    response = _patch(client, 'int-a', {'starred': True}, key='star')
    assert response.status_code == 200 and response.json()['starred'] is True
    assert _patch(client, 'int-a', {'starred': True}, revision=0, key='star').json() == response.json()
    snap = client.get('/api/v1/sync/snapshot').json()
    assert next(t for t in snap['tasks'] if t['task_id'] == 'int-a')['starred'] is True
    changes = client.get('/api/v1/sync/changes', params={'cursor': before['cursor']}).json()['changes']
    assert next(c['record'] for c in changes if c['id'] == 'int-a')['starred'] is True
    outline = client.get('/api/v1/outline').json()
    assert next(t for t in outline['horizons']['week'] if t['id'] == 'int-a')['starred'] is True
    assert all('repo_path' in p and (p['repo_path'] is None or isinstance(p['repo_path'], str))
               for p in outline['projects'])
    assert _patch(client, 'int-a', {'starred': False}).json()['starred'] is False


def test_focus_status_transaction(client):
    focus = client.put('/api/v1/current-focus', json={'task_id': 'int-a', 'focused': True, 'revision': 0})
    assert focus.status_code == 200
    first = client.get('/api/v1/tasks/int-a').json()
    assert first['native_status'] == 'in_progress'
    body = {'task_id': 'int-a', 'focused': True, 'revision': focus.json()['revision']}
    again = client.put('/api/v1/current-focus', json=body)
    assert again.json() == focus.json()
    assert client.get('/api/v1/tasks/int-a').json() == first
    body['focused'] = False
    assert client.put('/api/v1/current-focus', json=body).status_code == 200
    assert client.get('/api/v1/tasks/int-a').json()['native_status'] == 'in_progress'
    body.update(task_id='int-c', focused=True, revision=0)
    assert client.put('/api/v1/current-focus', json=body).status_code == 409
    assert client.get('/api/v1/tasks/int-c').json()['native_status'] == 'ready'


def _link(client, task='int-b', role='active'):
    response = client.put(f'/api/v1/tasks/{task}/conversation-links', json={
        'environment_id': 'test-env', 'thread_id': 'test-thread', 'role': role})
    assert response.status_code == 200


@pytest.mark.parametrize('role', ['active', 'active_source', None])
def test_complete_success_replay_and_preconditions(client, role):
    _link(client, role=role)
    url = '/api/v1/tasks/int-b/complete'
    body = {'environment_id': 'test-env', 'thread_id': 'test-thread'}
    revision = client.get('/api/v1/tasks/int-b').json()['revision']
    assert client.post(url, json=body).status_code == 428
    assert client.post(url, json=body, headers={'If-Match': str(revision - 1)}).status_code == 412
    headers = {'If-Match': str(revision), 'Idempotency-Key': 'complete'}
    result = client.post(url, json=body, headers=headers)
    assert result.status_code == 200 and result.json()['native_status'] == 'done'
    assert client.post(url, json=body, headers=headers).json() == result.json()
    headers['If-Match'] = str(result.json()['revision'])
    headers.pop('Idempotency-Key')
    assert client.post(url, json=body, headers=headers).status_code == 409


@pytest.mark.parametrize('case', ['ready', 'archived', 'unlinked', 'wrong', 'ambiguous', 'inactive'])
def test_complete_conflicts(client, case):
    _link(client, role='history' if case == 'inactive' else 'active')
    if case in ('wrong', 'ambiguous'):
        _link(client, task='int-a')
    if case == 'wrong':
        _sql("DELETE FROM dashboard_task_links WHERE task_id='int-b'")
    if case == 'unlinked':
        _sql("DELETE FROM dashboard_task_links WHERE task_id='int-b'")
    if case == 'ready':
        _sql("UPDATE tasks SET status='ready' WHERE id='int-b'")
    if case == 'archived':
        _sql("UPDATE tasks SET archived_at=1 WHERE id='int-b'")
    before = client.get('/api/v1/tasks/int-b').json()
    result = client.post('/api/v1/tasks/int-b/complete', json={
        'environment_id': 'test-env', 'thread_id': 'test-thread'},
        headers={'If-Match': str(before['revision'])})
    assert result.status_code == 409
    assert client.get('/api/v1/tasks/int-b').json() == before
