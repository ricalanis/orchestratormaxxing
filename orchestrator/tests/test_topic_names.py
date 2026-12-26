"""Topic route policy on an in-memory database; never imports a host dashboard."""
import ast
import sqlite3
from pathlib import Path
from types import SimpleNamespace
import uuid

import pytest
from fastapi import HTTPException


@pytest.fixture
def routes():
    source = Path(__file__).parents[1] / 'dashboard/task_integration.py'
    tree = ast.parse(source.read_text())
    names = {'create_topic', '_change_topic', '_require_unique_topic_name'}
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    for node in nodes:
        node.decorator_list = []
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    conn.execute('CREATE TABLE dashboard_topics '
                 '(id TEXT,name TEXT,created_at INT,updated_at INT,revision INT,archived_at INT)')
    conn.executemany('INSERT INTO dashboard_topics VALUES(?,?,1,1,1,?)', [
        ('a', 'Straße', None), ('b', 'Second', None), ('old', 'Archived', 1)])

    class Write:
        def __init__(self, *args):
            self.conn = conn
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def replay(self):
            return None
        def finish(self, value, status=200):
            return value

    ns = dict(_Write=Write, HTTPException=HTTPException, uuid=uuid, _now=lambda: 2,
              _topic=lambda c, id: c.execute('SELECT * FROM dashboard_topics WHERE id=?', (id,)).fetchone(),
              _topic_record=dict, _require_revision=lambda *a: None,
              sprint_editor=SimpleNamespace(touch_outline=lambda *a, **k: None))
    future = ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0)
    module = ast.fix_missing_locations(ast.Module(body=[future, *nodes], type_ignores=[]))
    exec(compile(module, str(source), 'exec'), ns)
    yield ns, conn
    conn.close()


@pytest.mark.parametrize('verb', ['create', 'rename'])
@pytest.mark.parametrize('name', ['Straße', 'STRASSE', '  strasse  '])
def test_duplicate_active_name(routes, verb, name):
    ns, conn = routes
    before = list(conn.execute('SELECT * FROM dashboard_topics'))
    with pytest.raises(HTTPException) as error:
        if verb == 'create':
            ns['create_topic'](SimpleNamespace(name=name, position=None), None, 'key')
        else:
            ns['_change_topic'](None, 'b', SimpleNamespace(name=name, archived=None), '1', None)
    assert error.value.status_code == 409
    assert error.value.detail == 'Ya existe un topic con ese nombre.'
    assert list(conn.execute('SELECT * FROM dashboard_topics')) == before


@pytest.mark.parametrize('verb', ['create', 'rename'])
def test_archived_namesake_allowed(routes, verb):
    ns, _ = routes
    if verb == 'create':
        ns['create_topic'](SimpleNamespace(name='Archived', position=None), None, 'key')
    else:
        ns['_change_topic'](None, 'b', SimpleNamespace(name='Archived', archived=None), '1', None)


def test_same_topic_keeps_own_name(routes):
    ns, _ = routes
    ns['_change_topic'](None, 'a', SimpleNamespace(name=' STRASSE ', archived=None), '1', None)


def test_archive_existing_duplicate_is_allowed(routes):
    ns, conn = routes
    conn.execute("UPDATE dashboard_topics SET name='Straße' WHERE id='b'")
    ns['_change_topic'](None, 'b', SimpleNamespace(name=None, archived=True), '1', None)
