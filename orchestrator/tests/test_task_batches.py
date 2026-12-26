"""Batch API on fixture databases, never a deployed dashboard."""
import json

import pytest
from test_outline_capture import creation_client
from test_task_proposals import client, tokens, auth, integration_client
from dashboard import db
from dashboard.outline import bridge


def item(title='Batch task', **extra):
    return {'title': title, 'horizon': 'week', 'project_id': 'capture-project', **extra}


def send(client, tasks, key='batch-test', **extra):
    return client.post('/api/v1/outline/tasks/batch', json={'tasks': tasks, **extra},
                       headers={**auth(), 'Idempotency-Key': key})


def propose(client, token='operator-test', title='Prepared', tasks=None):
    return client.post('/api/v1/agent/task-batches', headers=auth(token),
                       json={'title': title, 'tasks': tasks or [item()]})


@pytest.mark.parametrize('topic', [False, True])
def test_create_and_replay(client, creation_client, topic):
    tasks = [item('First', **({'topic_id': 'capture-topic'} if topic else {})), item('Second')]
    response = send(client, tasks)
    assert response.status_code == 201, response.text
    answer = response.json()
    assert [r['title'] for r in answer['created']] == ['First', 'Second']
    assert send(client, tasks).json() == answer
    assert send(client, [item('Changed')]).status_code == 409
    assert answer['failed'] is None and answer['version'] == answer['snapshot']['version']


def test_invalid_is_atomic_and_dry_run(client, creation_client):
    conn = db.get_conn()
    before = conn.execute('SELECT count(*) FROM tasks').fetchone()[0]
    response = send(client, [item(), item(project_id='absent')])
    assert response.status_code == 422
    assert response.json()['errors'] == [{'index': 1, 'detail': 'Elige un proyecto activo.'}]
    assert conn.execute('SELECT count(*) FROM tasks').fetchone()[0] == before
    response = client.post('/api/v1/outline/tasks/batch', headers=auth(),
                           json={'tasks': [item()], 'dry_run': True})
    assert response.json() == {'valid': True, 'count': 1}
    assert conn.execute('SELECT count(*) FROM tasks').fetchone()[0] == before
    conn.close()
    assert client.post('/api/v1/outline/tasks/batch', headers=auth(),
                       json={'tasks': [item()]}).status_code == 422


def test_partial_resume_and_item_keys(client, creation_client, monkeypatch):
    original = bridge.mutate
    calls = []
    def fail(request, task_id, body, key, **kwargs):
        calls.append(key)
        if key.endswith(':2'):
            raise RuntimeError('synthetic failure')
        return original(request, task_id, body, key, **kwargs)
    tasks = [item(str(i)) for i in range(5)]
    with monkeypatch.context() as patch:
        patch.setattr(bridge, 'mutate', fail)
        first = send(client, tasks).json()
    assert calls == ['batch-test:0', 'batch-test:1', 'batch-test:2']
    assert first['failed']['index'] == 2 and len(first['created']) == 2
    second = send(client, tasks).json()
    assert second['failed'] is None and len(second['created']) == 5
    assert second['created'][:2] == first['created']


def test_resume_has_no_duplicates(client, creation_client, monkeypatch):
    original = bridge.mutate
    def fail(request, task_id, body, key, **kwargs):
        if body['title'] == 'Resume 2':
            raise RuntimeError('synthetic failure')
        return original(request, task_id, body, key, **kwargs)
    tasks = [item('Resume ' + str(i)) for i in range(5)]
    with monkeypatch.context() as patch:
        patch.setattr(bridge, 'mutate', fail)
        first = send(client, tasks).json()
    second = send(client, tasks).json()
    assert len(first['created']) == 2 and second['created'][:2] == first['created']
    conn = db.get_conn()
    try:
        assert conn.execute("SELECT count(*) FROM tasks WHERE title LIKE 'Resume %'").fetchone()[0] == 5
    finally:
        conn.close()


def test_proposal_ownership_limit_replace_and_live_problems(client, tokens, creation_client):
    token = tokens['codex@sun']
    first = propose(client, token).json()
    assert propose(client, token, ' prepared ').json()['id'] == first['id']
    assert client.get('/api/v1/task-batches', headers=auth(tokens['claude@sun'])).json()['count'] == 0
    for i in range(4):
        assert propose(client, token, str(i)).status_code == 201
    assert propose(client, token, 'sixth').status_code == 409
    conn = db.get_conn()
    conn.execute("UPDATE projects SET archived_at=1 WHERE id='capture-project'")
    conn.commit()
    conn.close()
    rows = client.get('/api/v1/task-batches', headers=auth(token)).json()['batches']
    assert len(rows) == 5 and rows[0]['items'][0]['problems'] == ['Elige un proyecto activo.']
    assert client.get('/api/v1/outline').json()['batches_open'] >= 5
    result = client.post(f"/api/v1/task-batches/{first['id']}/apply", headers=auth())
    assert result.status_code == 422
    assert client.get('/api/v1/task-batches', headers=auth(token)).json()['count'] == 5


@pytest.mark.parametrize('subset', [False, True])
def test_apply_and_dismiss(client, creation_client, subset):
    batch = propose(client, tasks=[item('One'), item('Two')]).json()['id']
    route = '/api/v1/task-batches/' + batch
    response = client.post(route + '/apply', headers=auth(), json={'indexes': [1]} if subset else {})
    assert response.status_code == 201, response.text
    assert response.json()['batch']['state'] == 'applied'
    assert len(response.json()['created']) == (1 if subset else 2)
    row = client.get('/api/v1/task-batches?state=applied', headers=auth()).json()['batches'][0]
    assert row['result']['skipped'] == ([0] if subset else [])
    assert client.post(route + '/apply', headers=auth()).status_code == 409
    batch = propose(client, title='Prepared later').json()['id']
    assert client.post('/api/v1/task-batches/' + batch + '/dismiss', headers=auth()).status_code == 200
    assert client.post('/api/v1/task-batches/missing/dismiss', headers=auth()).status_code == 404


def test_same_title_after_apply_is_refused(client, creation_client):
    first = propose(client, title='Pendientes de la junta').json()['id']
    assert client.post(f'/api/v1/task-batches/{first}/apply', headers=auth()).status_code == 201
    for dry_run in (True, False):
        response = client.post('/api/v1/agent/task-batches', headers=auth('operator-test'),
                               json={'title': ' pendientes de la junta ', 'tasks': [item()], 'dry_run': dry_run})
        assert response.status_code == 409, response.text
        assert first in response.json()['detail'] and '1 tareas creadas' in response.json()['detail']
    assert client.get('/api/v1/task-batches', headers=auth()).json()['count'] == 0
    # A dismissed batch created nothing, so its title stays free; other titles are untouched.
    dismissed = propose(client, title='Corregido').json()['id']
    assert client.post(f'/api/v1/task-batches/{dismissed}/dismiss', headers=auth()).status_code == 200
    assert propose(client, title='Corregido').status_code == 201
    assert propose(client, title='Pendientes nuevos de la junta').status_code == 201


def test_credentials_catalog_warnings_and_shape(client, tokens, creation_client):
    token = tokens['codex@sun']
    for route in ['/api/v1/agent/catalog', '/api/v1/task-batches']:
        assert client.get(route).status_code == 401
        assert client.get(route, headers=auth(token)).status_code == 200
    for route in ['/api/v1/outline/tasks/batch', '/api/v1/task-batches/missing/apply',
                  '/api/v1/task-batches/missing/dismiss']:
        assert client.post(route, headers=auth(token), json={}).status_code == 403
        assert client.post(route, json={}).status_code == 401
    response = propose(client, token, tasks=[item(project_id='unknown')])
    assert response.status_code == 201 and response.json()['warnings'][0]['index'] == 0
    batch_id = response.json()['id']
    for action in ('apply', 'dismiss'):
        denied = client.post(f'/api/v1/task-batches/{batch_id}/{action}', headers=auth(token), json={})
        assert denied.status_code == 403
        assert denied.json()['detail'] == 'Solo el operador puede crear tareas.'
    response = propose(client, token, tasks=[{'title': ''}])
    assert response.status_code == 422 and response.json()['errors'][0]['index'] == 0
    catalog = client.get('/api/v1/agent/catalog', headers=auth(token)).json()
    assert not any(p['id'] == client.get('/api/v1/outline').json()['default_project_id']
                   for p in catalog['projects'])
    assert set(catalog) == {'label', 'projects', 'topics', 'horizons', 'cycle_active'}


@pytest.mark.parametrize('with_topic', [False, True])
@pytest.mark.parametrize('horizon', ['today', 'week', 'next', 'later'])
def test_single_batch_placement_and_events(client, creation_client, with_topic, horizon, monkeypatch):
    import time
    now = int(time.time())
    monkeypatch.setattr(time, 'time', lambda: now)
    task = item(horizon=horizon, **({'topic_id': 'capture-topic'} if with_topic else {}))
    outcomes = []
    for batch in (False, True):
        response = send(client, [task]) if batch else client.post(
            '/api/v1/outline/tasks', headers=auth(), json=task)
        assert response.status_code == 201, response.text
        tid = response.json()['created'][0]['id'] if batch else response.json()['row']['id']
        conn = db.get_conn()
        try:
            placement = tuple(conn.execute(
                'SELECT sprint_id,planned_for,scheduled_week,plan_order,board_order FROM tasks WHERE id=?',
                (tid,)).fetchone())
            memberships = [tuple(row) for row in conn.execute(
                'SELECT sprint_id,committed_at,outcome FROM task_sprints WHERE task_id=? ORDER BY sprint_id',
                (tid,))]
            events = [tuple(row) for row in conn.execute(
                "SELECT kind,payload FROM task_events WHERE task_id=? AND kind='created'", (tid,))]
            assert events
            outcomes.append((placement, memberships, events))
            conn.execute('DELETE FROM task_sprints WHERE task_id=?', (tid,))
            conn.execute('DELETE FROM tasks WHERE id=?', (tid,))
            conn.commit()
        finally:
            conn.close()
    assert outcomes[0] == outcomes[1]


def test_batch_does_not_log_items(client, tokens, creation_client, caplog):
    secret_text = 'Synthetic private batch payload 76835'
    batch = propose(client, tokens['codex@sun'], title=secret_text,
                    tasks=[item(secret_text, description=secret_text)]).json()['id']
    assert client.post(f'/api/v1/task-batches/{batch}/apply', headers=auth()).status_code == 201
    assert secret_text not in caplog.text


@pytest.mark.parametrize('indexes', [[], [0, 0], [-1], [1], ['0'], [True], None])
def test_invalid_apply_selection_stays_open(client, creation_client, indexes):
    batch = propose(client).json()['id']
    response = client.post(f'/api/v1/task-batches/{batch}/apply', headers=auth(), json={'indexes': indexes})
    assert response.status_code == 422
    assert batch in {b['id'] for b in client.get('/api/v1/task-batches', headers=auth()).json()['batches']}


@pytest.mark.parametrize('change', [
    {'title': ''}, {'title': 'x' * 121}, {'title': 1}, {'note': 'x' * 601}, {'note': None},
    {'origin': {'unknown': 1}}, {'origin': {'on_behalf_of': 'bad/name'}}, {'unknown': 1},
])
def test_proposed_metadata_shape(client, tokens, change):
    response = client.post('/api/v1/agent/task-batches', headers=auth(tokens['codex@sun']),
                           json={'title': 'Metadata', 'tasks': [item()], **change})
    assert response.status_code == 422


@pytest.mark.parametrize('change', [
    {'project_id': 'absent'}, {'topic_id': 'absent'}, {'title': ''}, {'description': 1},
    {'checklist': [1]}, {'due_date': 'impossible'}, {'starred': 1}, {'horizon': 'wrong'},
])
def test_single_batch_validation_parity(client, creation_client, change):
    task = item(**change)
    single = client.post('/api/v1/outline/tasks', headers=auth(), json=task)
    batch = send(client, [task])
    assert single.status_code == 422
    assert batch.status_code == 422
    assert batch.json()['errors'] == [{'index': 0, 'detail': single.json()['detail']}]


def test_catalog_current_and_bounded(client, creation_client, tokens):
    conn = db.get_conn()
    conn.execute("UPDATE projects SET description=? WHERE id='capture-project'", ('line\n' * 100,))
    conn.execute("UPDATE dashboard_topics SET archived_at=1 WHERE id='capture-topic'")
    conn.commit()
    catalog = client.get('/api/v1/agent/catalog', headers=auth(tokens['codex@sun'])).json()
    project = next(p for p in catalog['projects'] if p['id'] == 'capture-project')
    assert len(project['description']) <= 300 and '\n' not in project['description']
    assert not any(t['id'] == 'capture-topic' for t in catalog['topics'])
    conn.execute("UPDATE projects SET archived_at=1 WHERE id='capture-project'")
    conn.commit()
    conn.close()
    catalog = client.get('/api/v1/agent/catalog', headers=auth(tokens['codex@sun'])).json()
    assert not any(p['id'] == 'capture-project' for p in catalog['projects'])


def test_peer_batch_routes(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from dashboard.outline.peer import PeerAccessMiddleware
    monkeypatch.setenv('HERMES_OUTLINE_PEER_URL', 'https://peer.example')
    app = FastAPI()
    app.add_middleware(PeerAccessMiddleware)
    with TestClient(app) as peer:
        for path in ['/api/v1/task-batches', '/api/v1/task-batches/b_1/apply',
                     '/api/v1/task-batches/b_1/dismiss', '/api/v1/outline/tasks/batch']:
            assert peer.options(path, headers={'Origin': 'https://peer.example',
                                'Access-Control-Request-Method': 'POST'}).status_code == 204
        assert 'access-control-allow-origin' not in peer.options('/api/v1/agent/catalog', headers={
            'Origin': 'https://peer.example', 'Access-Control-Request-Method': 'GET'}).headers


def test_agent_dry_run_reports_what_the_operator_will_see(client, tokens, creation_client):
    token = tokens['codex@sun']
    conn = db.get_conn()
    conn.execute("UPDATE projects SET kind='system' WHERE slug='inbox'")
    conn.commit()
    assert client.get('/api/v1/task-batches', headers=auth(token)).status_code == 200   # the table exists from here
    before = conn.execute('SELECT count(*) FROM outline_task_batches').fetchone()[0]
    body = {'title': 'Checked first', 'tasks': [item('With a project'), {'title': 'No project', 'horizon': 'next'}]}
    checked = client.post('/api/v1/agent/task-batches', headers=auth(token), json={**body, 'dry_run': True})
    assert checked.status_code == 200, checked.text
    assert checked.json() == {'count': 2, 'warnings': [
        {'index': 1, 'detail': 'Ese proyecto se oculta en Próxima y Después. Elige otro proyecto.'}]}
    assert conn.execute('SELECT count(*) FROM outline_task_batches').fetchone()[0] == before
    stored = client.post('/api/v1/agent/task-batches', headers=auth(token), json=body)
    assert stored.status_code == 201 and stored.json()['warnings'] == checked.json()['warnings']
    assert conn.execute('SELECT count(*) FROM outline_task_batches').fetchone()[0] == before + 1
    conn.close()
    assert client.post('/api/v1/agent/task-batches', headers=auth(token),
                       json={**body, 'dry_run': 'yes'}).status_code == 422
