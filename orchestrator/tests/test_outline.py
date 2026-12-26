import json
import time
from types import SimpleNamespace
import ast
from pathlib import Path
import uuid
import pytest
from fastapi.testclient import TestClient
from dashboard import api, db, sprints, canvas
from dashboard.outline import core, bridge

client = TestClient(api.app)


def fake_cli_run(command, **kwargs):
    task_id = "t_" + uuid.uuid4().hex[:12]
    connection = db.get_conn()
    connection.execute(
        "INSERT INTO tasks (id,title,body,assignee,status,priority,created_by,created_at,workspac"
        "e_kind,consecutive_failures,goal_mode) VALUES "
        "(?,?,?,?,'ready',99,'test',?,'scratch',0,0)",
        (
            task_id,
            command[3],
            command[command.index("--body") + 1] if "--body" in command else "",
            command[command.index("--assignee") + 1],
            int(time.time()),
        ),
    )
    sprints._log_event(connection, task_id, 'created', {'assignee': 'ricardo', 'status': 'ready'})
    connection.commit()
    connection.close()
    return SimpleNamespace(returncode=0, stdout=json.dumps({"id": task_id}), stderr="")


@pytest.fixture(autouse=True)
def personal_outline_fixture(monkeypatch):
    monkeypatch.setattr(api, "subprocess", SimpleNamespace(run=fake_cli_run))
    connection = db.get_conn()
    connection.execute("UPDATE sprints SET status='planning' WHERE status='active'")
    now = int(time.time())
    connection.execute(
        "INSERT OR REPLACE INTO sprints (id,name,status,start_date,end_date,created_at) VALUES "
        "('outline-test-cycle','Synthetic cycle','active',?,?,?)",
        (now - 3600, now + 604800, now),
    )
    for project_id, slug, kind in [
        ("outline-product", "outline-product", "product"),
        ("outline-hidden", "outline-hidden", "personal"),
    ]:
        connection.execute(
            "INSERT OR IGNORE INTO projects (id,slug,name,kind,created_at) VALUES (?,?,?,?,?)",
            (project_id, slug, slug, kind, now),
        )
    connection.commit()
    connection.close()


def create(horizon_name="week", title="Outline synthetic"):
    conn = db.get_conn()
    project = conn.execute(
        "SELECT id FROM projects WHERE archived_at IS NULL AND COALESCE(kind,'product') NOT IN "
        "('personal','system','sales') LIMIT 1"
    ).fetchone()[0]
    conn.close()
    response = client.post(
        "/api/v1/outline/tasks",
        json={"title": title, "horizon": horizon_name, "project_id": project},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert response.status_code == 201, response.text
    return response.json()["row"]


def patch(row, body, **headers):
    return client.patch("/api/v1/outline/tasks/" + row["id"], json=body, headers=headers)


def test_checklist_bytes():
    original = "intro\r\n  - [ ] first\r\nother\n* [X] second\nend"
    assert core.edit_checklist(original, {"op": "toggle", "index": 0}) == original.replace("[ ]", "[x]")
    assert core.edit_checklist(original, {"op": "rename", "index": 1, "text": "new"}) == original.replace(
        "second", "new"
    )
    assert core.edit_checklist(original, {"op": "remove", "index": 0}) == original.replace("  - [ ] first\r\n", "")


def test_text_guards_replay_and_etag():
    row = create()
    assert patch(row, {"title": "changed"}).status_code == 428
    assert patch(row, {"title": "changed"}, **{"If-Match": "999999"}).status_code == 412
    key = str(uuid.uuid4())
    headers = {"If-Match": str(row["revision"]), "Idempotency-Key": key}
    before = client.get("/api/v1/outline").headers["etag"]
    first = patch(row, {"title": "changed"}, **headers)
    assert client.get("/api/v1/outline").headers["etag"] != before
    assert first.status_code == 200, first.text
    assert patch(row, {"title": "changed"}, **headers).json() == first.json()
    assert patch(row, {"title": "different"}, **headers).status_code == 409
    r = client.get("/api/v1/outline")
    etag = r.headers["etag"]
    same = client.get("/api/v1/outline", headers={"If-None-Match": etag})
    assert same.status_code == 304 and same.content == b""
    conn = db.get_conn()
    conn.execute("UPDATE tasks SET title=? WHERE id=?", ("Direct synthetic edit", row["id"]))
    conn.commit()
    conn.close()
    changed = client.get("/api/v1/outline", headers={"If-None-Match": etag})
    assert changed.status_code == 200 and changed.headers["etag"] != etag
    assert patch(row, {"title": "mixed", "horizon": "today"}).status_code == 422
    assert patch({"id": "missing-outline"}, {"status": "done"}).status_code == 404
    conn = db.get_conn()
    conn.execute("UPDATE tasks SET archived_at=1 WHERE id=?", (row["id"],))
    conn.commit()
    conn.close()
    assert patch(row, {"status": "done"}).status_code == 409


def test_horizons_reorder_and_membership():
    row = create()
    for h in ("today", "week", "next", "later"):
        r = patch(row, {"horizon": h})
        assert r.status_code == 200, r.text
        snap, later = bridge.read()
        groups = {**snap["horizons"], "later": later}
        assert [key for key, rows in groups.items() if any((t["id"] == row["id"] for t in rows))] == [h]
        if h in ("next", "later"):
            before = client.get("/api/v1/outline").content
            assert patch(row, {"position": 0}).status_code == 422
            assert client.get("/api/v1/outline").content == before
        else:
            assert patch(row, {"position": 0}).status_code == 200
    board = sprints.get_cycle_board()
    day = canvas.get_day_plan()
    snap, later = bridge.read()
    today = {r["id"] for r in day["do"]}
    assert {r["id"] for r in snap["horizons"]["today"]} == today
    assert {r["id"] for r in snap["horizons"]["week"]} == {
        r["id"] for rows in board["columns"].values() for r in rows
    } - today
    assert {r["id"] for r in snap["horizons"]["next"]} == {r["id"] for r in board["next_week"]} - today
    assert {r["id"] for r in later} == {r["id"] for r in board["future"] + board["icebox"]} - today


def test_create_replay_and_checklist_and_focus():
    key = str(uuid.uuid4())
    body = {"title": "Synthetic replay", "horizon": "today"}
    first = client.post("/api/v1/outline/tasks", json=body, headers={"Idempotency-Key": key})
    assert first.status_code == 201, first.text
    assert client.post("/api/v1/outline/tasks", json=body, headers={"Idempotency-Key": key}).json() == first.json()
    row = first.json()["row"]
    for op in (
        {"op": "add", "text": "one"},
        {"op": "toggle", "index": 0},
        {"op": "rename", "index": 0, "text": "two"},
        {"op": "remove", "index": 0},
    ):
        r = patch(row, {"checklist": op}, **{"If-Match": str(row["revision"])})
        assert r.status_code == 200, r.text
        row = r.json()["row"]
    for focused in (True, False):
        revision = bridge.read()[0]["focus"]["revision"]
        assert patch(row, {"focused": focused, "focus_revision": revision}).status_code == 200
        assert patch(row, {"focused": not focused, "focus_revision": revision}).status_code == 409
    assert patch(row, {"status": "done"}).status_code == 200
    row = bridge.result(row["id"])["row"]
    assert patch(row, {"status": "ready"}, **{"If-Match": str(row["revision"])}).status_code == 200


def test_independence_assets():
    root = Path(__file__).parents[1] / "dashboard" / "outline"
    for file in root.glob("*.py"):
        if file.name == "bridge.py":
            continue
        for node in ast.walk(ast.parse(file.read_text())):
            if isinstance(node, ast.Import):
                assert all((not alias.name.startswith("dashboard") for alias in node.names))
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith("dashboard")
    assert (
        sum((root / "web" / f).stat().st_size for f in ("outline.js", "outline.css")) <= 185000
        and sum(len(__import__("gzip").compress((root / "web" / f).read_bytes(), 9))
                for f in ("outline.js", "outline.css")) <= 52000
    )
    assert "max-age" in client.get("/m/outline.js").headers["cache-control"]


def test_no_active_cycle_and_placement_replay():
    row = create()
    key = str(uuid.uuid4())
    first = patch(row, {"horizon": "today"}, **{"Idempotency-Key": key})
    assert first.status_code == 200
    assert patch(row, {"horizon": "today"}, **{"Idempotency-Key": key}).json() == first.json()
    conn = db.get_conn()
    active = [r[0] for r in conn.execute("SELECT id FROM sprints WHERE status='active'")]
    conn.execute("UPDATE sprints SET status='planning' WHERE status='active'")
    conn.commit()
    try:
        assert patch(row, {"horizon": "week"}).status_code == 409
    finally:
        for cid in active:
            conn.execute("UPDATE sprints SET status='active' WHERE id=?", (cid,))
        conn.commit()
        conn.close()


def test_projects_and_hidden_create():
    snap = client.get("/api/v1/outline").json()
    conn = db.get_conn()
    assert snap["projects"] == [
        dict(r) for r in conn.execute("SELECT id,name,repo_path FROM projects WHERE archived_at IS NULL ORDER BY name")
    ]
    assert snap["default_project_id"] == conn.execute("SELECT id FROM projects WHERE slug='inbox'").fetchone()[0]
    project = conn.execute(
        "SELECT id FROM projects WHERE archived_at IS NULL AND COALESCE(kind,'product') NOT IN "
        "('personal','system','sales') LIMIT 1"
    ).fetchone()[0]
    response = client.post(
        "/api/v1/outline/tasks", json={"title": "Explicit project test", "horizon": "later", "project_id": project}
    )
    assert response.status_code == 201, response.text
    assert (
        conn.execute("SELECT project_id FROM tasks WHERE id=?", (response.json()["row"]["id"],)).fetchone()[0]
        == project
    )
    hidden = [
        r[0]
        for r in conn.execute(
            "SELECT id FROM projects WHERE archived_at IS NULL AND kind IN ('personal','system','sales')"
        )
    ]
    assert hidden
    for h in ("next", "later"):
        for pid in hidden + [None, "missing-project"]:
            before = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
            body = {"title": "Must not be saved", "horizon": h}
            if pid:
                body["project_id"] = pid
            assert client.post("/api/v1/outline/tasks", json=body).status_code == 422
            assert conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == before
    default = client.post("/api/v1/outline/tasks", json={"title": "Native default", "horizon": "week"})
    assert default.status_code == 201
    assert (
        conn.execute("SELECT project_id FROM tasks WHERE id=?", (default.json()["row"]["id"],)).fetchone()[0]
        == snap["default_project_id"]
    )
    assert "t3code://thread" not in (Path(__file__).parents[1] / "dashboard/outline/web/outline.js").read_text()
    conn.close()


def test_personal_outline_auth(monkeypatch):
    token = uuid.uuid4().hex
    monkeypatch.setattr(api, "_DASH_TOKEN", token)
    monkeypatch.delenv("TESTING", raising=False)
    anonymous = TestClient(api.app)
    assert anonymous.get("/api/v1/outline").json()["can_write"] is False
    assert anonymous.get("/api/v1/outline", headers={"Tailscale-User-Login": "operator"}).json()["can_write"] is False
    assert anonymous.get("/api/v1/outline", headers={"Authorization": "Bearer " + token}).json()["can_write"] is True
    anonymous.cookies.set(api._SESSION_COOKIE, api._dashboard_session_value())
    assert anonymous.get("/api/v1/outline").json()["can_write"] is True
    assert anonymous.post("/api/v1/outline/tasks", json={"title": "refused", "horizon": "week"}).status_code == 401


def test_outline_is_installed_before_the_server_starts():
    """`python -m dashboard.api` blocks in uvicorn.run inside the __main__ guard,
    so a call placed after that guard never runs in the deployed service."""
    import ast
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / "dashboard" / "api.py"
    statements = ast.parse(source.read_text()).body
    guard_line = next(
        node.lineno
        for node in statements
        if isinstance(node, ast.If) and "__main__" in ast.unparse(node.test)
    )
    install_line = next(
        node.lineno
        for node in statements
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and getattr(node.value.func, "id", "") == "install_outline"
    )
    assert install_line < guard_line


@pytest.fixture
def outline_topics():
    conn = db.get_conn()
    prefix = 'outline-topic-' + uuid.uuid4().hex
    topics = [(prefix + str(i), name) for i, name in enumerate(('beta', 'Alpha', 'alpha', 'Archived'))]
    for i, (tid, name) in enumerate(topics):
        conn.execute(
            'INSERT INTO dashboard_topics(id,name,created_at,updated_at,revision,archived_at) '
            'VALUES(?,?,1,1,1,?)', (tid, name, 1 if i == 3 else None),
        )
    conn.commit()
    conn.close()
    return topics


@pytest.mark.parametrize('horizon_name', ['today', 'week', 'next', 'later'])
def test_topic_fields_in_every_horizon(outline_topics, horizon_name):
    row = create(horizon_name)
    conn = db.get_conn()
    pid = conn.execute('SELECT project_id FROM tasks WHERE id=?', (row['id'],)).fetchone()[0]
    for topic_id, expected in ((outline_topics[0][0], outline_topics[0][0]),
                               (outline_topics[3][0], None), (None, None)):
        conn.execute(
            'INSERT INTO dashboard_task_meta(task_id,topic_id,revision,updated_at) VALUES(?,?,1,1) '
            'ON CONFLICT(task_id) DO UPDATE SET topic_id=excluded.topic_id', (row['id'], topic_id),
        )
        conn.commit()
        snap = client.get('/api/v1/outline').json()
        rows = (client.get('/api/v1/outline/later?limit=100').json()['rows']
                if horizon_name == 'later' else snap['horizons'][horizon_name])
        actual = next(r for r in rows if r['id'] == row['id'])
        assert actual['project_id'] == pid
        assert actual['topic_id'] == expected
    conn.close()


def test_topic_list_and_etags(outline_topics):
    row = create('week')
    conn = db.get_conn()
    first = client.get('/api/v1/outline')
    expected = [dict(r) for r in conn.execute('SELECT id,name FROM dashboard_topics WHERE archived_at IS NULL')]
    expected.sort(key=lambda r: (r['name'].casefold(), r['id']))
    assert first.json()['topics'] == expected
    conn.execute('UPDATE dashboard_topics SET name=? WHERE id=?', ('Renamed', outline_topics[0][0]))
    conn.commit()
    renamed = client.get('/api/v1/outline', headers={'If-None-Match': first.headers['etag']})
    assert renamed.status_code == 200 and renamed.headers['etag'] != first.headers['etag']
    assert client.get('/api/v1/outline', headers={'If-None-Match': renamed.headers['etag']}).status_code == 304
    conn.execute(
        'INSERT INTO dashboard_task_meta(task_id,topic_id,revision,updated_at) VALUES(?,?,1,1) '
        'ON CONFLICT(task_id) DO UPDATE SET topic_id=excluded.topic_id', (row['id'], outline_topics[1][0]),
    )
    conn.commit()
    changed = client.get('/api/v1/outline', headers={'If-None-Match': renamed.headers['etag']})
    assert changed.status_code == 200 and changed.headers['etag'] != renamed.headers['etag']
    assert client.get('/api/v1/outline', headers={'If-None-Match': changed.headers['etag']}).status_code == 304
    conn.execute('UPDATE dashboard_topics SET archived_at=1')
    conn.commit()
    assert client.get('/api/v1/outline').json()['topics'] == []
    conn.close()


@pytest.mark.parametrize('explicit_project', [False, True])
def test_create_topic_and_replay(outline_topics, explicit_project):
    conn = db.get_conn()
    pid = (conn.execute("SELECT id FROM projects WHERE archived_at IS NULL AND kind='product' LIMIT 1")
           if explicit_project else conn.execute("SELECT id FROM projects WHERE slug='inbox'")).fetchone()[0]
    body = {'title': 'Topic create ' + uuid.uuid4().hex, 'horizon': 'week', 'topic_id': outline_topics[0][0]}
    if explicit_project:
        body['project_id'] = pid
    headers = {'Idempotency-Key': str(uuid.uuid4())}
    before = conn.execute('SELECT COUNT(*) FROM tasks').fetchone()[0]
    first = client.post('/api/v1/outline/tasks', json=body, headers=headers)
    assert first.status_code == 201, first.text
    row = first.json()['row']
    assert row['topic_id'] == body['topic_id'] and row['project_id'] == pid
    saved_topic = conn.execute(
        'SELECT topic_id FROM dashboard_task_meta WHERE task_id=?', (row['id'],)
    ).fetchone()[0]
    assert saved_topic == body['topic_id']
    conn.execute('UPDATE dashboard_topics SET archived_at=1 WHERE id=?', (body['topic_id'],))
    conn.commit()
    assert client.post('/api/v1/outline/tasks', json=body, headers=headers).json() == first.json()
    assert conn.execute('SELECT COUNT(*) FROM tasks').fetchone()[0] == before + 1
    conn.close()


@pytest.mark.parametrize('topic_index', [None, 3])
def test_create_invalid_topic_is_atomic(outline_topics, topic_index):
    conn = db.get_conn()
    before = conn.execute('SELECT COUNT(*) FROM tasks').fetchone()[0]
    tid = 'missing-topic' if topic_index is None else outline_topics[topic_index][0]
    response = client.post(
        '/api/v1/outline/tasks', json={'title': 'Invalid topic', 'horizon': 'week', 'topic_id': tid}
    )
    assert response.status_code == 422
    assert conn.execute('SELECT COUNT(*) FROM tasks').fetchone()[0] == before
    conn.close()


def test_create_without_topic_fields():
    row = create('week')
    assert row['topic_id'] is None
    conn = db.get_conn()
    assert row['project_id'] == conn.execute('SELECT project_id FROM tasks WHERE id=?', (row['id'],)).fetchone()[0]
    assert set(row) == {'id', 'title', 'status', 'revision', 'due_date', 'project', 'checklist',
                        'starred', 'focused', 'links', 'project_id', 'topic_id', 'proposal'}
    conn.close()


@pytest.mark.parametrize('with_topic', [False, True])
def test_capture_creation_event_parity(outline_topics, with_topic):
    body = {'title': 'Capture event parity', 'horizon': 'week'}
    if with_topic:
        body['topic_id'] = outline_topics[0][0]
    ids = []
    for fields in ({}, {'description': 'Captured', 'checklist': ['Step'], 'starred': True}):
        response = client.post('/api/v1/outline/tasks', json={**body, **fields})
        assert response.status_code == 201, response.text
        ids.append(response.json()['row']['id'])
    conn = db.get_conn()
    try:
        events = [list(conn.execute(
            "SELECT kind,payload FROM task_events WHERE task_id=? AND kind='created'", (tid,)
        )) for tid in ids]
        assert events[0] and events[1]
        assert [tuple(r) for r in events[0]] == [tuple(r) for r in events[1]]
    finally:
        conn.close()
