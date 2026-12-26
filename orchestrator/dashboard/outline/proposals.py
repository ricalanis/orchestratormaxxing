"""Portable status proposals and hash-only member credentials.

Only bridge.py imports the host dashboard. A database trigger resolves proposals
for every writer, including processes which never import this package.
"""
import fcntl
import contextvars
import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Literal

STATUSES = ("ready", "in_progress", "blocked", "review", "done", "cancelled")
TRIGGER = "task_status_proposals_resolve"
REMOTE_MEMBER = contextvars.ContextVar("proposal_remote_member", default=None)
TASKS_ONLY_MEMBER = "claude-code"


def declared_member(value, operator):
    """Validate a caller-supplied MCP name, even when a token will take precedence."""
    error = ("Invalid agent: use 2 to 40 characters matching "
             "^[a-z0-9][a-z0-9_.:@-]*$; the operator's name is reserved.")
    if not isinstance(value, str):
        raise ValueError(error)
    name = value.strip().lower()
    if (not 2 <= len(name) <= 40 or not re.fullmatch(r"[a-z0-9][a-z0-9_.:@-]*", name)
            or name in {operator.lower(), "operator", "operador", "tu", "tú"}):
        raise ValueError(error)
    return name


def ensure_trigger(conn):
    conn.execute(f"""
        CREATE TRIGGER IF NOT EXISTS {TRIGGER}
        AFTER UPDATE OF status ON tasks WHEN NEW.status IS NOT OLD.status
        BEGIN
            UPDATE task_status_proposals
            SET state=CASE WHEN status=NEW.status THEN 'applied' ELSE 'superseded' END,
                resolved_at=CAST(strftime('%s','now') AS INTEGER), resolved_by='status-change'
            WHERE task_id=NEW.id AND state='open';
        END
    """)


def ensure_schema(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS task_status_proposals (
            id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            status TEXT NOT NULL CHECK(status IN ('ready','in_progress','blocked','review','done','cancelled')),
            reason TEXT NOT NULL CHECK(length(reason) BETWEEN 1 AND 280),
            author TEXT NOT NULL,
            origin TEXT,
            task_status_when_proposed TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            state TEXT NOT NULL DEFAULT 'open' CHECK(state IN ('open','applied','dismissed','superseded')),
            resolved_at INTEGER,
            resolved_by TEXT
        )
    """)
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS task_status_proposals_one_open "
                 "ON task_status_proposals(task_id) WHERE state='open'")
    ensure_trigger(conn)


class Origin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    declared: bool | None = None
    machine: str | None = Field(default=None, max_length=200)
    harness: str | None = Field(default=None, max_length=200)
    thread_id: str | None = Field(default=None, max_length=500)
    url: str | None = Field(default=None, max_length=2000)
    on_behalf_of: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_:@.\-]{1,40}$")


class NewProposal(BaseModel):
    # An untrusted author label never overrides the credential.
    model_config = ConfigDict(extra="ignore")
    status: Literal["ready", "in_progress", "blocked", "review", "done", "cancelled"]
    reason: str = Field(min_length=1, max_length=280,
                        description="Una o dos frases en español que explican el cambio.")
    origin: Origin | None = None

    @field_validator("reason")
    @classmethod
    def plain_reason(cls, value):
        value = value.strip()
        if not value or any(ord(c) < 32 for c in value):
            raise ValueError("Escribe una o dos frases en español.")
        if len([part for part in re.split(r"[.!?]+(?:\s|$)", value) if part.strip()]) > 2:
            raise ValueError("Escribe como máximo dos frases.")
        return value


def record(row):
    value = dict(row)
    value["origin"] = json.loads(value["origin"]) if value["origin"] else None
    return value


def get(conn, proposal_id):
    row = conn.execute("SELECT * FROM task_status_proposals WHERE id=?", (proposal_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "La propuesta no existe.")
    return record(row)


def listing(conn, task_id=None, state="open"):
    where, args = [], []
    if task_id is not None:
        where.append("task_id=?")
        args.append(task_id)
    if state is not None:
        if state not in ("open", "applied", "dismissed", "superseded"):
            raise HTTPException(422, "Estado de propuesta inválido.")
        where.append("state=?")
        args.append(state)
    sql = "SELECT * FROM task_status_proposals"
    if where:
        sql += " WHERE " + " AND ".join(where)
    rows = [record(r) for r in conn.execute(sql + " ORDER BY created_at DESC, rowid DESC", args)]
    return {"proposals": rows, "count": len(rows)}


def open_proposal(conn, task_id, body, author):
    task = conn.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
    if task is None:
        raise HTTPException(404, "La tarea no existe.")
    if task["status"] == body.status:
        raise HTTPException(409, "La tarea ya tiene ese estado.")
    now = int(time.time())
    conn.execute("UPDATE task_status_proposals SET state='superseded',resolved_at=?,resolved_by=? "
                 "WHERE task_id=? AND state='open'", (now, author, task_id))
    proposal_id = "p_" + secrets.token_hex(12)
    origin = body.origin.model_dump(exclude_none=True) if body.origin else None
    conn.execute("INSERT INTO task_status_proposals "
                 "(id,task_id,status,reason,author,origin,task_status_when_proposed,created_at) "
                 "VALUES (?,?,?,?,?,?,?,?)",
                 (proposal_id, task_id, body.status, body.reason, author,
                  json.dumps(origin, ensure_ascii=False) if origin is not None else None, task["status"], now))
    return get(conn, proposal_id)


def resolve(conn, proposal_id, action, author, write_status, check_task):
    proposal = get(conn, proposal_id)
    if action == "reopen":
        if proposal["state"] not in ("applied", "dismissed"):
            raise HTTPException(409, "Solo se puede reabrir una propuesta aplicada o descartada.")
        if conn.execute("SELECT 1 FROM task_status_proposals WHERE task_id=? AND state='open'",
                        (proposal["task_id"],)).fetchone():
            raise HTTPException(409, "La tarea ya tiene una propuesta abierta.")
        check_task(conn, proposal["task_id"])
        conn.execute("UPDATE task_status_proposals SET state='open',resolved_at=NULL,resolved_by=NULL WHERE id=?",
                     (proposal_id,))
        return get(conn, proposal_id), None
    if proposal["state"] != "open":
        raise HTTPException(409, "La propuesta ya está cerrada.")
    previous = None
    if action == "apply":
        check_task(conn, proposal["task_id"])
        previous = write_status(conn, proposal["task_id"], proposal["status"])
    conn.execute("UPDATE task_status_proposals SET state=?,resolved_at=?,resolved_by=? WHERE id=?",
                 ("applied" if action == "apply" else "dismissed", int(time.time()), author, proposal_id))
    return get(conn, proposal_id), previous


def open_summary(conn):
    fields = ("id", "status", "reason", "author", "created_at")
    return {p["task_id"]: {**{key: p[key] for key in fields},
                           "on_behalf_of": (p["origin"] or {}).get("on_behalf_of")}
            for p in listing(conn)["proposals"]}


def revision(conn):
    rows = [tuple(row) for row in conn.execute(
        "SELECT id,state,resolved_at,resolved_by FROM task_status_proposals ORDER BY rowid")]
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()


def member_for_token(path, token):
    if not token or len(token) > 512:
        return None
    try:
        data = _read_tokens(Path(path))
    except (OSError, ValueError, TypeError):
        return None
    digest = hashlib.sha256(token.encode()).hexdigest()
    return next((name for name, stored in data.items() if hmac.compare_digest(stored, digest)), None)


def _read_tokens(path):
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or any(
        not isinstance(name, str) or not isinstance(digest, str)
        or not re.fullmatch(r"[0-9a-f]{64}", digest) for name, digest in data.items()
    ):
        raise ValueError("Invalid agent credential file")
    return data


@contextmanager
def _token_update(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path) + ".lock", os.O_RDWR | os.O_CREAT, 0o600)
    with os.fdopen(fd, "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = _read_tokens(path)
        yield data
        fd, temporary = tempfile.mkstemp(prefix=".agent-tokens-", dir=path.parent)
        try:
            with os.fdopen(fd, "w") as output:
                json.dump(data, output, sort_keys=True)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)


def issue_token(path, name):
    if not re.fullmatch(r"[A-Za-z0-9_:@.\-]{1,120}", name):
        raise ValueError("Invalid member name")
    token = secrets.token_urlsafe(32)
    with _token_update(path) as data:
        data[name] = hashlib.sha256(token.encode()).hexdigest()
    return token


def token_members(path):
    return sorted(_read_tokens(Path(path)))


def revoke_token(path, name):
    with _token_update(path) as data:
        data.pop(name, None)


def agent_write_allowed(method, path, member):
    return method == "POST" and bool(
        re.fullmatch(r"/api/tasks/[^/]+/comments", path)
        or re.fullmatch(r"/api/v1/tasks/[^/]+/proposals", path)
        or (member != TASKS_ONLY_MEMBER and path == "/api/v1/agent/task-batches")
    )


def install(app):
    from . import bridge
    router = APIRouter()

    @router.get("/api/v1/agent")
    def identity(request: Request):
        supplied = request.headers.get("authorization", "")
        token = supplied[7:].strip() if supplied.startswith("Bearer ") else ""
        member = member_for_token(bridge.agent_token_path(), token)
        if not member:
            raise HTTPException(401, "Se necesita una credencial de agente válida.")
        return {"member": member}

    @router.post("/api/v1/tasks/{task_id}/proposals", status_code=201)
    def create(task_id: str, body: NewProposal, request: Request):
        if body.origin:
            body.origin.declared = None
        return bridge.proposal_create(task_id, body, getattr(request.state, "agent_member", None) or "operator")

    @router.get("/api/v1/proposals")
    def all_proposals(state: str = "open"):
        return bridge.proposal_list(state=state)

    @router.get("/api/v1/tasks/{task_id}/proposals")
    def task_proposals(task_id: str):
        return bridge.proposal_list(task_id=task_id, state=None)

    def action(proposal_id, request, verb):
        if getattr(request.state, "agent_member", None):
            raise HTTPException(403, "Solo el operador puede resolver propuestas.")
        return bridge.proposal_resolve(proposal_id, verb)

    @router.post("/api/v1/proposals/{proposal_id}/apply")
    def apply(proposal_id: str, request: Request):
        return action(proposal_id, request, "apply")

    @router.post("/api/v1/proposals/{proposal_id}/dismiss")
    def dismiss(proposal_id: str, request: Request):
        return action(proposal_id, request, "dismiss")

    @router.post("/api/v1/proposals/{proposal_id}/reopen")
    def reopen(proposal_id: str, request: Request):
        return action(proposal_id, request, "reopen")

    app.include_router(router)
