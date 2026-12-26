"""Batch command and kit, only against existing temporary fixtures."""
import json
from pathlib import Path

from test_task_update_cli import cli, client, tokens, integration_client
from test_task_kit import kit, provisioning, seed, install, ROOT
from test_outline_capture import creation_client
from test_task_proposals import auth


def test_catalog_and_batch(cli, tmp_path):
    catalog = json.loads(cli('catalog', '--json'))
    assert set(catalog) == {'label', 'projects', 'topics', 'horizons', 'cycle_active'}
    assert catalog['label'] in cli('catalog')
    path = tmp_path / 'batch.json'
    # A task the dashboard would create as it is: with a cycle, this week; otherwise in a listed project.
    good = {'title': 'Prepared task', **({'horizon': 'week'} if catalog['cycle_active']
                                          else {'project_id': catalog['projects'][0]['id']})}
    path.write_text(json.dumps({'title': 'CLI batch', 'tasks': [good]}))
    assert 'Lote válido' in cli('batch', '--dry-run', str(path))
    result = json.loads(cli('batch', str(path), '--for', 'dot', '--json'))
    assert result['id'].startswith('b_') and result['count'] == 1
    assert result['url'].startswith('/m#lote=')
    path.write_text(json.dumps({'title': 'CLI batch', 'tasks': [{'title': 'Unknown project',
                                                             'project_id': 'missing'}]}))
    assert '0: Proyecto desconocido' in cli('batch', '--dry-run', str(path), code=1)
    assert 'warnings' in json.loads(cli('batch', str(path), '--json'))
    # The dry run asks the dashboard: a task the operator could not create is reported, and nothing is stored.
    from dashboard import db
    conn = db.get_conn()
    conn.execute("UPDATE projects SET kind='system' WHERE slug='inbox'")
    conn.commit()
    before = conn.execute('SELECT count(*) FROM outline_task_batches').fetchone()[0]
    path.write_text(json.dumps({'title': 'CLI checked', 'tasks': [{'title': 'No project', 'horizon': 'later'}]}))
    assert '0: Ese proyecto se oculta' in cli('batch', '--dry-run', str(path), code=1)
    assert conn.execute('SELECT count(*) FROM outline_task_batches').fetchone()[0] == before
    conn.close()


def test_batch_after_apply_names_the_applied_batch(cli, client, creation_client, tmp_path):
    path = tmp_path / 'batch.json'
    path.write_text(json.dumps({'title': 'Junta del lunes', 'tasks': [
        {'title': 'Prepared task', 'horizon': 'week', 'project_id': 'capture-project'}]}))
    first = json.loads(cli('batch', str(path), '--json'))['id']
    assert client.post(f'/api/v1/task-batches/{first}/apply', headers=auth()).status_code == 201
    # The agent learns at its dry run that those tasks exist; a send is refused the same way.
    for args in (('--dry-run', str(path)), (str(path),)):
        assert first in cli('batch', *args, code=4)


def test_batch_skill_install_update(kit):
    seed(kit, ('claude', 'codex', 'opencode', 'cursor', 'omp', 'hermes', 'warp', 't3', 'zed', 'devin'))
    assert install(kit)['ok']
    source = ROOT / 'plugins' / kit.harness_name(ROOT) / 'skills/task-batch/SKILL.md'
    _, roots, _ = kit.layout(ROOT)
    for root in roots:
        target = root / 'task-batch/SKILL.md'
        assert target.read_bytes() == source.read_bytes()
        target.write_text('old')
    assert install(kit)['ok']
    for root in roots:
        assert (root / 'task-batch/SKILL.md').read_bytes() == source.read_bytes()
