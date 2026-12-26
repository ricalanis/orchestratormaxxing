"""Peer CORS boundaries with production authentication, on fixture databases only."""
import json
import sqlite3
import time
import uuid
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from dashboard import api, db, sprints

ORIGIN = "https://peer.example.test:5555"
METHODS = "GET, POST, PATCH, PUT"
HEADERS = "Content-Type, If-Match, If-None-Match, Idempotency-Key, X-Hermes-CSRF"
PATHS = ["/api/v1/outline", "/api/v1/outline/tasks/x", "/api/v1/tasks", "/api/v1/tasks/x",
         "/api/v1/topics", "/api/v1/topics/x", "/api/v1/current-focus", "/api/tasks/x/project"]


def fake_cli_run(command, **kwargs):
    """Personal task creation uses a CLI; keep its writes inside this test DB."""
    assert command[1:3] == ["kanban", "create"]
    task_id = "t_" + uuid.uuid4().hex[:12]
    connection = db.get_conn()
    try:
        connection.execute(
            "INSERT INTO tasks (id,title,body,assignee,status,priority,created_by,created_at,"
            "workspace_kind,consecutive_failures,goal_mode) VALUES "
            "(?,?,?,?,'ready',99,'test',?,'scratch',0,0)",
            (task_id, command[3], command[command.index("--body") + 1] if "--body" in command else "",
             command[command.index("--assignee") + 1], int(time.time())),
        )
        connection.commit()
    finally:
        connection.close()
    return SimpleNamespace(returncode=0, stdout=json.dumps({"id": task_id}), stderr="")


@pytest.fixture
def peer_database(monkeypatch, tmp_path):
    """Copy the session fixture so neither requests nor sprint setup can leak."""
    isolated = tmp_path / "peer.db"
    source = db.get_conn()
    destination = sqlite3.connect(isolated)
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()
    monkeypatch.setenv("HERMES_KANBAN_DB", str(isolated))
    monkeypatch.setattr(db, "KANBAN_DB", isolated)
    monkeypatch.setattr(sprints, "KANBAN_DB", isolated)
    # Replace the API's binding, not the process-wide subprocess module.
    monkeypatch.setattr(api, "subprocess", SimpleNamespace(run=fake_cli_run))


@pytest.fixture
def make_client(monkeypatch, peer_database):
    monkeypatch.delenv("TESTING", raising=False)
    monkeypatch.setattr(api, "_DASH_TOKEN", "peer-test-token")
    def make(peer=ORIGIN):
        monkeypatch.setenv("HERMES_OUTLINE_PEER_URL", peer)
        app = FastAPI()
        app.router = api.app.router
        app.user_middleware = list(api.app.user_middleware)
        return TestClient(app, base_url="https://local.example.test", follow_redirects=False)
    return make


def cors(response):
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "origin" in [v.strip().lower() for v in response.headers["vary"].split(",")]


def no_cors(response):
    assert not any(k.startswith("access-control-") for k in response.headers)


def preflight(client, path="/api/v1/outline", origin=ORIGIN, method="PATCH", headers=HEADERS):
    return client.options(path, headers={"Origin": origin, "Access-Control-Request-Method": method,
                                         "Access-Control-Request-Headers": headers})


def test_capture_similar_preflight(make_client):
    client = make_client()
    path = '/api/v1/outline/capture/similar'
    response = preflight(client, path, method='POST', headers='Content-Type, X-Hermes-CSRF')
    assert response.status_code == 204
    cors(response)
    no_cors(preflight(client, path, origin='https://other.example.test', method='POST',
                      headers='Content-Type, X-Hermes-CSRF'))


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("method", METHODS.split(", "))
def test_preflight(make_client, path, method):
    response = preflight(make_client(), path, method=method)
    assert response.status_code == 204
    cors(response)
    assert response.headers["access-control-allow-methods"] == METHODS
    assert response.headers["access-control-allow-headers"] == HEADERS
    assert response.headers["access-control-max-age"] == "600"
    assert response.headers["vary"] == "Origin"
    assert response.content == b""


@pytest.mark.parametrize("origin", ["https://evil.example.test:5555", "https://peer.example.test",
    "http://peer.example.test:5555", "https://peer.example.test:5555.evil.test", "null"])
def test_other_origins(make_client, origin):
    client = make_client()
    no_cors(preflight(client, origin=origin))
    no_cors(client.get("/api/v1/outline", headers={"Origin": origin}))


@pytest.mark.parametrize("path", ["/api/tasks", "/api/sprint-editor", "/login", "/m", "/api/usage",
    "/api/v1/current-focus/x", "/api/v1/tasks-extra", "/api/tasks/x/project/extra"])
def test_other_paths(make_client, path):
    client = make_client()
    no_cors(preflight(client, path))
    no_cors(client.get(path, headers={"Origin": ORIGIN}))


def test_denied_preflights(make_client):
    client = make_client()
    for method, headers in [("DELETE", HEADERS), ("PATCH", "Authorization"), ("PATCH", "X-Unknown")]:
        response = preflight(client, method=method, headers=headers)
        assert response.status_code == 400
        assert response.headers["vary"] == "Origin"
        no_cors(response)
    no_cors(client.options("/api/v1/outline", headers={"Origin": ORIGIN}))


def test_outline_etag_and_vary(make_client):
    client = make_client()
    response = client.get("/api/v1/outline", headers={"Origin": ORIGIN})
    assert response.status_code == 200
    cors(response)
    assert response.headers["access-control-expose-headers"] == "ETag"
    assert {v.strip().lower() for v in response.headers["vary"].split(",")} >= {"cookie", "authorization", "origin"}
    response = client.get("/api/v1/outline", headers={"Origin": ORIGIN, "If-None-Match": response.headers["etag"]})
    assert response.status_code == 304
    cors(response)
    assert response.headers["access-control-expose-headers"] == "ETag"


@pytest.mark.parametrize("origin", [ORIGIN, None])
def test_session_writes(make_client, origin):
    client = make_client()
    conn = db.get_conn()
    conn.execute("UPDATE sprints SET status='planning' WHERE status='active'")
    conn.execute("INSERT INTO sprints(id,name,status,start_date,end_date,created_at) "
                 "VALUES(?,?,'active',0,9999999999,0)", (uuid.uuid4().hex, "Peer test"))
    conn.commit()
    conn.close()
    headers = {"Origin": origin} if origin else {}
    body = {"task_id": None, "focused": False, "revision": 999999999}
    denied = client.put("/api/v1/current-focus", json=body, headers={**headers, "X-Hermes-CSRF": "1"})
    assert denied.status_code == 401
    (cors if origin else no_cors)(denied)
    login = client.post("/login", data={"token": "peer-test-token"})
    assert login.status_code == 303
    for flag in ["HttpOnly", "Secure", "SameSite=strict"]:
        assert flag in login.headers["set-cookie"]
    denied = client.put("/api/v1/current-focus", json=body, headers=headers)
    assert denied.status_code == 401
    (cors if origin else no_cors)(denied)
    stale = client.put("/api/v1/current-focus", json=body, headers={**headers, "X-Hermes-CSRF": "1"})
    assert stale.status_code == 409
    (cors if origin else no_cors)(stale)
    created = client.post("/api/v1/outline/tasks", json={"title": "Peer " + uuid.uuid4().hex, "horizon": "week"},
                          headers={**headers, "X-Hermes-CSRF": "1"})
    assert created.status_code == 201, created.text
    (cors if origin else no_cors)(created)
    row = created.json()["row"]
    changed = client.patch("/api/v1/outline/tasks/" + row["id"], json={"title": "Peer changed"},
                           headers={**headers, "X-Hermes-CSRF": "1", "If-Match": str(row["revision"])})
    assert changed.status_code == 200, changed.text
    (cors if origin else no_cors)(changed)


@pytest.mark.parametrize("peer", ["", None])
def test_disabled_and_no_origin(make_client, monkeypatch, peer):
    if peer is None:
        client = make_client("")
        monkeypatch.delenv("HERMES_OUTLINE_PEER_URL")
    else:
        client = make_client(peer)
    for path in PATHS:
        no_cors(preflight(client, path))
    assert preflight(client).status_code == 405
    no_cors(client.get("/api/v1/outline", headers={"Origin": ORIGIN}))
    enabled = make_client()
    no_cors(enabled.get("/api/v1/outline"))


def test_peer_comment_delete_only_with_session_and_csrf(make_client):
    client = make_client()
    path = "/api/comments/123456789"
    response = preflight(client, path, method="DELETE")
    assert response.status_code == 204
    cors(response)
    assert response.headers["access-control-allow-methods"] == "DELETE"
    for method in ("GET", "POST", "PATCH", "PUT"):
        response = preflight(client, path, method=method)
        assert response.status_code == 400
        no_cors(response)
    for denied in ("/api/v1/tasks/x", "/api/comments/123/extra", "/api/comments", "/api/tasks/x/comments"):
        no_cors(preflight(client, denied, method="DELETE"))
    denied = client.delete(path, headers={"Origin": ORIGIN, "X-Hermes-CSRF": "1"})
    assert denied.status_code == 401
    cors(denied)
    assert client.post("/login", data={"token": "peer-test-token"}).status_code == 303
    assert client.delete(path, headers={"Origin": ORIGIN}).status_code == 401
    allowed = client.delete(path, headers={"Origin": ORIGIN, "X-Hermes-CSRF": "1"})
    assert allowed.status_code == 404
    cors(allowed)


def test_peer_base_path_derives_origin(make_client):
    cors(preflight(make_client(ORIGIN + "/m?tab=tasks")))


@pytest.mark.parametrize("peer", ["null", "*", "ftp://peer.example.test", "https://user@peer.example.test",
                                  "https://peer.example.test:bad", "https://peer.example.test\\evil.test"])
def test_invalid_configuration_fails_closed(make_client, peer):
    no_cors(preflight(make_client(peer)))


def test_header_case_and_duplicate_origin(make_client):
    client = make_client()
    assert preflight(client, headers="content-type, X-HERMES-CSRF").status_code == 204
    response = client.options("/api/v1/outline", headers=[("Origin", ORIGIN), ("Origin", ORIGIN),
                              ("Access-Control-Request-Method", "GET")])
    no_cors(response)
    no_cors(client.delete("/api/v1/outline/tasks/missing", headers={"Origin": ORIGIN}))
