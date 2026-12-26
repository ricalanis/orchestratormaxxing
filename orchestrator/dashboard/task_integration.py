"""Versioned integration API (/api/v1) for external task panels such as T3 Code.

Contracts:
- Topics have a permanent id that survives rename, sprint roll and archive.
- Task records are read from native Hermes rows plus dashboard side tables;
  edits reuse the sprints.py writers inside one transaction.
- Every relevant write, from any process, lands in `dashboard_change_log` by
  trigger, so `/sync/changes` sees native Hermes writes as well as ours.
- PATCH and DELETE need `If-Match: <revision>` (428 if absent, 412 if stale).
  `Idempotency-Key` replays the stored response; it is required to create a topic.
- Task status and execution are separate fields; acceptance says who accepted.
"""
import hashlib
import ipaddress
import base64
import json
import os
import selectors
import stat
import shutil
import subprocess
import threading
import unicodedata
import re
import time
import uuid
from typing import Annotated, Literal, Optional
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import current_focus, db, sprint_editor, sprints
from .migrations.m37_task_integration import install_tracking, missing_triggers

router = APIRouter(prefix="/api/v1", tags=["integration"])
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
MAX_CHANGES = 5000
_ACCEPTANCE = re.compile(r"^#{1,3}\s*acceptance[^\n]*\n(.*?)(?=^#{1,3}\s|\Z)", re.I | re.M | re.S)
_EDITABLE_STATUSES = ("backlog", "ready", "in_progress", "blocked", "review", "rejected", "cancelled")


class NewTopic(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name
    position: Optional[int] = Field(default=None, ge=0)


class TopicChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Optional[Name] = None
    archived: Optional[bool] = None


class TaskChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Optional[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]] = None
    description: Optional[str] = Field(default=None, max_length=200000)
    starred: bool = Field(default=None, strict=True)
    priority: Optional[int] = None
    due_date: Optional[str] = None
    status: Optional[Literal[_EDITABLE_STATUSES]] = None
    topic_id: Optional[Identifier] = None


class LinkAttach(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Identifier = "t3"
    environment_id: Identifier
    thread_id: Identifier
    role: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]] = None
    primary: Optional[bool] = None


class TaskCompletion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    environment_id: Identifier
    thread_id: Identifier


def _now():
    return int(time.time())


def _in(ids):
    return ','.join('?' * len(ids))


# --- records ---------------------------------------------------------------

def _topic_record(row):
    return {'topic_id': row['id'], 'name': row['name'], 'archived': row['archived_at'] is not None,
            'archived_at': row['archived_at'], 'created_at': row['created_at'],
            'updated_at': row['updated_at'], 'revision': row['revision']}


def _topics(conn, include_archived=True):
    where = '' if include_archived else 'WHERE archived_at IS NULL'
    return [_topic_record(row) for row in conn.execute(f'SELECT * FROM dashboard_topics {where} ORDER BY created_at, id')]


def _topic(conn, topic_id):
    row = conn.execute('SELECT * FROM dashboard_topics WHERE id=?', (topic_id,)).fetchone()
    if row is None:
        raise HTTPException(404, f'No topic {topic_id!r}.')
    return row


def _execution(run, now):
    """What an agent is doing, from run evidence; never from task status."""
    if run is None:
        return {'state': 'idle', 'run_id': None}
    if run['ended_at'] is not None:
        state = 'finished'
    elif run['claim_expires'] is not None and run['claim_expires'] > now:
        state = 'running'
    else:
        state = 'stale'
    return {'state': state, 'run_id': run['id'], 'run_status': run['status'], 'outcome': run['outcome'],
            'started_at': run['started_at'], 'ended_at': run['ended_at'],
            'last_heartbeat_at': run['last_heartbeat_at'], 'claim_expires': run['claim_expires']}


def _acceptance(row, last_accept):
    if row['reviewed_at'] is None:
        return {'accepted': False, 'reviewed_at': None, 'by': None}
    by = 'operator'
    if last_accept is not None:
        payload = json.loads(last_accept['payload'] or '{}')
        by = 'auto' if last_accept['kind'] == 'auto_accepted' else payload.get('reviewer') or 'operator'
    return {'accepted': True, 'reviewed_at': row['reviewed_at'], 'by': by}


def _task_records(conn, ids):
    """Canonical records for `ids`, in the given order; missing ids are skipped."""
    if not ids:
        return []
    marks, now = _in(ids), _now()
    rows = {r['id']: r for r in conn.execute(
        f"SELECT t.*, p.repo_path AS project_repo_path FROM tasks t "
        f"LEFT JOIN projects p ON p.id = t.project_id WHERE t.id IN ({marks})", ids)}
    meta = {r['task_id']: r for r in conn.execute(
        f"SELECT * FROM dashboard_task_meta WHERE task_id IN ({marks})", ids)}
    deps, links, blocked, accepts, runs = {}, {}, {}, {}, {}
    for r in conn.execute(f"SELECT l.child_id, l.parent_id, t.status FROM task_links l "
                          f"LEFT JOIN tasks t ON t.id = l.parent_id WHERE l.child_id IN ({marks})", ids):
        deps.setdefault(r['child_id'], []).append({'task_id': r['parent_id'], 'status': r['status']})
    for r in conn.execute(f"SELECT * FROM dashboard_task_links WHERE task_id IN ({marks}) "
                          f"ORDER BY is_primary DESC, created_at, link_id", ids):
        links.setdefault(r['task_id'], []).append(_link_record(r))
    for r in conn.execute(f"SELECT task_id, kind, payload FROM task_events WHERE id IN ("
                          f"SELECT MAX(id) FROM task_events WHERE task_id IN ({marks}) "
                          f"AND kind IN ('accepted','auto_accepted') GROUP BY task_id)", ids):
        accepts[r['task_id']] = r
    for r in conn.execute(f"SELECT task_id, payload FROM task_events WHERE id IN ("
                          f"SELECT MAX(id) FROM task_events WHERE task_id IN ({marks}) "
                          f"AND kind = 'blocked' GROUP BY task_id)", ids):
        blocked[r['task_id']] = json.loads(r['payload'] or '{}').get('reason')
    for r in conn.execute(f"SELECT * FROM task_runs WHERE id IN (SELECT MAX(id) FROM task_runs "
                          f"WHERE task_id IN ({marks}) GROUP BY task_id)", ids):
        runs[r['task_id']] = r
    out = []
    for task_id in ids:
        row = rows.get(task_id)
        if row is None:
            continue
        m = meta.get(task_id)
        native = row['status']
        status = 'review' if native == 'done' and row['reviewed_at'] is None else native
        criteria = _ACCEPTANCE.search(row['body'] or '')
        if row['workspace_path']:
            workspace = {'kind': row['workspace_kind'], 'path': row['workspace_path'],
                         'branch': row['branch_name'], 'source': 'task'}
        elif row['project_repo_path']:
            workspace = {'kind': 'repo', 'path': row['project_repo_path'], 'branch': None, 'source': 'project'}
        else:
            workspace = None
        out.append({
            'task_id': task_id, 'topic_id': m['topic_id'] if m else None, 'sprint_id': row['sprint_id'],
            'project_id': row['project_id'], 'title': row['title'], 'description': row['body'],
            'status': status, 'native_status': native, 'priority': row['priority'],
            'starred': bool(m['starred']) if m else False,
            'owner': row['owner'], 'assignee': row['assignee'],
            'acceptance_criteria': criteria.group(1).strip() if criteria else None,
            'due_date': row['due_date'], 'dependencies': deps.get(task_id, []),
            'blocker_reason': (blocked.get(task_id) or row['last_failure_error']) if native == 'blocked' else None,
            'archived': row['archived_at'] is not None or native == 'archived',
            'execution': _execution(runs.get(task_id), now),
            'acceptance': _acceptance(row, accepts.get(task_id)),
            'workspace': workspace, 'conversation_links': links.get(task_id, []),
            'created_at': row['created_at'],
            'updated_at': m['updated_at'] if m else max(filter(None, (row['created_at'], row['started_at'],
                                                                         row['completed_at']))),
            'revision': m['revision'] if m else 0,
        })
    return out


def _task(conn, task_id):
    records = _task_records(conn, [task_id])
    if not records:
        raise HTTPException(404, f'No task {task_id!r}.')
    return records[0]


def thread_url(environment_id, thread_id):
    """Build a hosted URL without resolving or requesting its origin."""
    if not environment_id or not thread_id:
        return None
    origin = os.environ.get('HERMES_T3_HOSTED_URL', 'https://app.t3.codes')
    try:
        parsed = urlsplit(origin)
        host = parsed.hostname
        loopback = host == 'localhost'
        if host and not loopback:
            try:
                loopback = ipaddress.ip_address(host).is_loopback
            except ValueError:
                pass
        valid = (bool(host) and parsed.scheme in ('https', 'http')
                 and (parsed.scheme == 'https' or loopback)
                 and parsed.username is None and parsed.password is None
                 and not parsed.path and not parsed.query and not parsed.fragment
                 and not any(c.isspace() or ord(c) < 32 for c in origin)
                 and not any(c in origin for c in ('?', '#', '\\')))
        parsed.port  # Reject malformed ports even though this function never connects.
        if not valid:
            origin = 'https://app.t3.codes'
    except ValueError:
        origin = 'https://app.t3.codes'
    segments = [quote(value, safe='-_').replace('.', '%2E').replace('~', '%7E')
                for value in (environment_id, thread_id)]
    return origin + '/' + '/'.join(segments)


def thread_desktop_url(environment_id, thread_id):
    ids = (environment_id, thread_id)
    if not all(isinstance(value, str) and value not in ('.', '..')
               and re.fullmatch(r'[A-Za-z0-9._~:-]{1,200}', value) for value in ids):
        return None
    return 't3code://threads/' + '/'.join(quote(value, safe='-_') for value in ids)


def _link_record(row):
    return {'link_id': row['link_id'], 'task_id': row['task_id'], 'provider': row['provider'],
            'environment_id': row['environment_id'], 'thread_id': row['thread_id'], 'role': row['role'],
            'primary': bool(row['is_primary']), 'created_at': row['created_at'],
            'url': thread_url(row['environment_id'], row['thread_id']) if row['provider'] == 't3' else None,
            'desktop_url': thread_desktop_url(row['environment_id'], row['thread_id']) if row['provider'] == 't3' else None}


# --- write guards ----------------------------------------------------------

def _require_revision(if_match, current, record):
    if if_match is None:
        raise HTTPException(428, 'Send If-Match with the revision you last read.')
    try:
        expected = int(if_match.strip().strip('"').removeprefix('W/').strip('"'))
    except ValueError:
        raise HTTPException(400, 'If-Match must be a revision number.') from None
    if expected != current:
        raise HTTPException(412, {'message': 'This record changed since you read it.', 'current': record})


class _Write:
    """One write transaction with idempotent replay.

    A stored response for the key is replayed before any precondition is checked,
    so a retry of a request that already succeeded never fails on its own revision.
    """

    def __init__(self, request: Request, key: Optional[str], body: Optional[BaseModel] = None):
        payload = body.model_dump(exclude_unset=True) if body is not None else None
        raw = json.dumps([request.method, request.url.path, payload], sort_keys=True)
        self.key = key.strip() if key else None
        self.hash = hashlib.sha256(raw.encode()).hexdigest()
        self.conn = None

    def __enter__(self):
        self.conn = db.get_conn()
        self.conn.execute('BEGIN IMMEDIATE')
        return self

    def replay(self):
        if not self.key:
            return None
        row = self.conn.execute('SELECT * FROM dashboard_idempotency WHERE key=?', (self.key,)).fetchone()
        if row is None:
            return None
        if row['request_hash'] != self.hash:
            raise HTTPException(409, 'This Idempotency-Key was used for a different request.')
        return JSONResponse(json.loads(row['response_json']), status_code=row['status_code'])

    def finish(self, content, status_code=200):
        if self.key:
            self.conn.execute('INSERT INTO dashboard_idempotency (key,request_hash,status_code,response_json,created_at) '
                              'VALUES (?,?,?,?,?)', (self.key, self.hash, status_code, json.dumps(content), _now()))
        self.conn.commit()
        return JSONResponse(content, status_code=status_code)

    def __exit__(self, *exc):
        self.conn.close()


# --- topics ----------------------------------------------------------------

def _require_unique_topic_name(conn, name, excluding=None):
    normalized = name.strip().casefold()
    for row in conn.execute('SELECT id,name FROM dashboard_topics WHERE archived_at IS NULL'):
        if row['id'] != excluding and row['name'].strip().casefold() == normalized:
            raise HTTPException(409, 'Ya existe un topic con ese nombre.')

@router.get('/topics')
def list_topics(include_archived: bool = False):
    conn = db.get_conn()
    try:
        return {'topics': _topics(conn, include_archived)}
    finally:
        conn.close()


@router.post('/topics', status_code=201)
def create_topic(body: NewTopic, request: Request,
                 idempotency_key: Annotated[Optional[str], Header()] = None):
    if not idempotency_key:
        raise HTTPException(428, 'Send an Idempotency-Key to create a topic.')
    with _Write(request, idempotency_key, body) as w:
        if (replayed := w.replay()) is not None:
            return replayed
        _require_unique_topic_name(w.conn, body.name)
        topic_id, now = 'topic:' + str(uuid.uuid4()), _now()
        w.conn.execute('INSERT INTO dashboard_topics (id,name,created_at,updated_at,revision) VALUES (?,?,?,?,1)',
                       (topic_id, body.name, now, now))
        sprint_editor.touch_outline(w.conn, add_topic=topic_id, position=body.position)
        return w.finish(_topic_record(_topic(w.conn, topic_id)), 201)


@router.get('/topics/{topic_id}')
def read_topic(topic_id: str):
    conn = db.get_conn()
    try:
        return _topic_record(_topic(conn, topic_id))
    finally:
        conn.close()


def _change_topic(request, topic_id, body, if_match, idempotency_key):
    with _Write(request, idempotency_key, body) as w:
        if (replayed := w.replay()) is not None:
            return replayed
        row = _topic(w.conn, topic_id)
        _require_revision(if_match, row['revision'], _topic_record(row))
        name = body.name if body.name is not None else row['name']
        if body.name is not None:
            _require_unique_topic_name(w.conn, name, topic_id)
        archived_at = row['archived_at']
        if body.archived is not None:
            archived_at = (archived_at or _now()) if body.archived else None
        if (name, archived_at) != (row['name'], row['archived_at']):
            w.conn.execute('UPDATE dashboard_topics SET name=?,archived_at=?,updated_at=?,revision=revision+1 '
                           'WHERE id=?', (name, archived_at, _now(), topic_id))
            sprint_editor.touch_outline(w.conn)
        return w.finish(_topic_record(_topic(w.conn, topic_id)))


@router.patch('/topics/{topic_id}')
def update_topic(topic_id: str, body: TopicChange, request: Request,
                 if_match: Annotated[Optional[str], Header()] = None,
                 idempotency_key: Annotated[Optional[str], Header()] = None):
    """Rename, archive (`archived: true`) or restore (`archived: false`) a topic."""
    return _change_topic(request, topic_id, body, if_match, idempotency_key)


@router.delete('/topics/{topic_id}')
def archive_topic(topic_id: str, request: Request,
                  if_match: Annotated[Optional[str], Header()] = None,
                  idempotency_key: Annotated[Optional[str], Header()] = None):
    """Archive: the topic and its task memberships stay; the outline hides it."""
    return _change_topic(request, topic_id, TopicChange(archived=True), if_match, idempotency_key)


# --- tasks -----------------------------------------------------------------

@router.get('/task-catalog')
def task_catalog(topic_id: Optional[str] = None, other: bool = False,
                 q: Annotated[str, Query(max_length=500)] = '',
                 limit: Annotated[int, Query(ge=1, le=100)] = 50,
                 cursor: Annotated[Optional[str], Query(max_length=4096)] = None):
    """Read bounded task summaries across sprints, without changing the sprint snapshot."""
    if other and topic_id is not None:
        raise HTTPException(400, 'Choose a topic or Other tasks, not both.')
    _ensure_tracking()
    conn = db.get_conn()
    try:
        conn.execute('BEGIN')
        epoch, seq = _epoch_and_seq(conn)
        version = f'{epoch}.{seq}'
        selector = [topic_id, other, q.strip().casefold()]
        after = ''
        if cursor:
            try:
                saved = json.loads(base64.urlsafe_b64decode(cursor + '=' * (-len(cursor) % 4)))
                if (not isinstance(saved, list) or len(saved) != 3 or
                        saved[1] != selector or not isinstance(saved[2], str)):
                    raise ValueError()
            except (ValueError, TypeError, UnicodeDecodeError):
                raise HTTPException(400, 'Invalid task catalog cursor.') from None
            if saved[0] != version:
                raise HTTPException(409, 'Task catalog changed. Refresh the folder.')
            after = saved[2]
        where = ["t.archived_at IS NULL", "t.status != 'archived'"]
        params = []
        if topic_id is not None:
            where.append('m.topic_id=?')
            params.append(topic_id)
        if other:
            where.append('p.id IS NULL')
        if selector[2]:
            where.append('(instr(lower(t.title),?)>0 OR instr(lower(t.id),?)>0)')
            params.extend([selector[2], selector[2]])
        joined = ('FROM tasks t LEFT JOIN dashboard_task_meta m ON m.task_id=t.id '
                  'LEFT JOIN dashboard_topics p ON p.id=m.topic_id AND p.archived_at IS NULL ')
        predicate = ' AND '.join(where)
        total = conn.execute('SELECT count(*) ' + joined + 'WHERE ' + predicate, params).fetchone()[0]
        rows = conn.execute(
            'SELECT t.id,t.title,t.status,t.reviewed_at,t.sprint_id,m.topic_id,m.revision ' + joined +
            'WHERE ' + predicate + ' AND t.id>? ORDER BY t.id LIMIT ?',
            [*params, after, limit + 1]).fetchall()
        more = len(rows) > limit
        rows = rows[:limit]
        tasks = [{'task_id': row['id'], 'title': row['title'],
                  'status': 'review' if row['status'] == 'done' and row['reviewed_at'] is None else row['status'],
                  'native_status': row['status'], 'topic_id': row['topic_id'],
                  'sprint_id': row['sprint_id'], 'revision': row['revision'] or 0}
                 for row in rows]
        next_cursor = base64.urlsafe_b64encode(json.dumps(
            [version, selector, rows[-1]['id']], separators=(',', ':')).encode()).decode().rstrip('=') if more else None
        cycle = sprints.get_active_cycle(conn)
        return {'tasks': tasks, 'total': total, 'next_cursor': next_cursor,
                'version': version, 'active_sprint_id': cycle['id'] if cycle else None}
    finally:
        conn.close()

@router.get('/tasks')
def list_tasks(topic_id: Optional[str] = None, sprint_id: Optional[str] = None,
               include_archived: bool = False):
    """Tasks in a topic and/or sprint; with neither filter, the active sprint."""
    conn = db.get_conn()
    try:
        conn.execute('BEGIN')
        if topic_id is None and sprint_id is None:
            cycle = sprints.get_active_cycle(conn)
            if not cycle:
                return {'tasks': []}
            sprint_id = cycle['id']
        where, params = [], []
        if topic_id is not None:
            where.append('t.id IN (SELECT task_id FROM dashboard_task_meta WHERE topic_id=?)')
            params.append(topic_id)
        if sprint_id is not None:
            where.append('t.sprint_id=?')
            params.append(sprint_id)
        if not include_archived:
            where.append("t.archived_at IS NULL AND t.status != 'archived'")
        ids = [r[0] for r in conn.execute(f"SELECT t.id FROM tasks t WHERE {' AND '.join(where)} "
                                          "ORDER BY COALESCE(t.board_order,2000000000), t.created_at, t.id", params)]
        return {'tasks': _task_records(conn, ids)}
    finally:
        conn.close()


@router.get('/tasks/{task_id}')
def read_task(task_id: str):
    conn = db.get_conn()
    try:
        conn.execute('BEGIN')
        return _task(conn, task_id)
    finally:
        conn.close()


@router.patch('/tasks/{task_id}')
def update_task(task_id: str, body: TaskChange, request: Request,
                if_match: Annotated[Optional[str], Header()] = None,
                idempotency_key: Annotated[Optional[str], Header()] = None):
    """Edit fields, status or topic in one transaction. `topic_id: null` clears the topic.
    Status cannot be set to done here: acceptance is POST /api/tasks/{id}/accept."""
    fields = body.model_fields_set
    status_change = None
    with _Write(request, idempotency_key, body) as w:
        if (replayed := w.replay()) is not None:
            return replayed
        current = _task(w.conn, task_id)
        _require_revision(if_match, current['revision'], current)
        if 'topic_id' in fields and body.topic_id is not None:
            topic = _topic(w.conn, body.topic_id)
            if topic['archived_at'] is not None:
                raise HTTPException(422, f'Topic {body.topic_id!r} is archived.')
        res = sprints.write_task_fields(w.conn, task_id, title=body.title, body=body.description,
                                        priority=body.priority, due_date=body.due_date, via='api_v1',
                                        starred=body.starred)
        if res.get('status') == 'error':
            raise HTTPException(422, res['error'])
        if body.status is not None and body.status != current['native_status']:
            status_change = (body.status, sprints.write_task_status(w.conn, task_id, body.status))
        if 'topic_id' in fields and sprint_editor.set_task_topic(w.conn, task_id, body.topic_id):
            sprint_editor.touch_outline(w.conn)
        response = w.finish(_task(w.conn, task_id))
    if status_change:
        sprints.after_task_status(task_id, status_change[0], status_change[1])
    return response


@router.post('/tasks/{task_id}/complete')
def complete_task(task_id: str, body: TaskCompletion, request: Request,
                  if_match: Annotated[Optional[str], Header()] = None,
                  idempotency_key: Annotated[Optional[str], Header()] = None):
    with _Write(request, idempotency_key, body) as w:
        if (replayed := w.replay()) is not None:
            return replayed
        current = _task(w.conn, task_id)
        _require_revision(if_match, current['revision'], current)
        if current['status'] != 'in_progress' or current['archived']:
            raise HTTPException(409, 'Only a work-in-progress task can be completed from a thread.')
        links = w.conn.execute(
            'SELECT task_id,role FROM dashboard_task_links WHERE provider=? '
            'AND environment_id=? AND thread_id=?',
            ('t3', body.environment_id, body.thread_id)).fetchall()
        active = {row['task_id'] for row in links if row['role'] in ('active', 'active_source')}
        selected = active or {row['task_id'] for row in links if row['role'] is None}
        if selected != {task_id}:
            raise HTTPException(409, 'The task linked to this thread changed. Refresh before completing it.')
        previous = sprints.write_task_status(w.conn, task_id, 'done')
        response = w.finish(_task(w.conn, task_id))
    sprints.after_task_status(task_id, 'done', previous)
    return response


# --- conversation links ----------------------------------------------------

def _links(conn, task_id):
    return [_link_record(r) for r in conn.execute(
        'SELECT * FROM dashboard_task_links WHERE task_id=? ORDER BY is_primary DESC, created_at, link_id',
        (task_id,))]


def _bump_task(conn, task_id):
    conn.execute('INSERT INTO dashboard_task_meta (task_id,revision,updated_at) VALUES (?,1,?) '
                 'ON CONFLICT(task_id) DO UPDATE SET revision=revision+1,updated_at=excluded.updated_at',
                 (task_id, _now()))


def _set_primary(conn, task_id, link_id):
    conn.execute('UPDATE dashboard_task_links SET is_primary=0 WHERE task_id=? AND is_primary=1 AND link_id!=?',
                 (task_id, link_id))
    conn.execute('UPDATE dashboard_task_links SET is_primary=1 WHERE link_id=? AND is_primary=0', (link_id,))


def _promote_oldest(conn, task_id):
    if conn.execute('SELECT 1 FROM dashboard_task_links WHERE task_id=? AND is_primary=1', (task_id,)).fetchone():
        return
    oldest = conn.execute('SELECT link_id FROM dashboard_task_links WHERE task_id=? ORDER BY created_at, link_id '
                          'LIMIT 1', (task_id,)).fetchone()
    if oldest:
        _set_primary(conn, task_id, oldest['link_id'])


@router.get('/tasks/{task_id}/conversation-links')
def list_links(task_id: str):
    conn = db.get_conn()
    try:
        _task(conn, task_id)
        return {'links': _links(conn, task_id)}
    finally:
        conn.close()


@router.put('/tasks/{task_id}/conversation-links')
def attach_link(task_id: str, body: LinkAttach, request: Request,
                idempotency_key: Annotated[Optional[str], Header()] = None):
    """Attach a conversation; attaching the same (provider, environment, thread) again
    updates it. The first link is primary; `primary: true` moves primary here."""
    with _Write(request, idempotency_key, body) as w:
        if (replayed := w.replay()) is not None:
            return replayed
        return w.finish(_attach_link(w.conn, task_id, body))


def _attach_link(conn, task_id, body):
    _task(conn, task_id)
    row = conn.execute('SELECT * FROM dashboard_task_links WHERE task_id=? AND provider=? AND '
                         'environment_id=? AND thread_id=?',
                         (task_id, body.provider, body.environment_id, body.thread_id)).fetchone()
    changed = False
    if row is None:
        link_id, changed = 'link_' + uuid.uuid4().hex[:12], True
        conn.execute('INSERT INTO dashboard_task_links (link_id,task_id,provider,environment_id,thread_id,'
                       'role,is_primary,created_at) VALUES (?,?,?,?,?,?,0,?)',
                       (link_id, task_id, body.provider, body.environment_id, body.thread_id, body.role, _now()))
    else:
        link_id = row['link_id']
        if 'role' in body.model_fields_set and body.role != row['role']:
            conn.execute('UPDATE dashboard_task_links SET role=? WHERE link_id=?', (body.role, link_id))
            changed = True
    before = conn.execute('SELECT link_id FROM dashboard_task_links WHERE task_id=? AND is_primary=1',
                            (task_id,)).fetchone()
    if body.primary:
        _set_primary(conn, task_id, link_id)
    elif body.primary is False and before and before['link_id'] == link_id:
        others = conn.execute('SELECT link_id FROM dashboard_task_links WHERE task_id=? AND link_id!=? '
                                'ORDER BY created_at, link_id LIMIT 1', (task_id, link_id)).fetchone()
        if others:
            _set_primary(conn, task_id, others['link_id'])
    _promote_oldest(conn, task_id)
    after = conn.execute('SELECT link_id FROM dashboard_task_links WHERE task_id=? AND is_primary=1',
                           (task_id,)).fetchone()
    if changed or (before and before['link_id']) != (after and after['link_id']):
        _bump_task(conn, task_id)
    link = _link_record(conn.execute('SELECT * FROM dashboard_task_links WHERE link_id=?', (link_id,)).fetchone())
    return {'link': link, 'task_revision': _task(conn, task_id)['revision']}


@router.delete('/tasks/{task_id}/conversation-links/{link_id}')
def detach_link(task_id: str, link_id: str, request: Request,
                idempotency_key: Annotated[Optional[str], Header()] = None):
    """Detach a link; detaching one that is already gone succeeds with `deleted: false`."""
    with _Write(request, idempotency_key) as w:
        if (replayed := w.replay()) is not None:
            return replayed
        _task(w.conn, task_id)
        deleted = w.conn.execute('DELETE FROM dashboard_task_links WHERE link_id=? AND task_id=?',
                                 (link_id, task_id)).rowcount > 0
        if deleted:
            _promote_oldest(w.conn, task_id)
            _bump_task(w.conn, task_id)
        return w.finish({'deleted': deleted, 'task_revision': _task(w.conn, task_id)['revision']})


# --- operator-started T3 threads ---------------------------------------------

_THREAD_PROBE_TIMEOUT = 5
_THREAD_PROBE_RETRY = 30
_THREAD_START_TIMEOUT = 30
_THREAD_PROJECT_TIMEOUT = 10
_thread_clock = time.monotonic
_thread_capability = {}
_thread_projects_cache = {}
_thread_projects_guard = threading.Lock()
_thread_created = {}
_thread_active = set()
_thread_guard = threading.Lock()
_thread_probe_guard = threading.Lock()


def _thread_binary():
    candidate = os.environ.get('HERMES_T3_BIN') or 't3'
    return shutil.which(candidate)


def thread_launch_available():
    """Lazy capability probe; importing the dashboard never starts a command."""
    candidate = os.environ.get('HERMES_T3_BIN') or 't3'
    with _thread_probe_guard:
        now = _thread_clock()
        same = _thread_capability.get('candidate') == candidate
        if same and now < _thread_capability.get('expires', 0):
            return _thread_capability['available']
        binary = _thread_binary()
        available = False
        lifetime = 600
        if binary:
            try:
                output = _thread_command([binary, 'thread', 'start', '--help'], '', _THREAD_PROBE_TIMEOUT, 65536)
                # Old clients can print general help with exit 0 or lack the permission flag.
                available = b'thread start' in output and bool(
                    re.search(rb'(?<![\w-])--runtime-mode(?![\w-])', output)
                )
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                # A probe that ran out of time or could not start gave no answer, which is not
                # "unavailable": keep what this binary answered before and ask again soon. A command
                # that ran and failed (an old client) did answer, and is cached like any answer.
                if isinstance(error, (OSError, subprocess.TimeoutExpired)) or str(error) == 'timeout':
                    available = bool(same and _thread_capability.get('available'))
                    lifetime = _THREAD_PROBE_RETRY
        _thread_capability.update(candidate=candidate, available=available,
                                  expires=_thread_clock() + lifetime)
        return available


def _thread_message(task, project, topic):
    header = (f"Tarea {task['task_id']}: {task['title']}\n"
              f"Proyecto: {project} · Topic: {topic or '—'} · Estado: {task['status']} · "
              f"Fecha: {task['due_date'] or '—'}\n\n")
    footer = (f"\n\nCuando avances o termines, usa la skill task-update con la tarea {task['task_id']}: "
              "comenta lo hecho y propón el estado. No lo cambies tú.")
    # A task's steps are checklist lines inside its description, so they are not listed a second time.
    description = task['description'] or '(sin descripción)'
    room = max(0, 20000 - len(header) - len(footer))
    if len(description) > room:
        description = description[:max(0, room - 1)] + ('…' if room else '')
    return header + description + footer


def _thread_command(args, message, timeout, limit, errors=None):
    """Bound concurrent pipe IO, including help and project listing; never use a shell.

    With an `errors` bytearray, standard error is drained and its first 4096 bytes kept there for the caller's
    own decisions; that text is never returned to an HTTP client or logged. Otherwise it goes to DEVNULL.
    """
    process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL if errors is None else subprocess.PIPE)
    output = bytearray()
    pending = memoryview(message.encode('utf-8'))
    deadline = time.monotonic() + timeout
    try:
        with selectors.DefaultSelector() as selector:
            pipes = [(process.stdin, selectors.EVENT_WRITE), (process.stdout, selectors.EVENT_READ)]
            if errors is not None:
                pipes.append((process.stderr, selectors.EVENT_READ))
            for pipe, event in pipes:
                os.set_blocking(pipe.fileno(), False)
                selector.register(pipe, event)
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ValueError('timeout')
                for key, _ in selector.select(remaining):
                    if key.fileobj is process.stdin:
                        pending = pending[os.write(process.stdin.fileno(), pending[:8192]):]
                        if not pending:
                            selector.unregister(process.stdin)
                            process.stdin.close()
                    elif key.fileobj is process.stderr:
                        # Keep a bounded prefix and discard the rest so the child never blocks on a full pipe.
                        chunk = os.read(process.stderr.fileno(), 8192)
                        if not chunk:
                            selector.unregister(process.stderr)
                        else:
                            errors.extend(chunk[:4096 - len(errors)])
                    else:
                        chunk = os.read(process.stdout.fileno(), min(8192, limit - len(output)))
                        if not chunk:
                            selector.unregister(process.stdout)
                        else:
                            output.extend(chunk)
                            if len(output) >= limit:
                                raise ValueError('output limit')
            if process.wait(timeout=max(.001, deadline - time.monotonic())) != 0:
                raise ValueError('command failed')
        return bytes(output)
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
        for pipe in (process.stdin, process.stdout, process.stderr):
            if pipe is not None:
                pipe.close()


def _thread_model_flags():
    """Provider and model for a project without a default model, or None when either setting is missing or invalid."""
    provider = os.environ.get('HERMES_T3_PROVIDER') or ''
    model = os.environ.get('HERMES_T3_MODEL') or ''
    if (re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}', provider)
            and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}', model)):
        return ['--provider', provider, '--model', model]
    return None


def _start_thread(binary, title, project, message):
    command = [binary, 'thread', 'start', '--json', '--runtime-mode', 'full-access']
    deadline = time.monotonic() + _THREAD_START_TIMEOUT
    model_fact = None

    def remaining():
        timeout = deadline - time.monotonic()
        if timeout <= 0:
            raise ValueError('timeout')
        return timeout

    errors = bytearray()
    try:
        output = _thread_command([*command, '--title', title[:80], project, '-'],
                                 message, _THREAD_START_TIMEOUT, 65536, errors)
    except ValueError:
        # T3 defaults win. Only a missing default permits one model-specific retry.
        if b'no default model' not in bytes(errors).lower():
            raise
        remaining()
        model_flags = None
        try:
            history = json.loads(_thread_command(
                [binary, 'thread', 'list', '--project', project, '--json'], '', remaining(), 1024 * 1024))
            if isinstance(history, list):
                for item in history:
                    if not isinstance(item, dict) or item.get('parentThreadId') is not None:
                        continue
                    provider, model = item.get('providerInstanceId'), item.get('model')
                    if (isinstance(provider, str) and isinstance(model, str)
                            and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}', provider)
                            and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}', model)):
                        model_flags = ['--provider', provider, '--model', model]
                        break
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        source = 'project_history'
        if model_flags is None:
            model_flags = _thread_model_flags()
            source = 'reserve'
        if model_flags is None:
            raise HTTPException(409, 'T3 no tiene modelo por defecto para esa carpeta. '
                                'Elige uno en T3 y vuelve a intentar.') from None
        model_fact = {'provider': model_flags[1], 'model': model_flags[3], 'source': source}
        output = _thread_command([*command, *model_flags, '--title', title[:80],
                                  project, '-'], message, remaining(), 65536)
    result = json.loads(output)
    thread_id = result.get('threadId') if isinstance(result, dict) else None
    if (not isinstance(thread_id, str) or not 1 <= len(thread_id) <= 200
            or any(unicodedata.category(char) == 'Cc' for char in thread_id)):
        raise ValueError('invalid thread id')
    return thread_id, model_fact


def _project_entries(raw):
    value = json.loads(raw)
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ValueError('invalid project list')
    entries, seen = [], set()
    for item in value:
        if not all(key in item for key in ('id', 'title', 'workspaceRoot')):
            raise ValueError('invalid project shape')
        if item.get('archivedAt') is not None or item.get('deletedAt') is not None:
            continue
        identifier, title, path = item['id'], item['title'], item['workspaceRoot']
        if any(not isinstance(text, str) or not 1 <= len(text) <= 200
               or any(unicodedata.category(char) == 'Cc' for char in text) for text in (identifier, title)):
            continue
        # The id becomes an argument of the T3 command: one that starts with a dash would read as an option.
        if not isinstance(path, str) or not path or identifier in seen or identifier.startswith('-'):
            continue
        seen.add(identifier)
        entries.append({'id': identifier, 'title': title, 'path': path})
    return sorted(entries, key=lambda item: (item['title'], item['path']))


def _thread_projects():
    from .outline import bridge
    filename = (os.environ.get('HERMES_T3_PROJECTS_FILE')
                or str(bridge.agent_token_path().parent / 't3-projects.json'))
    key = (os.environ.get('HERMES_T3_BIN') or 't3', filename)
    with _thread_projects_guard:
        if _thread_projects_cache.get('key') == key and _thread_clock() < _thread_projects_cache.get('expires', 0):
            return _thread_projects_cache['value']
        entries, source = None, 'none'
        binary = _thread_binary()
        if binary:
            try:
                deadline = time.monotonic() + _THREAD_PROJECT_TIMEOUT
                help_text = _thread_command([binary, 'project', 'list', '--help'], '',
                                            _THREAD_PROJECT_TIMEOUT, 262144)
                if b'project list' in help_text:
                    output = _thread_command([binary, 'project', 'list', '--json'], '',
                                             max(.001, deadline - time.monotonic()), 262144)
                    entries, source = _project_entries(output), 't3'
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        if entries is None:
            try:
                # Nonblocking open avoids hanging on a FIFO; validate the opened file, not a prior stat.
                descriptor = os.open(filename, os.O_RDONLY | os.O_NONBLOCK)
                with os.fdopen(descriptor, 'rb') as stream:
                    info = os.fstat(stream.fileno())
                    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022 or info.st_size > 262144:
                        raise ValueError('unsafe project file')
                    raw = stream.read(262145)
                    if len(raw) > 262144:
                        raise ValueError('project file too large')
                    entries, source = _project_entries(raw), 'file'
            except (OSError, ValueError):
                entries = []
        value = {'projects': entries, 'source': source}
        _thread_projects_cache.update(key=key, expires=_thread_clock() + 60, value=value)
        return value


def _require_thread_operator(request):
    from . import api
    from .outline import bridge, proposals
    header = request.headers.get('authorization', '')
    bearer = header[7:].strip() if header.startswith('Bearer ') else ''
    if proposals.member_for_token(bridge.agent_token_path(), bearer):
        raise HTTPException(403, 'Solo el operador puede elegir un proyecto de T3.')
    if not api._outline_can_write(request):
        raise HTTPException(401, 'Inicia sesión para elegir un proyecto de T3.')


@router.get('/tasks/{task_id}/thread/projects')
def task_thread_projects(task_id: str, request: Request):
    _require_thread_operator(request)
    conn = db.get_conn()
    try:
        task = _task(conn, task_id)
        project = conn.execute('SELECT repo_path FROM projects WHERE id=?', (task['project_id'],)).fetchone()
        repo_path = project['repo_path'] if project else None
    finally:
        conn.close()
    value = _thread_projects()
    default = next((item['id'] for item in value['projects'] if item['path'] == repo_path), None)
    return {**value, 'default': default}


class ThreadProject(BaseModel):
    model_config = ConfigDict(extra='forbid')
    project: Optional[str] = None


@router.post('/tasks/{task_id}/thread', status_code=201)
def create_task_thread(task_id: str, request: Request, body: Optional[ThreadProject] = None):
    conn = db.get_conn()
    try:
        tasks = _task_records(conn, [task_id])
        if not tasks:
            raise HTTPException(404, 'No se encontró la tarea.')
        task = tasks[0]
        project = conn.execute('SELECT name,repo_path FROM projects WHERE id=?', (task['project_id'],)).fetchone()
        repo_path = project['repo_path'] if project else None
        chosen = body.project if body else None
        if chosen is not None:
            if not any(item['id'] == chosen for item in _thread_projects()['projects']):
                raise HTTPException(422, 'Ese proyecto de T3 no existe.')
            destination = chosen
        else:
            if not repo_path:
                raise HTTPException(409, 'Elige un proyecto de T3.')
            if not os.path.isabs(repo_path) or not os.path.isdir(repo_path):
                raise HTTPException(409, 'Este proyecto no tiene repositorio.')
            destination = repo_path
        if not thread_launch_available():
            raise HTTPException(503, 'Esta máquina necesita una versión de T3 que admita --runtime-mode para crear threads.')
        topic = conn.execute('SELECT name FROM dashboard_topics WHERE id=?', (task['topic_id'],)).fetchone()
        environment = os.environ.get('HERMES_T3_ENVIRONMENT_ID')
        if not environment:
            row = conn.execute(
                "SELECT environment_id FROM dashboard_task_links WHERE provider='t3' AND environment_id!='' "
                'GROUP BY environment_id ORDER BY count(*) DESC,environment_id LIMIT 1',
            ).fetchone()
            environment = row['environment_id'] if row else None
    finally:
        conn.close()
    # Claim only this task while the external command runs; never hold a database write lock around it.
    with _thread_guard:
        now = _thread_clock()
        for key in list(_thread_created):
            if now - _thread_created[key] >= 30:
                del _thread_created[key]
        if task_id in _thread_active or task_id in _thread_created:
            raise HTTPException(429, 'Ya se creó un thread hace un momento.')
        _thread_active.add(task_id)
    try:
        try:
            thread_id, model_fact = _start_thread(
                _thread_binary(), task['title'], destination,
                _thread_message(task, project['name'] if project else '—', topic['name'] if topic else None),
            )
        except (OSError, ValueError, subprocess.SubprocessError):
            raise HTTPException(502, 'T3 no pudo crear el thread.') from None
        with _thread_guard:
            _thread_created[task_id] = _thread_clock()
        primary = False
        if environment:
            try:
                with _Write(request, None) as w:
                    # Command IDs allow 200 chars; the public attachment route keeps its existing 160-char rule.
                    body = LinkAttach.model_construct(
                        provider='t3', environment_id=environment, thread_id=thread_id, role='desde tareas',
                        primary=not bool(w.conn.execute(
                            'SELECT 1 FROM dashboard_task_links WHERE task_id=? AND is_primary=1',
                            (task_id,),
                        ).fetchone()),
                    )
                    link = _attach_link(w.conn, task_id, body)['link']
                    w.conn.commit()
                    primary = link['primary']
            except Exception:
                # The thread already exists: report it truthfully, without inviting a blind retry.
                environment = None
        return {'thread_id': thread_id, 'environment_id': environment,
                'linked': environment is not None, 'primary': primary, 'model': model_fact,
                'url': thread_url(environment, thread_id),
                'desktop_url': thread_desktop_url(environment, thread_id)}
    finally:
        with _thread_guard:
            _thread_active.discard(task_id)


# --- sync ------------------------------------------------------------------

def _ensure_tracking():
    """Repair missing triggers before serving sync; a repair starts a new epoch."""
    conn = db.get_conn()
    try:
        if not missing_triggers(conn) and conn.execute(
                "SELECT 1 FROM dashboard_sync_state WHERE key='epoch'").fetchone():
            return
        conn.execute('BEGIN IMMEDIATE')
        install_tracking(conn, rotate_epoch=not conn.execute(
            "SELECT 1 FROM dashboard_sync_state WHERE key='epoch'").fetchone())
        conn.commit()
    finally:
        conn.close()


def _epoch_and_seq(conn):
    epoch = conn.execute("SELECT value FROM dashboard_sync_state WHERE key='epoch'").fetchone()[0]
    seq = conn.execute('SELECT COALESCE(MAX(seq),0) FROM dashboard_change_log').fetchone()[0]
    return epoch, seq


def _sprint_record(cycle):
    return None if cycle is None else {k: cycle.get(k) for k in
                                       ('id', 'name', 'goal', 'status', 'start_date', 'end_date')}


@router.get('/sync/snapshot')
def snapshot():
    """Topics, the active sprint's tasks and outline, and the cursor they are consistent with."""
    _ensure_tracking()
    conn = db.get_conn()
    try:
        conn.execute('BEGIN')
        epoch, seq = _epoch_and_seq(conn)
        cycle = sprints.get_active_cycle(conn)
        tasks, groups, revision = sprint_editor.outline(conn, cycle['id']) if cycle else ([], [], 0)
        return {'cursor': f'{epoch}.{seq}', 'active_sprint': _sprint_record(cycle),
                'topics': _topics(conn), 'tasks': _task_records(conn, [t['id'] for t in tasks]),
                'current_focus': current_focus.read(conn),
                'outline': {'sprint_id': cycle['id'] if cycle else None, 'revision': revision, 'groups': groups}}
    finally:
        conn.close()


@router.get('/sync/changes')
def changes(cursor: Annotated[str, Query(min_length=3)]):
    """Changes after `cursor`, one entry per changed record with its current state or a
    tombstone. 410 means resnapshot: the epoch changed or the gap is too large."""
    _ensure_tracking()
    try:
        epoch_in, seq_in = cursor.rsplit('.', 1)
        seq_in = int(seq_in)
    except ValueError:
        raise HTTPException(400, 'Malformed cursor.') from None
    conn = db.get_conn()
    try:
        conn.execute('BEGIN')
        epoch, seq = _epoch_and_seq(conn)
        if epoch_in != epoch or seq_in > seq:
            raise HTTPException(410, 'This cursor is from another epoch. Take a new snapshot.')
        latest = {}
        for row in conn.execute('SELECT entity, entity_id, MAX(seq) AS seq FROM dashboard_change_log '
                                'WHERE seq > ? GROUP BY entity, entity_id ORDER BY 3 LIMIT ?',
                                (seq_in, MAX_CHANGES + 1)):
            latest[(row['entity'], row['entity_id'])] = row['seq']
        if len(latest) > MAX_CHANGES:
            raise HTTPException(410, 'Too many changes since this cursor. Take a new snapshot.')
        cycle = sprints.get_active_cycle(conn)
        task_ids = [eid for (entity, eid) in latest if entity == 'task']
        tasks = {t['task_id']: t for t in _task_records(conn, task_ids)}
        out = []
        for (entity, eid), at in latest.items():
            record = None
            if entity == 'task':
                record = tasks.get(eid)
            elif entity == 'topic':
                row = conn.execute('SELECT * FROM dashboard_topics WHERE id=?', (eid,)).fetchone()
                record = row and _topic_record(row)
            elif entity == 'outline':
                if not cycle or cycle['id'] != eid:
                    continue
                _tasks, groups, revision = sprint_editor.outline(conn, eid)
                record = {'sprint_id': eid, 'revision': revision, 'groups': groups}
            elif entity == 'sprint':
                row = conn.execute('SELECT * FROM sprints WHERE id=?', (eid,)).fetchone()
                record = row and _sprint_record(dict(row))
            out.append({'entity': entity, 'id': eid, 'seq': at,
                        'op': 'upsert' if record else 'delete', 'record': record})
        return {'cursor': f'{epoch}.{seq}', 'active_sprint_id': cycle['id'] if cycle else None,
                'current_focus': current_focus.read(conn), 'changes': out}
    finally:
        conn.close()
