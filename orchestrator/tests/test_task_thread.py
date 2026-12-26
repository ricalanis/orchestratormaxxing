"""Addenda 35–36: only synthetic tasks, credentials and an explicitly selected fake T3."""
import importlib
import json
import os

import pytest
from test_task_proposals import client, integration_client, tokens, auth
from dashboard import db, task_integration as ti


FAKE = r"""#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
args = sys.argv[1:]
with Path(os.environ['T3_RECORD']).open('a') as f:
    f.write(json.dumps({'args': args, 'stdin': sys.stdin.read()}) + '\n')
mode = os.environ.get('T3_MODE', 'ok')
if args[:2] == ['project', 'list']:
    if mode == 'list-timeout': time.sleep(2)
    if '--help' in args:
        print('USAGE t3' if mode == 'old-cli' else 'USAGE t3 project list [flags]')
        sys.exit(1 if mode == 'unsupported' else 0)
    if mode == 'list-fail': sys.exit(1)
    if mode == 'list-oversize':
        print('x' * 270000)
        sys.exit(0)
    print(os.environ.get('T3_PROJECTS', '[]'))
    sys.exit(0)
if args[:2] == ['thread', 'list']:
    listing = os.environ.get('T3_THREADS', '[]')
    if listing == 'timeout': time.sleep(2)
    if listing == 'fail':
        print('private history diagnostic', file=sys.stderr)
        sys.exit(1)
    if listing == 'oversize': listing = 'x' * (1024 * 1024 + 1)
    print(listing)
    sys.exit(0)
if '--help' in args:
    if mode == 'probe-timeout': time.sleep(2)
    print('USAGE\n  t3 <subcommand> [flags] [<cwd>]' if mode == 'old-cli'
          else 'USAGE\n  t3 thread start [flags] <project> <message>')
    if os.environ.get('T3_PLAN'): print(os.environ['T3_PLAN'])
    sys.exit(1 if mode == 'unsupported' else 0)
needs = os.environ.get('T3_NEEDS_MODEL')
if needs and (needs == 'always' or '--model' not in args):
    print('Pass modelSelection: the project has no default model. '
          'orchestrator_capabilities lists providers and models.', file=sys.stderr)
    sys.exit(1)
if mode == 'fail':
    print('private diagnostic', file=sys.stderr)
    sys.exit(1)
if mode == 'timeout': time.sleep(2)
if mode == 'double': print('{}')
if mode == 'oversize':
    print('x' * 70000)
    sys.exit(0)
value = {'threadId': os.environ.get('T3_ID', 'thread-new'), 'projectId': 'project', 'runId': None}
if mode == 'array': value = [value]
if mode == 'missing': value = {}
print(json.dumps(value))
"""


def sql(statement, params=()):
    conn = db.get_conn()
    try:
        result = conn.execute(statement, params).fetchall()
        conn.commit()
        return result
    finally:
        conn.close()


@pytest.fixture
def fake(client, monkeypatch, tmp_path):
    command = tmp_path / 'fake-t3'
    command.write_text(FAKE)
    command.chmod(0o755)
    record = tmp_path / 'calls.jsonl'
    monkeypatch.setenv('HERMES_T3_BIN', str(command))
    monkeypatch.setenv('T3_RECORD', str(record))
    monkeypatch.setenv('HERMES_T3_ENVIRONMENT_ID', 'env-test')
    monkeypatch.delenv('T3_MODE', raising=False)
    monkeypatch.delenv('T3_ID', raising=False)
    monkeypatch.delenv('T3_PLAN', raising=False)
    monkeypatch.delenv('T3_PROJECTS', raising=False)
    monkeypatch.delenv('T3_NEEDS_MODEL', raising=False)
    monkeypatch.delenv('T3_THREADS', raising=False)
    monkeypatch.delenv('HERMES_T3_PROVIDER', raising=False)
    monkeypatch.delenv('HERMES_T3_MODEL', raising=False)
    monkeypatch.setenv('HERMES_T3_PROJECTS_FILE', str(tmp_path / 'projects.json'))
    if hasattr(ti, '_thread_projects_cache'):
        ti._thread_projects_cache.clear()
    ti._thread_capability.clear()
    ti._thread_created.clear()
    ti._thread_active.clear()
    sql('DELETE FROM dashboard_task_links')
    # The live personal schema requires projects.slug; the fixtures and the work schema do not.
    slug = "slug" in {row[1] for row in sql("PRAGMA table_info(projects)")}
    sql("INSERT INTO projects(id,name,repo_path,created_at" + (",slug" if slug else "") + ") "
        "VALUES('thread-project','Proyecto prueba',?,1" + (",'thread-project'" if slug else "") + ")",
        (str(tmp_path),))
    sql("UPDATE tasks SET project_id='thread-project',body=NULL WHERE id IN ('int-a','int-b')")
    return record, tmp_path


def launch(client, task='int-a', headers=None, **kwargs):
    return client.post('/api/v1/tasks/' + task + '/thread', headers=auth() if headers is None else headers, **kwargs)


def calls(fake):
    path = fake[0]
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_thread_url_answers(client, fake):
    response = launch(client)
    expected = 'https://app.t3.codes/threads/env-test/thread-new'
    assert response.json().get('url') == expected
    links = client.get('/api/v1/tasks/int-a/conversation-links').json()['links']
    assert links[0].get('url') == expected
    details = client.get('/api/v1/outline/tasks/int-a').json()
    assert details['links'][0].get('url') == expected
    snapshot = client.get('/api/v1/outline').json()
    rows = [r for rs in snapshot['horizons'].values() for r in rs]
    rows += client.get('/api/v1/outline/later').json()['rows']
    row = next(r for r in rows if r['id'] == 'int-a')
    assert row['links'].get('primary_url') == expected


def test_other_provider_has_no_url():
    row = dict(link_id='l', task_id='t', provider='other', environment_id='env',
               thread_id='thread', role=None, is_primary=1, created_at=1)
    assert 'url' in ti._link_record(row)
    assert ti._link_record(row)['url'] is None


def test_full_message_and_exact_argv(client, fake):
    body = 'Notas "citadas"\n$(no ejecutar) `tampoco`\n- [ ] Leer\n- [x] Probar'
    title = '-Título "literal"\n$(no) `no`'
    sql("INSERT INTO dashboard_topics(id,name,created_at,updated_at) VALUES('thread-topic','Pruebas',1,1)")
    sql("INSERT OR IGNORE INTO dashboard_task_meta(task_id,topic_id,updated_at) VALUES('int-a','thread-topic',1)")
    sql("UPDATE dashboard_task_meta SET topic_id='thread-topic' WHERE task_id='int-a'")
    sql("UPDATE tasks SET title=?,body=?,due_date='2026-11-20' WHERE id='int-a'", (title, body))
    response = launch(client)
    assert response.status_code == 201, response.text
    assert response.json() == dict(thread_id='thread-new', environment_id='env-test',
                                   linked=True, primary=True, model=None,
                                   url='https://app.t3.codes/threads/env-test/thread-new')
    invocation = calls(fake)[-1]
    assert invocation['args'] == ['thread', 'start', '--json', '--title', title, str(fake[1]), '-']
    assert invocation['stdin'] == (
        f'Tarea int-a: {title}\nProyecto: Proyecto prueba · Topic: Pruebas · Estado: ready · Fecha: 2026-11-20\n\n'
        f'{body}\n\n'
        'Empieza por un plan y espera. No cambies nada hasta que Ricardo lo apruebe en este thread.\n'
        'Cuando avances o termines, usa la skill task-update con la tarea int-a: comenta lo hecho y propón el estado. '
        'No lo cambies tú.'
    )
    link = client.get('/api/v1/tasks/int-a/conversation-links').json()['links'][0]
    assert (link['provider'], link['role'], link['primary'], link['environment_id']) == (
        't3', 'desde tareas', True, 'env-test')


def test_minimal_message_and_title_limit(client, fake):
    sql("UPDATE tasks SET title=? WHERE id='int-a'", ('a' * 100,))
    assert launch(client).status_code == 201
    invocation = calls(fake)[-1]
    assert invocation['args'][4] == 'a' * 80
    assert invocation['stdin'] == (
        'Tarea int-a: ' + 'a' * 100 + '\n'
        'Proyecto: Proyecto prueba · Topic: — · Estado: ready · Fecha: —\n\n(sin descripción)\n\n'
        'Empieza por un plan y espera. No cambies nada hasta que Ricardo lo apruebe en este thread.\n'
        'Cuando avances o termines, usa la skill task-update con la tarea int-a: comenta lo hecho y propón el estado. '
        'No lo cambies tú.'
    )


def test_description_is_bounded_without_losing_instructions(client, fake):
    sql("UPDATE tasks SET body=? WHERE id='int-a'", ('b' * 25000,))
    assert launch(client).status_code == 201
    message = calls(fake)[-1]['stdin']
    assert len(message) == 20000 and '…' in message
    assert message.endswith('No lo cambies tú.')


@pytest.mark.parametrize('repo', [None, 'relative', '/directory-that-does-not-exist'])
def test_missing_repository(client, fake, repo):
    sql("UPDATE projects SET repo_path=? WHERE id='thread-project'", (repo,))
    response = launch(client)
    assert response.status_code == 409
    message = 'Elige un proyecto de T3.' if not repo else 'Este proyecto no tiene repositorio.'
    assert response.json()['detail'] == message
    assert not calls(fake)


def test_file_is_not_repository(client, fake):
    sql("UPDATE projects SET repo_path=? WHERE id='thread-project'", (str(fake[0]),))
    fake[0].touch()
    assert launch(client).status_code == 409


def test_unknown_and_credentials(client, fake, tokens):
    assert launch(client, 'missing').status_code == 404
    assert launch(client, headers={}).status_code == 401
    assert launch(client, headers=auth(tokens['codex@sun'])).status_code == 403
    assert not calls(fake)


@pytest.mark.parametrize('mode', ['unsupported', 'probe-timeout', 'old-cli'])
def test_unavailable_capability(client, fake, monkeypatch, mode):
    monkeypatch.setenv('T3_MODE', mode)
    monkeypatch.setattr(ti, '_THREAD_PROBE_TIMEOUT', .08)
    response = launch(client)
    assert response.status_code == 503
    assert response.json()['detail'] == 'T3 no puede crear threads en esta máquina.'
    assert all('--help' in call['args'] for call in calls(fake))


def test_missing_executable(client, fake, monkeypatch):
    monkeypatch.setenv('HERMES_T3_BIN', str(fake[1] / 'missing'))
    assert client.get('/api/v1/outline').json()['thread_launch'] is False
    assert launch(client).status_code == 503


@pytest.mark.parametrize('mode', ['fail', 'double', 'array', 'missing', 'oversize', 'timeout'])
def test_command_failure_links_nothing(client, fake, monkeypatch, mode):
    monkeypatch.setenv('T3_MODE', mode)
    monkeypatch.setattr(ti, '_THREAD_START_TIMEOUT', .12)
    response = launch(client)
    assert response.status_code == 502, response.text
    assert response.json() == {'detail': 'T3 no pudo crear el thread.'}
    assert not sql("SELECT * FROM dashboard_task_links WHERE task_id='int-a'")
    assert 'private diagnostic' not in response.text


@pytest.mark.parametrize('thread_id', ['', 'x' * 201, 'bad\nvalue', 'bad\x7fvalue'])
def test_invalid_thread_id(client, fake, monkeypatch, thread_id):
    monkeypatch.setenv('T3_ID', thread_id)
    assert launch(client).status_code == 502
    assert not sql("SELECT * FROM dashboard_task_links WHERE task_id='int-a'")


def test_two_hundred_character_id(client, fake, monkeypatch):
    monkeypatch.setenv('T3_ID', 'x' * 200)
    assert launch(client).status_code == 201


def test_cooldown_and_second_link_not_primary(client, fake, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(ti, '_thread_clock', lambda: clock[0])
    assert launch(client).json()['primary'] is True
    response = launch(client)
    assert response.status_code == 429
    assert response.json()['detail'] == 'Ya se creó un thread hace un momento.'
    clock[0] += 30
    monkeypatch.setenv('T3_ID', 'thread-second')
    assert launch(client).json()['primary'] is False
    links = client.get('/api/v1/tasks/int-a/conversation-links').json()['links']
    assert len(links) == 2 and sum(link['primary'] for link in links) == 1
    assert len([c for c in calls(fake) if '--help' not in c['args']]) == 2


@pytest.mark.parametrize('existing', [True, False])
def test_environment_fallback_or_unlinked(client, fake, monkeypatch, existing):
    monkeypatch.delenv('HERMES_T3_ENVIRONMENT_ID')
    if existing:
        for n, env in enumerate(['minor', 'major', 'major']):
            client.put('/api/v1/tasks/int-b/conversation-links', headers=auth(), json={
                'provider': 't3', 'environment_id': env, 'thread_id': f'old-{n}'})
    response = launch(client).json()
    assert response['environment_id'] == ('major' if existing else None)
    assert response['linked'] is existing and response['primary'] is existing
    assert len(client.get('/api/v1/tasks/int-a/conversation-links').json()['links']) == int(existing)
    assert launch(client).status_code == 429  # unlinked launches count too


def test_probe_cached_ten_minutes_and_not_at_import(client, fake, monkeypatch):
    importlib.reload(ti)
    assert not calls(fake)
    clock = [2000.0]
    monkeypatch.setattr(ti, '_thread_clock', lambda: clock[0])
    assert client.get('/api/v1/outline').json()['thread_launch'] is True
    monkeypatch.setenv('T3_MODE', 'unsupported')
    clock[0] += 599
    assert client.get('/api/v1/outline').json()['thread_launch'] is True
    assert len(calls(fake)) == 1
    clock[0] += 1
    assert client.get('/api/v1/outline').json()['thread_launch'] is False
    assert client.get('/api/v1/outline').json()['thread_launch'] is False
    assert len(calls(fake)) == 2



def test_promotes_new_thread_if_existing_links_have_no_primary(client, fake):
    client.put('/api/v1/tasks/int-a/conversation-links', headers=auth(), json={
        'provider': 't3', 'environment_id': 'env-test', 'thread_id': 'older'})
    sql("UPDATE dashboard_task_links SET is_primary=0 WHERE task_id='int-a'")
    assert launch(client).json()['primary'] is True
    primary = sql("SELECT thread_id FROM dashboard_task_links WHERE task_id='int-a' AND is_primary=1")
    assert [row[0] for row in primary] == ['thread-new']


def test_busy_task_refuses_duplicate_before_command(client, fake):
    ti._thread_active.add('int-a')
    assert launch(client).status_code == 429
    assert all('--help' in call['args'] for call in calls(fake))


def test_path_resolution_uses_fake_t3_only(client, fake, monkeypatch):
    fake_path = fake[1] / 'fake-t3'
    command = fake[1] / 'path-fake-t3'
    command.write_text(fake_path.read_text())
    command.chmod(0o755)
    monkeypatch.setenv('PATH', str(fake[1]) + os.pathsep + os.environ['PATH'])
    monkeypatch.setenv('HERMES_T3_BIN', 'path-fake-t3')
    assert launch(client).status_code == 201
    assert calls(fake)[-1]['args'][0:3] == ['thread', 'start', '--json']



def test_link_failure_returns_created_thread_without_retry(client, fake, monkeypatch):
    def fail_link(*args):
        raise RuntimeError('private database diagnostic')
    monkeypatch.setattr(ti, '_attach_link', fail_link)
    response = launch(client)
    assert response.status_code == 201
    assert response.json() == dict(thread_id='thread-new', environment_id=None,
                                   linked=False, primary=False, model=None, url=None)
    assert 'private' not in response.text
    assert launch(client).status_code == 429


# Addendum 36: project discovery is always synthetic, including the fallback file.
def projects(client, task='int-a', headers=None):
    return client.get('/api/v1/tasks/' + task + '/thread/projects', headers=auth() if headers is None else headers)


def entries(fake):
    return [dict(id='z', title='Zulu', workspaceRoot='/synthetic/z'),
            dict(id='a', title='Alpha', workspaceRoot=str(fake[1])),
            dict(id='b', title='Alpha', workspaceRoot='/synthetic/b')]


def file_projects(fake, data, mode=0o600):
    path = fake[1] / 'projects.json'
    path.write_text(json.dumps(data))
    path.chmod(mode)
    return path


def test_project_command_preferred_sorted_default_and_filtered(client, fake, monkeypatch):
    data = entries(fake)
    data += [dict(id='archived', title='Archived', workspaceRoot='/a', archivedAt=1),
             dict(id='deleted', title='Deleted', workspaceRoot='/d', deletedAt='date'),
             dict(id='x' * 201, title='Too long', workspaceRoot='/x'),
             dict(id='bad\n', title='Bad', workspaceRoot='/x'),
             dict(id='--wait', title='Reads as an option', workspaceRoot='/x'),
             dict(id='bad-title', title='bad\x7f', workspaceRoot='/x'),
             dict(id='long-title', title='x' * 201, workspaceRoot='/x')]
    monkeypatch.setenv('T3_PROJECTS', json.dumps(data))
    file_projects(fake, [dict(id='file', title='File', workspaceRoot='/file')])
    response = projects(client)
    assert response.status_code == 200, response.text
    expected = [dict(id=x['id'], title=x['title'], path=x['workspaceRoot']) for x in entries(fake)]
    expected.sort(key=lambda x: (x['title'], x['path']))
    assert response.json() == dict(projects=expected, default='a', source='t3')
    assert [c['args'] for c in calls(fake)] == [['project', 'list', '--help'], ['project', 'list', '--json']]


@pytest.mark.parametrize('mode', ['old-cli', 'unsupported', 'list-fail', 'list-timeout', 'list-oversize'])
def test_projects_fall_back_to_file(client, fake, monkeypatch, mode):
    monkeypatch.setenv('T3_MODE', mode)
    monkeypatch.setattr(ti, '_THREAD_PROJECT_TIMEOUT', .12, raising=False)
    file_projects(fake, entries(fake))
    response = projects(client)
    assert response.status_code == 200
    assert response.json()['source'] == 'file'
    assert len(response.json()['projects']) == 3
    if mode in ('old-cli', 'unsupported'):
        assert [c['args'] for c in calls(fake)] == [['project', 'list', '--help']]


def test_projects_missing_binary_uses_file(client, fake, monkeypatch):
    monkeypatch.setenv('HERMES_T3_BIN', str(fake[1] / 'missing'))
    file_projects(fake, entries(fake))
    assert projects(client).json()['source'] == 'file'
    assert not calls(fake)


@pytest.mark.parametrize('invalid', ['group', 'others', 'oversize', 'json', 'object', 'scalars', 'missing'])
def test_unusable_project_file_means_none(client, fake, monkeypatch, invalid):
    monkeypatch.setenv('T3_MODE', 'old-cli')
    path = file_projects(fake, entries(fake))
    if invalid in ('group', 'others'):
        path.chmod(0o620 if invalid == 'group' else 0o602)
    elif invalid == 'oversize':
        path.write_text(' ' * (256 * 1024 + 1))
    elif invalid == 'json':
        path.write_text('not json')
    elif invalid == 'object':
        path.write_text('{}')
    elif invalid == 'scalars':
        path.write_text('[1]')
    else:
        path.unlink()
    assert projects(client).json() == dict(projects=[], default=None, source='none')


def test_empty_command_list_does_not_fall_back(client, fake):
    file_projects(fake, entries(fake))
    assert projects(client).json() == dict(projects=[], default=None, source='t3')


@pytest.mark.parametrize('value', ['{}', 'not json', '[1]'])
def test_malformed_command_list_falls_back(client, fake, monkeypatch, value):
    file_projects(fake, entries(fake))
    monkeypatch.setenv('T3_PROJECTS', value)
    assert projects(client).json()['source'] == 'file'


def test_projects_cache_expires_at_sixty_seconds(client, fake, monkeypatch):
    clock = [500.0]
    monkeypatch.setattr(ti, '_thread_clock', lambda: clock[0])
    monkeypatch.setenv('T3_PROJECTS', json.dumps(entries(fake)))
    assert len(projects(client).json()['projects']) == 3
    monkeypatch.setenv('T3_PROJECTS', '[]')
    clock[0] += 59
    assert len(projects(client).json()['projects']) == 3
    assert len(calls(fake)) == 2
    clock[0] += 1
    assert projects(client).json()['projects'] == []
    assert len(calls(fake)) == 4


def test_project_default_none_without_matching_repository(client, fake, monkeypatch):
    monkeypatch.setenv('T3_PROJECTS', json.dumps(entries(fake)))
    sql("UPDATE projects SET repo_path=NULL WHERE id='thread-project'")
    assert projects(client).json()['default'] is None


def test_project_list_credentials_and_unknown_task(client, fake, tokens):
    assert projects(client, headers={}).status_code == 401
    assert projects(client, headers=auth(tokens['codex@sun'])).status_code == 403
    assert projects(client, 'missing').status_code == 404
    assert not calls(fake)


def test_chosen_project_id_exact_argument_and_message(client, fake, monkeypatch):
    monkeypatch.setenv('T3_PROJECTS', json.dumps(entries(fake)))
    sql("UPDATE projects SET repo_path=NULL WHERE id='thread-project'")
    response = launch(client, json={'project': 'a'})
    assert response.status_code == 201, response.text
    invocation = calls(fake)[-1]
    assert invocation['args'] == ['thread', 'start', '--json', '--title', 'int-a', 'a', '-']
    assert 'Proyecto: Proyecto prueba' in invocation['stdin']
    assert 'Empieza por un plan y espera.' in invocation['stdin']
    assert response.json()['linked'] is True


@pytest.mark.parametrize('project_id', ['missing', '', 'x' * 201, 'bad\n'])
def test_unknown_chosen_id_never_starts_thread(client, fake, monkeypatch, project_id):
    monkeypatch.setenv('T3_PROJECTS', json.dumps(entries(fake)))
    response = launch(client, json={'project': project_id})
    assert response.status_code == 422
    assert response.json()['detail'] == 'Ese proyecto de T3 no existe.'
    assert all(c['args'][:2] == ['project', 'list'] for c in calls(fake))


@pytest.mark.parametrize('help_text, expected', [('--plan', True), ('Options: --plan  Plan first', True),
                                                ('--planner', False), ('plans are supported', False), ('', False)])
def test_plan_option_only_when_named(client, fake, monkeypatch, help_text, expected):
    monkeypatch.setenv('T3_PLAN', help_text)
    assert launch(client).status_code == 201
    args = calls(fake)[-1]['args']
    assert args == ['thread', 'start', '--json'] + (['--plan'] if expected else []) + [
        '--title', 'int-a', str(fake[1]), '-']
    assert 'Empieza por un plan y espera.' in calls(fake)[-1]['stdin']


def test_plan_capability_uses_existing_cache(client, fake, monkeypatch):
    assert client.get('/api/v1/outline').json()['thread_launch'] is True
    monkeypatch.setenv('T3_PLAN', '--plan')
    assert launch(client).status_code == 201
    assert '--plan' not in calls(fake)[-1]['args']
    assert len([c for c in calls(fake) if '--help' in c['args']]) == 1


# Addenda 37 and 45: project history precedes the configured reserve model.
def starts(fake):
    return [c['args'] for c in calls(fake) if '--help' not in c['args']]


def model_settings(monkeypatch, provider='claudeAgent', model='claude-opus-5-5'):
    for name, value in (('HERMES_T3_PROVIDER', provider), ('HERMES_T3_MODEL', model)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)


def test_no_default_model_retries_once_with_settings(client, fake, monkeypatch):
    monkeypatch.setenv('T3_NEEDS_MODEL', '1')
    model_settings(monkeypatch)
    response = launch(client)
    assert response.status_code == 201, response.text
    assert response.json() == dict(thread_id='thread-new', environment_id='env-test', linked=True, primary=True,
                                   model=dict(provider='claudeAgent', model='claude-opus-5-5', source='reserve'),
                                   url='https://app.t3.codes/threads/env-test/thread-new')
    project = str(fake[1])
    assert starts(fake) == [
        ['thread', 'start', '--json', '--title', 'int-a', project, '-'],
        ['thread', 'list', '--project', project, '--json'],
        ['thread', 'start', '--json', '--provider', 'claudeAgent', '--model', 'claude-opus-5-5',
         '--title', 'int-a', project, '-'],
    ]
    first, _, second = [c for c in calls(fake) if '--help' not in c['args']]
    assert first['stdin'] == second['stdin'] and 'Empieza por un plan y espera.' in second['stdin']
    links = client.get('/api/v1/tasks/int-a/conversation-links').json()['links']
    assert [(link['thread_id'], link['primary']) for link in links] == [('thread-new', True)]


def test_retry_keeps_plan_before_model_flags(client, fake, monkeypatch):
    monkeypatch.setenv('T3_NEEDS_MODEL', '1')
    monkeypatch.setenv('T3_PLAN', '--plan')
    model_settings(monkeypatch, 'P', 'M')
    assert launch(client).status_code == 201
    assert starts(fake)[-1] == ['thread', 'start', '--json', '--plan', '--provider', 'P', '--model', 'M',
                                '--title', 'int-a', str(fake[1]), '-']


@pytest.mark.parametrize('provider, model', [
    (None, None), ('claudeAgent', None), (None, 'claude-opus-5-5'),
    ('-claudeAgent', 'claude-opus-5-5'), ('claudeAgent', '-claude-opus-5-5'),
    ('claude Agent', 'claude-opus-5-5'), ('claudeAgent', 'claude opus'),
    ('x' * 65, 'claude-opus-5-5'), ('claudeAgent', 'x' * 129), ('', ''),
])
def test_no_retry_without_valid_settings(client, fake, monkeypatch, provider, model):
    monkeypatch.setenv('T3_NEEDS_MODEL', '1')
    model_settings(monkeypatch, provider, model)
    response = launch(client)
    assert response.status_code == 409
    assert response.json() == {'detail': 'T3 no tiene modelo por defecto para esa carpeta. '
                              'Elige uno en T3 y vuelve a intentar.'}
    assert starts(fake) == [
        ['thread', 'start', '--json', '--title', 'int-a', str(fake[1]), '-'],
        ['thread', 'list', '--project', str(fake[1]), '--json'],
    ]
    assert not sql("SELECT * FROM dashboard_task_links WHERE task_id='int-a'")


def test_settings_at_length_limits_are_used(client, fake, monkeypatch):
    monkeypatch.setenv('T3_NEEDS_MODEL', '1')
    model_settings(monkeypatch, 'p' * 64, 'm/' + 'x' * 126)
    assert launch(client).status_code == 201
    assert starts(fake)[-1][3:7] == ['--provider', 'p' * 64, '--model', 'm/' + 'x' * 126]


def test_no_retry_for_other_failures(client, fake, monkeypatch):
    monkeypatch.setenv('T3_MODE', 'fail')
    model_settings(monkeypatch)
    response = launch(client)
    assert response.status_code == 502
    assert len(starts(fake)) == 1
    assert 'private diagnostic' not in response.text


def test_never_a_second_retry_and_error_text_stays_private(client, fake, monkeypatch):
    monkeypatch.setenv('T3_NEEDS_MODEL', 'always')
    model_settings(monkeypatch)
    response = launch(client)
    assert response.status_code == 502
    assert response.json() == {'detail': 'T3 no pudo crear el thread.'}
    assert len(starts(fake)) == 3
    for text in ('modelSelection', 'default model', 'orchestrator_capabilities'):
        assert text not in response.text
    assert not sql("SELECT * FROM dashboard_task_links WHERE task_id='int-a'")


def test_first_success_passes_no_model_flags(client, fake, monkeypatch):
    model_settings(monkeypatch)
    response = launch(client)
    assert response.status_code == 201
    assert response.json()['model'] is None
    assert starts(fake) == [['thread', 'start', '--json', '--title', 'int-a', str(fake[1]), '-']]


def test_retry_shares_the_start_budget(client, fake, monkeypatch):
    monkeypatch.setenv('T3_NEEDS_MODEL', '1')
    model_settings(monkeypatch)
    budgets = []
    original = ti._thread_command

    def record(args, message, timeout, *rest):
        budgets.append(timeout)
        return original(args, message, timeout, *rest)
    monkeypatch.setattr(ti, '_thread_command', record)
    assert launch(client).status_code == 201
    assert budgets[-3] == ti._THREAD_START_TIMEOUT
    assert 0 < budgets[-1] < budgets[-2] < budgets[-3]


@pytest.mark.parametrize('plan', [False, True])
def test_history_model_and_exact_commands(client, fake, monkeypatch, plan):
    monkeypatch.setenv('T3_NEEDS_MODEL', '1')
    monkeypatch.setenv('T3_THREADS', json.dumps([dict(providerInstanceId='local:codex', model='openai/gpt-6')]))
    if plan:
        monkeypatch.setenv('T3_PLAN', '--plan')
    model_settings(monkeypatch)
    response = launch(client)
    assert response.status_code == 201, response.text
    assert response.json()['model'] == dict(provider='local:codex', model='openai/gpt-6', source='project_history')
    prefix = ['thread', 'start', '--json'] + (['--plan'] if plan else [])
    suffix = ['--title', 'int-a', str(fake[1]), '-']
    assert starts(fake) == [prefix + suffix, ['thread', 'list', '--project', str(fake[1]), '--json'],
                            prefix + ['--provider', 'local:codex', '--model', 'openai/gpt-6'] + suffix]


@pytest.mark.parametrize('invalid', [
    dict(parentThreadId='parent', providerInstanceId='child', model='child'),
    dict(providerInstanceId='bad provider', model='good'),
    dict(providerInstanceId='good', model='-bad'),
    dict(providerInstanceId=42, model='good'),
    dict(providerInstanceId='good', model=None),
    dict(providerInstanceId='x' * 65, model='good'),
    dict(providerInstanceId='good', model='x' * 129),
    None,
])
def test_history_skips_invalid_and_child_entries(client, fake, monkeypatch, invalid):
    monkeypatch.setenv('T3_NEEDS_MODEL', '1')
    monkeypatch.setenv('T3_THREADS', json.dumps([
        invalid, dict(parentThreadId=None, providerInstanceId='first', model='first/model'),
        dict(providerInstanceId='later', model='later'),
    ]))
    response = launch(client)
    assert response.status_code == 201
    assert response.json()['model'] == dict(provider='first', model='first/model', source='project_history')


@pytest.mark.parametrize('listing', ['[]', '[1]', '{}', 'malformed', 'fail', 'timeout', 'oversize'])
def test_unusable_history_uses_reserve(client, fake, monkeypatch, listing):
    monkeypatch.setenv('T3_NEEDS_MODEL', '1')
    monkeypatch.setenv('T3_THREADS', listing)
    model_settings(monkeypatch, 'reserve', 'model')
    if listing == 'timeout':
        original = ti._thread_command

        def short_list(args, message, timeout, *rest):
            return original(args, message, min(timeout, .08) if args[1:3] == ['thread', 'list'] else timeout, *rest)
        monkeypatch.setattr(ti, '_thread_command', short_list)
    response = launch(client)
    assert response.status_code == 201, response.text
    assert response.json()['model'] == dict(provider='reserve', model='model', source='reserve')
    assert len(starts(fake)) == 3
    assert 'private' not in response.text


def test_history_retry_failure_does_not_use_reserve(client, fake, monkeypatch):
    monkeypatch.setenv('T3_NEEDS_MODEL', 'always')
    monkeypatch.setenv('T3_THREADS', '[{"providerInstanceId":"history","model":"chosen"}]')
    model_settings(monkeypatch)
    response = launch(client)
    assert response.status_code == 502
    assert response.json() == {'detail': 'T3 no pudo crear el thread.'}
    assert len(starts(fake)) == 3
    assert starts(fake)[-1][3:7] == ['--provider', 'history', '--model', 'chosen']


def test_history_and_retry_get_only_remaining_deadline(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(ti.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(ti, '_THREAD_START_TIMEOUT', 10)
    seen = []

    def command(args, message, timeout, limit, errors=None):
        seen.append((args[1:3], timeout, limit))
        clock[0] += 2
        if len(seen) == 1:
            errors.extend(b'NO DEFAULT MODEL')
            raise ValueError('private')
        if len(seen) == 2:
            return b'[{"providerInstanceId":"p","model":"m"}]'
        return b'{"threadId":"new"}'
    monkeypatch.setattr(ti, '_thread_command', command)
    assert ti._start_thread('fake', 'title', 'project', 'message') == (
        'new', dict(provider='p', model='m', source='project_history'))
    assert seen == [(['thread', 'start'], 10, 65536), (['thread', 'list'], 8, 1024 * 1024),
                    (['thread', 'start'], 6, 65536)]


def test_expired_deadline_does_not_start_another_command(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(ti.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(ti, '_THREAD_START_TIMEOUT', 10)
    seen = []

    def command(args, message, timeout, limit, errors=None):
        seen.append(args)
        clock[0] += 11
        errors.extend(b'no default model')
        raise ValueError('private')
    monkeypatch.setattr(ti, '_thread_command', command)
    with pytest.raises(ValueError):
        ti._start_thread('fake', 'title', 'project', 'message')
    assert len(seen) == 1


@pytest.mark.parametrize('listing', [b'[]', b'[{"providerInstanceId":"p","model":"m"}]'])
def test_expired_list_budget_does_not_retry(monkeypatch, listing):
    clock = [100.0]
    monkeypatch.setattr(ti.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(ti, '_THREAD_START_TIMEOUT', 10)
    model_settings(monkeypatch)
    seen = []

    def command(args, message, timeout, limit, errors=None):
        seen.append(args)
        if len(seen) == 1:
            clock[0] += 2
            errors.extend(b'no default model')
            raise ValueError('private')
        clock[0] += 9
        return listing
    monkeypatch.setattr(ti, '_thread_command', command)
    with pytest.raises(ValueError):
        ti._start_thread('fake', 'title', 'project', 'message')
    assert len(seen) == 2


# Addendum 78: capability policy tests use only command and clock seams.
@pytest.fixture
def probe(monkeypatch):
    clock, attempts, answers = [1000.0], [], []
    monkeypatch.setenv('HERMES_T3_BIN', '/synthetic/probe')
    monkeypatch.setattr(ti, '_thread_binary', lambda: '/synthetic/probe')
    monkeypatch.setattr(ti, '_thread_clock', lambda: clock[0])
    ti._thread_capability.clear()

    def command(args, message, timeout, limit):
        assert args == ['/synthetic/probe', 'thread', 'start', '--help']
        assert (message, timeout, limit) == ('', 5, 65536)
        attempts.append(clock[0])
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(ti, '_thread_command', command)
    yield clock, attempts, answers
    ti._thread_capability.clear()


@pytest.mark.parametrize('failure', [ValueError('timeout'), OSError('cannot spawn'),
                                    ti.subprocess.TimeoutExpired('synthetic', 5)])
def test_probe_unknown_keeps_positive_and_retries_at_30(probe, failure):
    clock, attempts, answers = probe
    answers.extend([b't3 thread start --plan', failure, b't3 thread start'])
    assert ti.thread_launch_available() is True
    clock[0] += 599
    assert ti.thread_launch_available() is True
    assert len(attempts) == 1
    clock[0] += 1
    assert ti.thread_launch_available() is True
    assert ti._thread_capability['plan'] is True
    clock[0] += 29
    assert ti.thread_launch_available() is True
    assert len(attempts) == 2
    clock[0] += 1
    assert ti.thread_launch_available() is True
    assert ti._thread_capability['plan'] is False
    assert len(attempts) == 3


@pytest.mark.parametrize('failure', [ValueError('timeout'), OSError('cannot spawn'),
                                    ti.subprocess.TimeoutExpired('synthetic', 5)])
def test_probe_unknown_without_answer_retries_at_30(probe, failure):
    clock, attempts, answers = probe
    answers.extend([failure, b't3 thread start --plan'])
    assert ti.thread_launch_available() is False
    assert ti._thread_capability['plan'] is False
    clock[0] += 29
    assert ti.thread_launch_available() is False
    assert len(attempts) == 1
    clock[0] += 1
    assert ti.thread_launch_available() is True
    assert ti._thread_capability['plan'] is True
    clock[0] += 599
    assert ti.thread_launch_available() is True
    assert len(attempts) == 2


@pytest.mark.parametrize('missing', [False, True])
def test_probe_real_negative_cached_600(probe, monkeypatch, missing):
    clock, attempts, answers = probe
    answers.extend([b't3 thread start --plan', b'general usage'])
    assert ti.thread_launch_available() is True
    clock[0] += 600
    if missing:
        monkeypatch.setattr(ti, '_thread_binary', lambda: None)
    assert ti.thread_launch_available() is False
    assert ti._thread_capability['plan'] is False
    monkeypatch.setattr(ti, '_thread_binary', lambda: '/synthetic/probe')
    answers.clear()
    answers.append(b't3 thread start --plan')
    count = len(attempts)
    clock[0] += 599
    assert ti.thread_launch_available() is False
    assert len(attempts) == count
    clock[0] += 1
    assert ti.thread_launch_available() is True
    assert ti._thread_capability['plan'] is True


def test_probe_unknown_does_not_inherit_other_binary(probe, monkeypatch):
    clock, attempts, answers = probe
    answers.append(b't3 thread start --plan')
    assert ti.thread_launch_available() is True
    monkeypatch.setenv('HERMES_T3_BIN', '/synthetic/other')
    answers.append(ValueError('timeout'))
    assert ti.thread_launch_available() is False
    assert ti._thread_capability['plan'] is False


def test_probe_false_still_refuses_start(client, fake, monkeypatch):
    monkeypatch.setattr(ti, 'thread_launch_available', lambda: False)
    response = launch(client)
    assert response.status_code == 503
    assert response.json() == {'detail': 'T3 no puede crear threads en esta máquina.'}
    assert calls(fake) == []
