"""Proposal contract and agent boundary tests; synthetic rows and temporary credentials only."""
import asyncio
import importlib
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_task_integration import client as integration_client
from dashboard import api, db
from dashboard.outline import bridge


@pytest.fixture
def client(integration_client, monkeypatch, tmp_path):
    from dashboard.outline import proposals
    monkeypatch.setattr(api, "_DASH_TOKEN", "operator-test")
    monkeypatch.setattr(bridge, "agent_token_path", lambda: tmp_path / "agent-tokens.json")
    monkeypatch.delenv("TESTING", raising=False)
    conn = db.get_conn()
    proposals.ensure_schema(conn)
    conn.commit()
    conn.close()
    yield integration_client


@pytest.fixture
def tokens(client):
    from dashboard.outline import proposals
    return {name: proposals.issue_token(bridge.agent_token_path(), name)
            for name in ("codex@sun", "claude@sun")}


def auth(token="operator-test"):
    return {"Authorization": "Bearer " + token}


def propose(client, token="operator-test", task="int-a", status="review", **extra):
    return client.post(f"/api/v1/tasks/{task}/proposals",
                       json={"status": status, "reason": "La tarea está lista para revisar.", **extra},
                       headers=auth(token))


def history(client, task="int-a"):
    response = client.get(f"/api/v1/tasks/{task}/proposals")
    assert response.status_code == 200, response.text
    return response.json()["proposals"]


def test_http_lifecycle_signature_last_wins(client, tokens):
    first = propose(client, tokens["codex@sun"], author="forged",
                    origin={"on_behalf_of": "dot", "machine": "ubuntu"})
    assert first.status_code == 201, first.text
    first = first.json()
    assert first["author"] == "codex@sun"
    assert first["state"] == "open" and first["task_status_when_proposed"] == "ready"
    assert first["resolved_at"] is first["resolved_by"] is None
    assert first["origin"]["on_behalf_of"] == "dot"
    assert client.get("/api/v1/tasks/int-a").json()["native_status"] == "ready"
    second = propose(client, tokens["claude@sun"], status="blocked").json()
    rows = history(client)
    assert [r["id"] for r in rows[:2]] == [second["id"], first["id"]]
    assert rows[1]["state"] == "superseded" and rows[1]["resolved_by"] == "claude@sun"
    listing = client.get("/api/v1/proposals?state=open").json()
    assert listing["count"] == len(listing["proposals"])
    assert first["id"] not in {r["id"] for r in listing["proposals"]}
    assert client.post(f'/api/v1/proposals/{first["id"]}/apply', headers=auth()).status_code == 409
    endpoint = f'/api/v1/proposals/{second["id"]}'
    for action in ("apply", "dismiss", "reopen"):
        assert client.post(endpoint + "/" + action, headers=auth(tokens["codex@sun"])).status_code == 403
        assert client.post(endpoint + "/" + action).status_code == 401
    applied = client.post(endpoint + "/apply", headers=auth())
    assert applied.status_code == 200 and applied.json()["state"] == "applied"
    assert client.get("/api/v1/tasks/int-a").json()["native_status"] == "blocked"
    assert client.post(endpoint + "/apply", headers=auth()).status_code == 409
    assert client.post(endpoint + "/dismiss", headers=auth()).status_code == 409
    assert client.post(endpoint + "/reopen", headers=auth()).status_code == 200
    assert client.post(endpoint + "/dismiss", headers=auth()).json()["state"] == "dismissed"
    assert client.post(endpoint + "/reopen", headers=auth()).status_code == 200
    client.post(endpoint + "/dismiss", headers=auth())
    propose(client)
    assert client.post(endpoint + "/reopen", headers=auth()).status_code == 409


@pytest.mark.parametrize("status", ["ready", "in_progress", "blocked", "review", "done", "cancelled"])
def test_allowed_statuses(client, status):
    result = propose(client, task="int-b" if status == "ready" else "int-a", status=status)
    assert result.status_code == 201, result.text


@pytest.mark.parametrize("extra", [
    {"status": "backlog"}, {"status": "rejected"}, {"status": "wat"},
    {"reason": ""}, {"reason": " "}, {"reason": "a" * 281}, {"reason": None},
    {"reason": "Una. Dos. Tres."}, {"origin": {"on_behalf_of": "bad/name"}},
    {"origin": {"on_behalf_of": "x" * 41}}, {"origin": {"on_behalf_of": 2}},
])
def test_validation(client, extra):
    assert propose(client, **extra).status_code == 422


def test_unknown_and_unauthenticated(client):
    assert propose(client, task="unknown").status_code == 404
    assert propose(client, status="ready").status_code == 409
    assert client.post("/api/v1/tasks/int-a/proposals", json={}).status_code == 401
    assert propose(client, token="invalid").status_code == 401
    for action in ("apply", "dismiss", "reopen"):
        assert client.post("/api/v1/proposals/missing/" + action, headers=auth()).status_code == 404


def test_comments_and_operator_delete(client, tokens):
    response = client.post("/api/tasks/int-a/comments",
                           json={"body": "Listo.", "author": "forged"}, headers=auth(tokens["codex@sun"]))
    assert response.status_code == 200, response.text
    comment = response.json()["comment"]
    assert comment["author"] == "codex@sun"
    assert client.get("/api/tasks/int-a/comments").status_code == 200
    route = f'/api/comments/{comment["id"]}'
    assert client.delete(route, headers=auth(tokens["codex@sun"])).status_code == 403
    assert client.delete(route, headers=auth()).status_code == 200
    operator = client.post("/api/tasks/int-a/comments",
                           json={"body": "Bien.", "author": "operator-label"}, headers=auth()).json()
    assert operator["comment"]["author"] == "operator-label"


def test_agent_denied_on_every_other_write(client, tokens):
    allowed = {("POST", "/api/tasks/{task_id}/comments"), ("POST", "/api/v1/tasks/{task_id}/proposals"),
               ("POST", "/api/v1/agent/task-batches")}
    for route in api.app.routes:
        for method in getattr(route, "methods", set()) & {"POST", "PUT", "PATCH", "DELETE"}:
            if not route.path.startswith("/api/") or (method, route.path) in allowed:
                continue
            path = route.path
            import re
            path = re.sub(r"\{[^}]+\}", "int-a", path)
            response = client.request(method, path, json={}, headers=auth(tokens["codex@sun"]))
            assert response.status_code == 403, (method, path, response.status_code)


@pytest.mark.parametrize("writer", ["outline", "integration", "complete", "mcp", "sql"])
@pytest.mark.parametrize("matches", [True, False])
def test_every_status_writer_closes_proposal(client, writer, matches, monkeypatch):
    task = "int-b"
    target = "done" if writer == "complete" else "blocked"
    proposed = target if matches else "review"
    p = propose(client, task=task, status=proposed).json()
    if writer in ("outline", "integration"):
        route = "outline/tasks" if writer == "outline" else "tasks"
        revision = client.get(f"/api/v1/tasks/{task}").json()["revision"]
        response = client.patch(f"/api/v1/{route}/{task}", json={"status": target},
                                headers={**auth(), "If-Match": str(revision)})
        assert response.status_code == 200, response.text
    elif writer == "complete":
        assert client.put(f"/api/v1/tasks/{task}/conversation-links",
                          json={"environment_id": "test", "thread_id": "test", "role": "active"},
                          headers=auth()).status_code == 200
        revision = client.get(f"/api/v1/tasks/{task}").json()["revision"]
        response = client.post(f"/api/v1/tasks/{task}/complete",
                               json={"environment_id": "test", "thread_id": "test"},
                               headers={**auth(), "If-Match": str(revision)})
        assert response.status_code == 200, response.text
    elif writer == "mcp":
        mcp = importlib.import_module("mcp_server")
        monkeypatch.setattr(mcp, "_sprints", importlib.import_module("dashboard.sprints"))
        monkeypatch.setattr(mcp, "_LOOP_OK", True)
        result = json.loads(mcp.tool_update_task_status({"task_id": task, "status": target}))
        assert "error" not in result, result
    else:
        conn = db.get_conn()
        conn.execute("UPDATE tasks SET status=? WHERE id=?", (target, task))
        conn.commit()
        conn.close()
    row = next(r for r in history(client, task) if r["id"] == p["id"])
    assert row["state"] == ("applied" if matches else "superseded")
    assert row["resolved_at"] and row["resolved_by"]


def identity_rpc(name, **arguments):
    return {"jsonrpc": "2.0", "id": 33, "method": "tools/call",
            "params": {"name": name, "arguments": {"task_id": "int-a", **arguments}}}


@pytest.fixture
def identity_mcp(client, monkeypatch):
    mcp = importlib.import_module("mcp_server")
    monkeypatch.setenv("HERMES_AGENT_NAME", "hermes@sun")
    monkeypatch.setattr(mcp, "ACTIVE_SCOPE", "privileged")
    monkeypatch.setattr(mcp, "_record_tool_call", lambda *a: None, raising=False)
    monkeypatch.setattr(mcp, "_refresh_grokbot_tool", lambda: None, raising=False)
    return mcp


def test_mcp_declared_identity(identity_mcp, client):
    mcp = identity_mcp
    comment = json.loads(mcp.tool_comment_task(
        {"task_id": "int-a", "comment": "Listo.", "agent": "  Claude@Sun  "}))
    assert comment["comment"]["author"] == "claude@sun"
    assert "origin" not in comment["comment"]
    proposal = json.loads(mcp.tool_propose_task_status(
        {"task_id": "int-a", "status": "review", "reason": "Lista.", "agent": "  Claude@Sun  ",
         "origin": {"on_behalf_of": "dot"}}))
    assert proposal["author"] == "claude@sun"
    assert proposal["origin"] == {"declared": True, "on_behalf_of": "dot"}
    legacy = json.loads(mcp.tool_propose_task_status(
        {"task_id": "int-a", "status": "blocked", "reason": "Falta ayuda."}))
    assert legacy["author"] == "hermes@sun"
    assert "declared" not in (legacy["origin"] or {})
    comment = json.loads(mcp.tool_comment_task({"task_id": "int-a", "comment": "Bien."}))
    assert comment["comment"]["author"] == "hermes@sun"


@pytest.mark.parametrize("agent", [
    "", "x", "x" * 41, "two words", "OPERATOR_NAME", "Operator", "operador", "tu", "tú",
    "-agent", "agent/name", None, 42,
])
@pytest.mark.parametrize("tool", ["comment_task", "propose_task_status"])
def test_mcp_rejected_identity_writes_nothing(identity_mcp, client, agent, tool):
    if agent == "OPERATOR_NAME":
        agent = api.CommentCreate.model_fields["author"].default.upper()
    before_comments = client.get("/api/tasks/int-a/comments").json()
    before_proposals = history(client)
    reply = identity_mcp.handle_request(identity_rpc(
        tool, agent=agent, comment="Listo.", status="review", reason="Lista."))
    assert reply["result"]["isError"] is True
    error = json.loads(reply["result"]["content"][0]["text"])["error"]
    assert "2" in error and "40" in error and "a-z" in error
    assert client.get("/api/tasks/int-a/comments").json() == before_comments
    assert history(client) == before_proposals


@pytest.mark.parametrize("agent", ["a2", "a" * 40, "t3:codex@sun", "task.ops-1_test"])
def test_mcp_identity_valid_boundaries(identity_mcp, agent):
    result = json.loads(identity_mcp.tool_comment_task(
        {"task_id": "int-a", "comment": "Listo.", "agent": agent}))
    assert result["comment"]["author"] == agent


@pytest.mark.parametrize("behalf", [None, "dot"])
def test_mcp_token_overrides_declared_identity(identity_mcp, client, tokens, monkeypatch, behalf):
    sse = importlib.import_module("mcp_sse_server")
    monkeypatch.setattr(sse, "_configured_token", lambda: "transport-test")
    monkeypatch.setattr(sse, "_RATE_LIMIT", 10000)
    origin = {"on_behalf_of": behalf} if behalf else {}
    with TestClient(sse.app) as remote:
        reply = remote.post("/mcp", headers=auth(tokens["codex@sun"]), json=identity_rpc(
            "propose_task_status", agent="task-ops", status="review", reason="Lista.", origin=origin))
        assert reply.status_code == 200
        proposal = json.loads(reply.json()["result"]["content"][0]["text"])
        assert proposal["author"] == "codex@sun"
        assert proposal["origin"]["on_behalf_of"] == (behalf or "task-ops")
        assert "declared" not in proposal["origin"]
        reply = remote.post("/mcp", headers=auth(tokens["codex@sun"]), json=identity_rpc(
            "comment_task", agent="task-ops", comment="Listo."))
        comment = json.loads(reply.json()["result"]["content"][0]["text"])
        assert comment["comment"]["author"] == "codex@sun"
        reply = remote.post("/mcp", headers=auth(tokens["codex@sun"]), json=identity_rpc(
            "propose_task_status", agent="codex@sun", status="blocked", reason="Falta ayuda."))
        proposal = json.loads(reply.json()["result"]["content"][0]["text"])
        assert not proposal["origin"]


def test_http_ignores_agent_body(client, tokens):
    proposal = propose(client, tokens["codex@sun"], agent="Operator").json()
    assert proposal["author"] == "codex@sun"
    assert not proposal["origin"]
    result = client.post("/api/tasks/int-a/comments", headers=auth(tokens["codex@sun"]),
                         json={"body": "Lista.", "agent": "Operator", "author": "forged"})
    assert result.status_code == 200
    assert client.get("/api/tasks/int-a/comments").json()["comments"][-1]["author"] == "codex@sun"


def test_mcp_identity_schema(identity_mcp):
    for name in ("comment_task", "propose_task_status"):
        tool = next(t for t in identity_mcp.TOOLS if t["name"] == name)
        assert tool["inputSchema"]["properties"]["agent"]["type"] == "string"
        assert "agent" not in tool["inputSchema"].get("required", [])
        assert "own name" in tool["description"]


def test_mcp_declared_marker_is_server_owned(identity_mcp, client, tokens, monkeypatch):
    args = {"task_id": "int-a", "status": "review", "reason": "Lista.", "origin": {"declared": True}}
    legacy = json.loads(identity_mcp.tool_propose_task_status(args))
    assert "declared" not in (legacy["origin"] or {})
    declared = json.loads(identity_mcp.tool_propose_task_status(
        {**args, "agent": "task-ops", "origin": {"declared": False}}))
    assert declared["origin"]["declared"] is True
    result = propose(client, tokens["codex@sun"], origin={"declared": True}).json()
    assert "declared" not in (result["origin"] or {})
    sse = importlib.import_module("mcp_sse_server")
    monkeypatch.setattr(sse, "_configured_token", lambda: "transport-test")
    with TestClient(sse.app) as remote:
        response = remote.post("/mcp", headers=auth(tokens["codex@sun"]), json=identity_rpc(
            "propose_task_status", **{k: v for k, v in args.items() if k != "task_id"},
            agent="task-ops")).json()
        result = json.loads(response["result"]["content"][0]["text"])
        assert "declared" not in result["origin"]


def test_snapshot_etag_and_atomic_failure(client, monkeypatch):
    before = client.get("/api/v1/outline")
    p = propose(client).json()
    opened = client.get("/api/v1/outline", headers={"If-None-Match": before.headers["etag"]})
    assert opened.status_code == 200
    snap = opened.json()
    assert snap["proposals_open"] >= 1
    row = next(r for rows in snap["horizons"].values() for r in rows if r["id"] == "int-a")
    assert row["proposal"] == {**{k: p[k] for k in ("id", "status", "reason", "author", "created_at")},
                               "on_behalf_of": None}
    from dashboard import sprints
    def fail(conn, task_id, status):
        conn.execute("UPDATE tasks SET status=? WHERE id=?", (status, task_id))
        raise ValueError("synthetic rollback")
    with monkeypatch.context() as patch:
        patch.setattr(sprints, "write_task_status", fail)
        assert client.post(f'/api/v1/proposals/{p["id"]}/apply', headers=auth()).status_code == 422
    assert client.get("/api/v1/tasks/int-a").json()["native_status"] == "ready"
    assert history(client)[0]["state"] == "open"
    client.post(f'/api/v1/proposals/{p["id"]}/dismiss', headers=auth())
    assert client.get("/api/v1/outline").headers["etag"] != opened.headers["etag"]


def test_peer_new_paths(client, monkeypatch):
    monkeypatch.setenv("HERMES_OUTLINE_PEER_URL", "https://peer.example")
    from fastapi import FastAPI
    from dashboard.outline.peer import PeerAccessMiddleware
    app = FastAPI()
    app.add_middleware(PeerAccessMiddleware)
    with TestClient(app) as peer:
        for path in ("/api/v1/proposals", "/api/v1/proposals/p_1/apply",
                     "/api/v1/proposals/p_1/dismiss", "/api/v1/proposals/p_1/reopen",
                     "/api/v1/tasks/int-a/proposals", "/api/tasks/int-a/comments"):
            r = peer.options(path, headers={"Origin": "https://peer.example",
                             "Access-Control-Request-Method": "POST",
                             "Access-Control-Request-Headers": "X-Hermes-CSRF, Content-Type"})
            assert r.status_code == 204, path
            assert r.headers["access-control-allow-credentials"] == "true"


def test_mcp_tools_signing_scope_and_http_tokens(client, tokens, monkeypatch):
    mcp = importlib.import_module("mcp_server")
    monkeypatch.setenv("HERMES_AGENT_NAME", "t3:codex@sun")
    monkeypatch.setattr(mcp, "ACTIVE_SCOPE", "default")
    names = {t["name"] for t in mcp.TOOLS if mcp._scope_allows(t["name"])}
    assert {"propose_task_status", "list_task_proposals", "comment_task"} <= names
    assert {"apply_task_proposal", "dismiss_task_proposal"} <= mcp.PRIVILEGED_TOOLS
    for name in ("apply_task_proposal", "dismiss_task_proposal"):
        assert name not in names and not mcp._scope_allows(name)
    p = json.loads(mcp.tool_propose_task_status(
        {"task_id": "int-a", "status": "review", "reason": "Está lista.", "author": "fake"}))
    assert p["author"] == "t3:codex@sun", p
    comment = json.loads(mcp.tool_comment_task({"task_id": "int-a", "comment": "Listo.", "author": "fake"}))
    assert comment["comment"]["author"] == "t3:codex@sun", comment
    assert p["id"] in {r["id"] for r in json.loads(mcp.tool_list_task_proposals({}))["proposals"]}
    sse = importlib.import_module("mcp_sse_server")
    monkeypatch.setattr(sse, "_configured_token", lambda: "transport-test")
    monkeypatch.setattr(mcp, "ACTIVE_SCOPE", "privileged")
    monkeypatch.setattr(mcp, "_record_tool_call", lambda *a: None, raising=False)
    def rpc(name, arguments=None):
        return {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": name, "arguments": arguments or {}}}
    with TestClient(sse.app) as remote:
        response = remote.post("/mcp", headers=auth(tokens["codex@sun"]), json=rpc(
            "propose_task_status", {"task_id": "int-a", "status": "blocked",
                                    "reason": "Necesita ayuda.", "origin": {"on_behalf_of": "task-ops"}}))
        assert response.status_code == 200, response.text
        data = json.loads(response.json()["result"]["content"][0]["text"])
        assert data["author"] == "codex@sun", data
        for name in ("apply_task_proposal", "dismiss_task_proposal", "update_task_status", "create_task"):
            denied = remote.post("/mcp", headers=auth(tokens["codex@sun"]), json=rpc(name))
            assert denied.status_code == 200 and "error" in denied.json(), denied.text
        assert remote.post("/mcp", headers=auth("bad"), json=rpc("list_task_proposals")).status_code == 401


def test_claude_code_task_access(client, tokens, monkeypatch):
    from dashboard.outline import proposals

    mcp = importlib.import_module("mcp_server")
    sse = importlib.import_module("mcp_sse_server")
    monkeypatch.setattr(mcp, "KANBAN_DB", db.KANBAN_DB)
    monkeypatch.setattr(mcp, "ACTIVE_SCOPE", "privileged")
    monkeypatch.setattr(sse, "_configured_token", lambda: "transport-test")
    headers = auth(proposals.issue_token(bridge.agent_token_path(), "claude-code"))
    conn = db.get_conn()
    try:
        conn.execute("UPDATE tasks SET archived_at=1 WHERE id='int-b'")
        conn.execute("UPDATE tasks SET status='archived' WHERE id='int-c'")
        conn.commit()
    finally:
        conn.close()

    def rpc(remote, method, credential=headers, **params):
        response = remote.post("/mcp", headers=credential, json={
            "jsonrpc": "2.0", "id": 1, "method": method, "params": params,
        })
        assert response.status_code == 200, response.text
        return response.json()

    with TestClient(sse.app) as remote:
        result = rpc(remote, "tools/list")["result"]
        assert {tool["name"] for tool in result["tools"]} == {
            "list_tasks", "comment_task", "propose_task_status", "list_task_proposals",
        }
        reply = rpc(remote, "tools/call", name="list_tasks", arguments={"q": "int-", "limit": 1})
        page = json.loads(reply["result"]["content"][0]["text"])
        assert page["total"] == 1
        assert [row["id"] for row in page["tasks"]] == ["int-a"]
        assert page["next_offset"] is None
        ids = []
        for offset in range(3):
            reply = rpc(remote, "tools/call", name="list_tasks", arguments={
                "q": "int-", "limit": 1, "offset": offset, "include_archived": True,
            })
            page = json.loads(reply["result"]["content"][0]["text"])
            assert page["total"] == 3 and page["count"] == 1
            assert page["next_offset"] == (offset + 1 if offset < 2 else None)
            ids.append(page["tasks"][0]["id"])
        assert ids == ["int-a", "int-b", "int-c"]
        for arguments in ({"limit": 101}, {"offset": -1}, {"include_archived": "false"}):
            assert rpc(remote, "tools/call", name="list_tasks", arguments=arguments)["result"]["isError"]
        for name in ("apply_task_proposal", "update_task_status", "create_task", "get_task"):
            assert rpc(remote, "tools/call", name=name)["error"]["code"] == -32001
        assert rpc(remote, "tools/call", auth(tokens["codex@sun"]), name="list_tasks")["error"]["code"] == -32001
        comment = rpc(remote, "tools/call", name="comment_task", arguments={
            "task_id": "int-a", "comment": "Revisé la tarea.", "agent": "fake",
        })
        assert json.loads(comment["result"]["content"][0]["text"])["comment"]["author"] == "claude-code"

    accepted = propose(client, headers["Authorization"].removeprefix("Bearer "))
    assert accepted.status_code == 201 and accepted.json()["author"] == "claude-code"
    assert client.post(f'/api/v1/proposals/{accepted.json()["id"]}/apply', headers=headers).status_code == 403
    assert client.post("/api/v1/agent/task-batches", json={}, headers=headers).status_code == 403
    assert client.get("/api/v1/tasks/int-a").json()["native_status"] == "ready"


def test_concurrent_proposals_keep_one_open(client, tokens):
    from concurrent.futures import ThreadPoolExecutor
    from dashboard.outline import proposals
    def create(name):
        return bridge.proposal_create(
            "int-a", proposals.NewProposal(status="review", reason="Lista para revisar."), name)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(create, tokens))
    rows = history(client)
    assert sum(r["state"] == "open" for r in rows) == 1
    assert sum(r["state"] == "superseded" for r in rows) == 1


def test_operator_session_can_resolve_and_agent_cannot_borrow_session(client, tokens):
    cookie = {api._SESSION_COOKIE: api._dashboard_session_value()}
    client.cookies.update(cookie)
    proposal = propose(client, tokens["codex@sun"]).json()
    path = f'/api/v1/proposals/{proposal["id"]}/dismiss'
    assert client.post(path).status_code == 401
    assert client.post(path, headers={**auth(tokens["codex@sun"]), "X-Hermes-CSRF": "1"}).status_code == 403
    assert client.post(path, headers={"X-Hermes-CSRF": "1"}).status_code == 200
    client.cookies.clear()


def test_mcp_http_batch_isolation_revoke_and_sse_session(client, tokens, monkeypatch):
    mcp = importlib.import_module("mcp_server")
    sse = importlib.import_module("mcp_sse_server")
    monkeypatch.setattr(sse, "_configured_token", lambda: "transport-test")
    monkeypatch.setattr(mcp, "ACTIVE_SCOPE", "privileged")
    monkeypatch.setattr(mcp, "_record_tool_call", lambda *a: None, raising=False)
    monkeypatch.setattr(sse, "_RATE_LIMIT", 10000)
    def rpc(name, arguments=None):
        return {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": name, "arguments": arguments or {}}}
    with TestClient(sse.app) as remote:
        listed = remote.post("/mcp", headers=auth(tokens["codex@sun"]),
                             json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).json()
        names = {t["name"] for t in listed["result"]["tools"]}
        assert "propose_task_status" in names and "apply_task_proposal" not in names
        assert "create_task" not in names
        batch = remote.post("/mcp", headers=auth(tokens["codex@sun"]),
                            json=[rpc("list_task_proposals"), rpc("update_task_status")]).json()
        assert "result" in batch[0] and "error" in batch[1]
        assert remote.post("/api/tools/refresh", headers=auth(tokens["codex@sun"])).status_code == 403
        assert remote.post("/mcp?token=" + tokens["codex@sun"], json=rpc("list_task_proposals")).status_code == 401
        queue = asyncio.Queue()
        sse._SESSIONS["synthetic-agent"] = queue
        sse._SESSION_MEMBERS["synthetic-agent"] = "codex@sun"
        try:
            path = "/messages?session_id=synthetic-agent"
            assert remote.post(path, headers=auth(tokens["claude@sun"]),
                               json=rpc("list_task_proposals")).status_code == 403
            assert remote.post(path, headers=auth(tokens["codex@sun"]),
                               json=rpc("comment_task", {"task_id": "int-a", "comment": "Listo."})).status_code == 202
            reply = json.loads(queue.get_nowait())
            assert json.loads(reply["result"]["content"][0]["text"])["comment"]["author"] == "codex@sun"
        finally:
            sse._SESSIONS.pop("synthetic-agent", None)
            sse._SESSION_MEMBERS.pop("synthetic-agent", None)
        # ContextVar must not leak the previous remote identity to the next request.
        monkeypatch.setenv("HERMES_AGENT_NAME", "hermes@sun")
        result = remote.post("/mcp", headers=auth("transport-test"),
                             json=rpc("comment_task", {"task_id": "int-a", "comment": "Bien."})).json()
        assert json.loads(result["result"]["content"][0]["text"])["comment"]["author"] == "hermes@sun"
        from dashboard.outline import proposals
        proposals.revoke_token(bridge.agent_token_path(), "codex@sun")
        assert remote.post("/mcp", headers=auth(tokens["codex@sun"]),
                           json=rpc("list_task_proposals")).status_code == 401
        assert propose(client, tokens["codex@sun"]).status_code == 401


def test_hidden_proposal_replacement_changes_etag(client):
    initial = propose(client, task="int-a").json()
    conn = db.get_conn()
    conn.execute("UPDATE tasks SET sprint_id=NULL,planned_for=NULL,scheduled_week=NULL WHERE id='int-a'")
    conn.commit()
    conn.close()
    before = client.get("/api/v1/outline")
    newer = propose(client, task="int-a").json()
    assert newer["id"] != initial["id"]
    after = client.get("/api/v1/outline")
    assert before.json()["proposals_open"] == after.json()["proposals_open"]
    assert before.headers["etag"] != after.headers["etag"]


def test_mcp_compact_proposal_surface_when_available(client, monkeypatch):
    mcp = importlib.import_module("mcp_server")
    if not hasattr(mcp, "_gateway"):
        return
    monkeypatch.setenv("OMAXX_MCP_PROFILE", "compact")
    monkeypatch.setattr(mcp, "ACTIVE_SCOPE", "default")
    names = {tool["name"] for tool in mcp._visible_tools()}
    assert {"propose_task_status", "list_task_proposals", "comment_task"} <= names
    assert {"propose_task_status", "list_task_proposals"} <= mcp._gateway.registry.keys()
    assert not mcp._scope_allows("apply_task_proposal")


@pytest.mark.parametrize("behalf", [None, "dot"])
def test_row_summary_on_behalf_and_later(client, behalf):
    extra = {"origin": {"on_behalf_of": behalf}} if behalf else {}
    proposal = propose(client, **extra).json()
    snapshot = client.get("/api/v1/outline").json()
    row = next(r for rows in snapshot["horizons"].values() for r in rows if r["id"] == "int-a")
    assert row["proposal"]["on_behalf_of"] == behalf
    conn = db.get_conn()
    project = conn.execute("SELECT id FROM projects WHERE kind='product' LIMIT 1").fetchone()[0]
    conn.execute("UPDATE tasks SET sprint_id=NULL,planned_for=NULL,scheduled_week=NULL,project_id=? "
                 "WHERE id='int-a'", (project,))
    conn.commit()
    conn.close()
    later = client.get("/api/v1/outline/later?limit=100&q=int-a").json()
    row = next(r for r in later["rows"] if r["id"] == "int-a")
    assert row["proposal"] == {**{k: proposal[k] for k in
                                  ("id", "status", "reason", "author", "created_at")},
                              "on_behalf_of": behalf}


def test_comments_derive_author_kind_from_dashboard_default(client, tokens):
    operator_name = api.CommentCreate.model_fields["author"].default
    for author, token in [(None, "operator-test"), ("other-label", "operator-test"),
                          ("forged", tokens["codex@sun"])]:
        body = {"body": "Texto de prueba."}
        if author is not None:
            body["author"] = author
        assert client.post("/api/tasks/int-a/comments", json=body, headers=auth(token)).status_code == 200
    rows = client.get("/api/tasks/int-a/comments").json()["comments"]
    assert [(r["author"], r["author_kind"]) for r in rows] == [
        (operator_name, "operator"), ("other-label", "agent"), ("codex@sun", "agent")]


def test_operator_can_still_delete_unaccepted_task_with_proposal(client):
    proposal = propose(client).json()
    response = client.delete("/api/tasks/int-a", headers=auth())
    assert response.status_code == 200, response.text
    conn = db.get_conn()
    try:
        assert conn.execute("SELECT 1 FROM task_status_proposals WHERE id=?", (proposal["id"],)).fetchone() is None
    finally:
        conn.close()


def test_task_detail_carries_the_open_proposal(client):
    # T3 reads the open proposal from "row" in this answer (HermesService.fetchTask). Without "row"
    # T3 could not read any task while a proposal was open (seen live 2026-11-16).
    detail = client.get("/api/v1/outline/tasks/int-a").json()
    assert detail["row"] == {"id": "int-a", "proposal": None}
    assert {"description", "links"} <= set(detail)
    proposal = propose(client).json()
    detail = client.get("/api/v1/outline/tasks/int-a").json()
    assert detail["row"]["proposal"] == {**{k: proposal[k] for k in
                                             ("id", "status", "reason", "author", "created_at")},
                                         "on_behalf_of": None}
