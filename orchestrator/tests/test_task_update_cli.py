"""CLI contract on an isolated real dashboard, never the deployed server."""
import importlib
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time

import pytest
import uvicorn
from test_task_proposals import client, tokens, auth
from test_task_integration import client as integration_client
from dashboard import api, db


@pytest.fixture
def cli(client, tokens, tmp_path, monkeypatch):
    sock = None
    for port in range(38800, 38860):
        candidate = socket.socket()
        candidate.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            candidate.bind(("127.0.0.1", port))
            sock = candidate
            break
        except OSError:
            candidate.close()
    assert sock is not None, "No fixture port available"
    config = uvicorn.Config(api.app, log_level="error", lifespan="off")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert server.started
    # Do not inherit a real agent credential, issuer or harness detector into a child.
    for key in ("TASK_UPDATE_ISSUER", "CLAUDECODE", "CODEX_THREAD_ID", "CODEX_SANDBOX",
                "OPENCODE", "CURSOR_AGENT", "PI_SESSION_ID", "HERMES_SESSION_ID", "TERM_PROGRAM",
                "T3CODE_THREAD_ID"):
        monkeypatch.delenv(key, raising=False)
    env = {**os.environ, "HOME": str(tmp_path), "TASK_UPDATE_URL": f"http://127.0.0.1:{port}",
           "TASK_UPDATE_TOKEN": tokens["codex@sun"], "TASK_UPDATE_MACHINE": "fixture",
           "OMAXX_AGENT": "codex", "T3_THREAD_ID": "fixture-thread",
           "TASK_UPDATE_TOKEN_FILE": str(tmp_path / "missing-token")}
    script = Path(__file__).parents[1] / "scripts" / "task-update"
    transcript = []

    def run(*args, code=0, stdin=None, overrides=None):
        child_env = {**env, **(overrides or {})}
        result = subprocess.run([sys.executable, str(script), *args], env=child_env,
                                input=stdin, text=True, capture_output=True, timeout=20)
        for secret in (*tokens.values(), "operator-test"):
            assert secret not in result.stdout + result.stderr
        assert result.returncode == code, (args, result.returncode, result.stdout, result.stderr)
        transcript.append((args, result.stdout.strip() or result.stderr.strip(), result.returncode))
        return result.stdout.strip() or result.stderr.strip()
    run.env = env
    run.transcript = transcript
    try:
        yield run
    finally:
        server.should_exit = True
        thread.join(10)
        sock.close()
        assert not thread.is_alive()


def test_all_verbs(cli, client):
    conn = db.get_conn()
    conn.execute("UPDATE tasks SET title='Invented fixture task' WHERE id='int-a'")
    conn.commit()
    conn.close()
    found = json.loads(cli("find", "fixture", "invented", "--json"))
    assert [row["id"] for row in found["tasks"]] == ["int-a"]
    assert {"id", "status", "horizon", "group", "title"} <= found["tasks"][0].keys()
    assert "int-a" in cli("find", "fixture")
    assert found["tasks"][0]["horizon"] == "week"
    for i in range(7):
        cli("comment", "int-a", f"Comentario {i}.")
    assert len(json.loads(cli("show", "int-a", "--json"))["comments"]) == 5
    assert "Invented fixture task" in cli("show", "int-a")
    assert "codex@sun" in cli("doctor")
    assert json.loads(cli("doctor", "--json"))["member"] == "codex@sun"
    assert cli("comment", "int-a", "-", stdin="Paso verificado.") == "Comenté en int-a"
    assert cli("propose", "int-a", "en revisión", "-", "--for", "dot", "--thread", "explicit",
               "--link", "https://example.invalid/fixture", stdin="Lista para revisar.").startswith(
                   "Propuse en revisión para int-a:")
    from test_task_proposals import propose
    from dashboard.outline import proposals, bridge
    other = proposals.issue_token(bridge.agent_token_path(), "other@fixture")
    propose(client, other, task="int-b", status="blocked")
    mine = json.loads(cli("mine", "--json"))["proposals"]
    assert len(mine) == 1 and mine[0]["author"] == "codex@sun"
    assert mine[0]["origin"] == {"machine": "fixture", "harness": "codex", "thread_id": "explicit",
                                   "url": "https://example.invalid/fixture", "on_behalf_of": "dot"}
    shown = json.loads(cli("show", "int-a", "--json"))
    assert shown["proposal"]["id"] == mine[0]["id"]
    assert shown["comments"][-1]["author"] == "codex@sun"
    assert "Paso verificado." in cli("show", "int-a")
    # Exact duplicate must not supersede itself.
    assert "ya" in cli("propose", "int-a", "revision", "Lista para revisar.").lower()
    assert len(client.get("/api/v1/tasks/int-a/proposals").json()["proposals"]) == 1


@pytest.mark.parametrize("label,status", [("lista", "ready"), ("en curso", "in_progress"),
    ("bloqueada", "blocked"), ("en revisión", "review"), ("revision", "review"),
    ("terminada", "done"), ("cancelada", "cancelled"), ("review", "review")])
def test_status_labels(cli, label, status):
    task = "int-b" if status == "ready" else "int-a"
    row = json.loads(cli("propose", task, label, "Motivo de prueba.", "--json"))
    assert row["status"] == status
    assert row["origin"]["thread_id"] == "fixture-thread"


def test_errors_and_files(cli, tmp_path):
    assert cli("doctor", code=3, overrides={"TASK_UPDATE_URL": ""}).startswith("sin acceso a tareas:")
    assert cli("comment", "int-a", "Texto.", code=3,
               overrides={"TASK_UPDATE_TOKEN": ""}).startswith("sin acceso a tareas:")
    cli("mine", code=3, overrides={"TASK_UPDATE_TOKEN": "wrong-token"})
    cli("doctor", code=4, overrides={"TASK_UPDATE_TOKEN": "operator-test"})
    cli("show", "unknown", code=4)
    cli("propose", "int-a", "nonsense", "Texto.", code=2)
    token = tmp_path / "token"
    token.write_text(cli.env["TASK_UPDATE_TOKEN"])
    token.chmod(0o640)
    msg = cli("mine", code=3, overrides={"TASK_UPDATE_TOKEN": "", "TASK_UPDATE_TOKEN_FILE": str(token)})
    assert "chmod 600" in msg
    token.chmod(0o600)
    assert "codex@sun" in cli("doctor", overrides={"TASK_UPDATE_TOKEN": "", "TASK_UPDATE_TOKEN_FILE": str(token)})
    assert "int-a" in cli("show", "int-a", overrides={"TASK_UPDATE_TOKEN": ""})
    cli("propose", "int-a", "ready", "Ya estaba lista.", code=4)
    # A reserved, non-listening port cannot accidentally address another service.
    with socket.socket() as closed:
        closed.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        for port in range(38800, 38860):
            try:
                closed.bind(("127.0.0.1", port))
                break
            except OSError:
                continue
        cli("doctor", code=5, overrides={"TASK_UPDATE_URL": f"http://127.0.0.1:{port}"})


def test_identity_and_peer(client, tokens, monkeypatch):
    assert client.get("/api/v1/agent", headers=auth(tokens["codex@sun"])).json() == {"member": "codex@sun"}
    for headers in ({}, auth(), auth("wrong")):
        assert client.get("/api/v1/agent", headers=headers).status_code == 401
    client.cookies.set(api._SESSION_COOKIE, api._dashboard_session_value())
    assert client.get("/api/v1/agent").status_code == 401
    client.cookies.clear()
    from dashboard.outline.peer import PeerAccessMiddleware, task_path
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    assert not task_path("/api/v1/agent")
    monkeypatch.setenv("HERMES_OUTLINE_PEER_URL", "https://peer.example")
    app = FastAPI()
    app.add_middleware(PeerAccessMiddleware)
    with TestClient(app) as peer:
        response = peer.options("/api/v1/agent", headers={"Origin": "https://peer.example",
                                "Access-Control-Request-Method": "GET"})
        assert "access-control-allow-origin" not in response.headers


def test_compact_discovery(monkeypatch):
    mcp = importlib.import_module("mcp_server")
    monkeypatch.setattr(mcp, "ACTIVE_SCOPE", "default")
    wanted = {"propose_task_status", "list_task_proposals", "comment_task"}
    # The personal server currently has no compact gateway; its full catalog must teach the same vocabulary.
    for query in ("propose", "proposal", "status", "comment", "proponer", "comentar"):
        if hasattr(mcp, "_gateway"):
            found = json.loads(mcp._gateway.search({"query": query, "limit": 20}))
            names = {row["name"] for row in found["tools"]}
        else:
            names = {row["name"] for row in mcp.TOOLS if query in row["description"].lower()}
        assert wanted <= names, (query, names)


def test_find_limit_and_read_without_token(cli):
    conn = db.get_conn()
    for i in range(25):
        conn.execute("INSERT INTO tasks (id,title,status,created_by,created_at) VALUES (?,?,?,?,?)",
                     (f"synthetic-{i}", f"Needle title {i}", "ready", "fixture", 1))
    conn.commit()
    conn.close()
    data = json.loads(cli("find", "title", "needle", "--json", overrides={"TASK_UPDATE_TOKEN": ""}))
    assert len(data["tasks"]) == 20
    assert not json.loads(cli("find", "unmatchable-word", "--json"))["tasks"]


def test_write_409_duplicate_is_success_without_retry(cli, monkeypatch):
    from dashboard.outline import bridge
    from fastapi import HTTPException
    original = bridge.proposal_create
    calls = []

    def committed_but_conflicted(task_id, body, author):
        calls.append(task_id)
        original(task_id, body, author)
        raise HTTPException(409, "La propuesta ya existe.")

    monkeypatch.setattr(bridge, "proposal_create", committed_but_conflicted)
    assert "ya" in cli("propose", "int-a", "review", "Lista para revisar.").lower()
    assert calls == ["int-a"]



def test_token_file_per_harness(cli, tokens, tmp_path):
    folder = tmp_path / ".config" / "task-update"
    folder.mkdir(parents=True)
    other = next(name for name in tokens if name != "codex@sun")
    for name, member in (("token", other), ("token.codex", "codex@sun")):
        (folder / name).write_text(tokens[member])
        (folder / name).chmod(0o600)
    unset = {"TASK_UPDATE_TOKEN": "", "TASK_UPDATE_TOKEN_FILE": ""}
    assert "codex@sun" in cli("doctor", overrides=unset)
    assert other in cli("doctor", overrides={**unset, "OMAXX_AGENT": "claude"})
    (folder / "token.codex").chmod(0o640)
    assert "chmod 600" in cli("doctor", code=3, overrides=unset)


@pytest.fixture
def provisioning(cli, tmp_path, monkeypatch):
    from dashboard.outline import bridge
    folder = tmp_path / ".config/task-update"
    folder.mkdir(parents=True, exist_ok=True)
    store = tmp_path / "issued-hashes.json"
    monkeypatch.setattr(bridge, "agent_token_path", lambda: store)
    issuer = tmp_path / "issuer.py"
    count = tmp_path / "issued-count"
    real = Path(__file__).parents[1] / "scripts/dashboard-agent-token.py"
    # Exercise the real issuer with a counter, while the server reads its isolated store.
    # Its normal per-repo HOME path is redirected to the server fixture's hash store.
    issuer.write_text(
        "import os, runpy, sys\nfrom pathlib import Path\n"
        f"with open({str(count)!r}, 'a') as log: log.write('issue\\n')\n"
        f"sys.path.insert(0, {str(real.parents[1])!r})\n"
        "from dashboard.outline import proposals\n"
        "original = proposals.issue_token\n"
        f"proposals.issue_token = lambda path, name: original(Path({str(store)!r}), name)\n"
        f"runpy.run_path({str(real)!r}, run_name='__main__')\n"
    )
    cli.env.update(TASK_UPDATE_TOKEN="", TASK_UPDATE_TOKEN_FILE="",
                   TASK_UPDATE_ISSUER=json.dumps({"mode": "local", "python": sys.executable,
                                                 "script": str(issuer)}))
    cli.folder, cli.issuer, cli.count, cli.store = folder, issuer, count, store
    yield cli
    # Issued plaintext may exist only in its dedicated token file, never in output or state.
    token_file = folder / "token.codex"
    if token_file.exists():
        secret = token_file.read_text().strip()
        assert len(secret) >= 32
        assert secret not in repr(cli.transcript)
        for path in tmp_path.rglob("*"):
            if path.is_file() and path != token_file:
                assert secret.encode() not in path.read_bytes(), path


def issues(cli):
    return cli.count.read_text().splitlines() if cli.count.exists() else []


def test_setup_from_nothing_and_noop(provisioning):
    cli = provisioning
    assert cli("setup") == "Configurado: codex@fixture"
    token = cli.folder / "token.codex"
    assert token.stat().st_mode & 0o777 == 0o600
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in cli.folder.iterdir()}
    assert "codex@fixture" in cli("setup")
    assert before == {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in cli.folder.iterdir()}
    assert issues(cli) == ["issue"]
    info = json.loads(cli("doctor", "--json"))
    assert info["expected_member"] == "codex@fixture"
    assert info["token_file_exists"] is True
    assert info["issuer"] == {"mode": "local"}


def test_write_provisions_and_renews_once(provisioning, client):
    cli = provisioning
    assert cli("comment", "int-a", "Primero.") == "Comenté en int-a"
    first = (cli.folder / "token.codex").read_bytes()
    # Expire the throttle window without waiting ten minutes.
    state = cli.folder / "issue-state.json"
    state.write_text(json.dumps({"codex@fixture": 0}))
    from dashboard.outline import proposals
    proposals.revoke_token(cli.store, "codex@fixture")
    assert cli("comment", "int-a", "Renovado.") == "Comenté en int-a"
    assert first != (cli.folder / "token.codex").read_bytes()
    assert issues(cli) == ["issue", "issue"]
    proposals.revoke_token(cli.store, "codex@fixture")
    assert "límite" in cli("comment", "int-a", "Rechazado.", code=3)
    assert issues(cli) == ["issue", "issue"]
    assert cli("setup", "--rotate") == "Configurado: codex@fixture"
    assert issues(cli) == ["issue", "issue", "issue"]
    comments = client.get("/api/tasks/int-a/comments").json()["comments"]
    assert [row["body"] for row in comments] == ["Primero.", "Renovado."]


def test_concurrent_provisioning_issues_once(provisioning, client):
    cli = provisioning
    script = Path(__file__).parents[1] / "scripts/task-update"
    commands = [[sys.executable, str(script), "comment", "int-a", text] for text in ("Uno.", "Dos.")]
    children = [subprocess.Popen(cmd, env=cli.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True) for cmd in commands]
    try:
        for child in children:
            out, err = child.communicate(timeout=25)
            cli.transcript.append(("parallel", out, err))
            assert child.returncode == 0, (out, err)
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
            child.wait()
    assert issues(cli) == ["issue"]
    assert len(client.get("/api/tasks/int-a/comments").json()["comments"]) == 2


@pytest.mark.parametrize("change", [
    {"mode": "ssh", "ssh": "-danger"}, {"python": "relative"},
    {"script": "/path with spaces"}, {"mode": "unknown"},
])
def test_invalid_issuer_never_runs(provisioning, change):
    cli = provisioning
    issuer = json.loads(cli.env["TASK_UPDATE_ISSUER"])
    issuer.update(change)
    overrides = {"TASK_UPDATE_ISSUER": json.dumps(issuer)}
    assert "emisor inválido" in cli("setup", code=3, overrides=overrides)
    assert "emisor inválido" in cli("doctor", code=3, overrides=overrides)
    assert not issues(cli)


def test_issuer_permissions_and_environment_precedence(provisioning):
    cli = provisioning
    path = cli.folder / "issuer"
    path.write_text(cli.env["TASK_UPDATE_ISSUER"])
    path.chmod(0o660)
    cli.env.pop("TASK_UPDATE_ISSUER")
    assert "emisor inválido" in cli("setup", code=3)
    assert "emisor inválido" in cli("doctor", code=3)
    assert not issues(cli)
    path.chmod(0o600)
    assert "Configurado:" in cli("setup")
    cli("setup", "--rotate", code=3, overrides={"TASK_UPDATE_ISSUER": "{}"})
    assert len(issues(cli)) == 1


@pytest.mark.parametrize("output", ["", "a" * 40 + "\n" + "b" * 40, "x" * 2048])
def test_bad_issuer_output_is_private(provisioning, output):
    cli = provisioning
    cli.issuer.write_text(f"import sys\nsys.stdout.write({output!r})\nsys.stderr.write('PRIVATE-ERROR')\n")
    result = cli("setup", code=3)
    assert result.startswith("sin acceso a tareas:") and "emisor falló" in result
    assert "PRIVATE-ERROR" not in result
    assert not (cli.folder / "token.codex").exists()


def test_issuer_failure_is_rate_limited(provisioning):
    cli = provisioning
    cli.issuer.write_text("import sys\nprint('PRIVATE-ERROR', file=sys.stderr)\nsys.exit(1)\n")
    assert "emisor falló" in cli("setup", code=3)
    assert "límite" in cli("setup", code=3)


def test_wrong_issued_identity_is_rejected(provisioning, monkeypatch):
    from dashboard.outline import proposals
    cli = provisioning
    monkeypatch.setattr(proposals, "member_for_token", lambda path, token: "other@fixture")
    assert "identidad" in cli("setup", code=3)
    assert len(issues(cli)) == 1


def test_machine_file_and_fallback_harness(provisioning):
    cli = provisioning
    (cli.folder / "machine").write_text("SERVER\n")
    cli.env.pop("TASK_UPDATE_MACHINE")
    cli.env["OMAXX_AGENT"] = "hermes"
    assert cli("setup") == "Configurado: hermes@server"
    assert (cli.folder / "token.hermes").exists()
    cli.env["OMAXX_AGENT"] = "bad name"
    assert cli("setup") == "Configurado: agent@server"
    assert (cli.folder / "token").exists()


def test_known_agent_gets_its_own_token_not_the_default(provisioning, tokens):
    cli = provisioning
    default = cli.folder / "token"
    default.write_text(tokens["claude@sun"])
    default.chmod(0o600)
    cli("mine")
    assert len(issues(cli)) == 1 and (cli.folder / "token.codex").exists()
    assert "codex@fixture" in cli("doctor")
    assert default.read_text() == tokens["claude@sun"]


def load_command():
    script = Path(__file__).parents[1] / "scripts/task-update"
    loader = importlib.machinery.SourceFileLoader("task_update_cli", str(script))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def test_exact_ssh_arguments_no_shell(monkeypatch):
    command = load_command()
    calls = []
    original = subprocess.Popen

    def fake_popen(argv, **kwargs):
        calls.append((argv, kwargs))
        # Never execute ssh: a harmless local stand-in supplies its stdout pipe.
        return original([sys.executable, "-c", "print('x' * 40)"], **kwargs)

    monkeypatch.setattr(command.subprocess, "Popen", fake_popen)
    issuer = {"mode": "ssh", "ssh": "user@fixture", "python": "/venv/bin/python", "script": "/repo/issue.py"}
    assert command.run_issuer(issuer, "codex@fixture") == "x" * 40
    assert calls[0][0] == ["/usr/bin/ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
                           "user@fixture", "/venv/bin/python", "/repo/issue.py", "add", "codex@fixture"]
    assert calls[0][1]["stdin"] == subprocess.DEVNULL
    assert calls[0][1]["stderr"] == subprocess.DEVNULL
    assert not calls[0][1].get("shell", False)


@pytest.mark.parametrize("output", ["x" * 31, "x" * 129, "x" * 40 + "\n\n", " " + "x" * 40])
def test_issuer_token_shape(provisioning, output):
    cli = provisioning
    cli.issuer.write_text(f"import sys\nsys.stdout.write({output!r})\n")
    assert "emisor falló" in cli("setup", code=3)
    assert not (cli.folder / "token.codex").exists()


def test_one_issue_when_the_retry_is_refused(provisioning, monkeypatch):
    cli = provisioning
    from dashboard import api
    # Replace only the POST route: the real identity endpoint and issuer still run.
    route = next(r for r in api.app.routes if getattr(r, "path", "") == "/api/tasks/{task_id}/comments"
                 and "POST" in getattr(r, "methods", set()))

    async def reject(scope, receive, send):
        from starlette.responses import JSONResponse
        await JSONResponse({"detail": "refused"}, status_code=401)(scope, receive, send)

    monkeypatch.setattr(route, "app", reject)
    assert "renovada fue rechazada" in cli("comment", "int-a", "No se guarda.", code=3)
    assert issues(cli) == ["issue"]


def test_doctor_reports_missing_issuer_without_provisioning(provisioning):
    cli = provisioning
    cli.env.pop("TASK_UPDATE_ISSUER")
    result = json.loads(cli("doctor", "--json", code=3))
    assert result["issuer"] is None and result["expected_member"] == "codex@fixture"
    assert result["token_file_exists"] is False
    assert "sin emisor" in result["error"]
    assert not issues(cli)


def test_run_issuer_timeout_kills_child(monkeypatch):
    command = load_command()
    calls = []
    real = subprocess.Popen

    def slow_process(argv, **kwargs):
        child = real([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)
        calls.append(child)
        return child

    ticks = iter((0, 21))
    monkeypatch.setattr(command.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(command.subprocess, "Popen", slow_process)
    with pytest.raises(command.Failure) as result:
        command.run_issuer({"mode": "local", "python": sys.executable, "script": "/unused"}, "codex@fixture")
    assert result.value.code == 3
    assert calls[0].poll() is not None


IDENTITY_MARKERS = [
    ("claude", {"CLAUDECODE": "1"}), ("codex", {"CODEX_THREAD_ID": "test"}),
    ("opencode", {"OPENCODE": "1"}), ("cursor", {"CURSOR_AGENT": "1"}),
    ("omp", {"PI_SESSION_ID": "test"}), ("hermes", {"HERMES_SESSION_ID": "test"}),
    ("warp", {"TERM_PROGRAM": "WarpTerminal"}),
]


@pytest.fixture
def identity_env(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    for key in ("OMAXX_AGENT", "CLAUDECODE", "CODEX_THREAD_ID", "CODEX_SANDBOX", "OPENCODE",
                "CURSOR_AGENT", "PI_SESSION_ID", "HERMES_SESSION_ID", "TERM_PROGRAM", "T3CODE_THREAD_ID",
                "T3_THREAD_ID", "TMUX"):
        monkeypatch.delenv(key, raising=False)
    return load_command()


@pytest.mark.parametrize("host", ["claude", "codex", "opencode", "cursor", "omp", "devin",
                                  "hermes", "warp", "zed", "t3"])
def test_all_known_names_win(identity_env, monkeypatch, host):
    monkeypatch.setenv("OMAXX_AGENT", " " + host.upper() + " ")
    monkeypatch.setenv("CLAUDECODE", "1")
    assert identity_env.detected_harness() == host


@pytest.mark.parametrize("host,markers", IDENTITY_MARKERS)
def test_proven_host_markers(identity_env, monkeypatch, host, markers):
    for key, value in markers.items():
        monkeypatch.setenv(key, value)
    assert identity_env.detected_harness() == host


@pytest.mark.parametrize("index", range(len(IDENTITY_MARKERS)))
def test_host_marker_order(identity_env, monkeypatch, index):
    for _, markers in reversed(IDENTITY_MARKERS[index:]):
        for key, value in markers.items():
            monkeypatch.setenv(key, value)
    assert identity_env.detected_harness() == IDENTITY_MARKERS[index][0]


@pytest.mark.parametrize("unknown,expected", [("custom", "custom"), ("bad name", "agent"), ("", "agent")])
def test_unknown_identity_retains_fallback(identity_env, monkeypatch, unknown, expected):
    monkeypatch.setenv("OMAXX_AGENT", unknown)
    assert identity_env.detected_harness() == expected


def test_t3code_thread_keeps_host(identity_env, monkeypatch):
    from argparse import Namespace
    monkeypatch.setenv("T3CODE_THREAD_ID", "thread-new")
    monkeypatch.setenv("T3_THREAD_ID", "thread-old")
    monkeypatch.setenv("OMAXX_AGENT", "omp")
    args = Namespace(thread=None, link=None, member=None)
    assert identity_env.origin(args)["thread_id"] == "thread-new"
    assert identity_env.origin(args)["harness"] == "omp"
    args.thread = "explicit"
    assert identity_env.origin(args)["thread_id"] == "explicit"
