"""Prepared task batches. Only the operator can turn items into tasks."""
import hashlib
import json
import secrets
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse


HORIZONS = ('today', 'week', 'next', 'later')


def validate_item(body):
    from . import capture
    allowed = {'title', 'horizon', 'project_id', 'topic_id', 'description', 'checklist', 'due_date', 'starred'}
    if not {'title', 'horizon'} <= body.keys() or body.keys() - allowed:
        raise HTTPException(422, "Crear requiere título y horizonte.")
    if not capture.plain(body['title'], 500) or body['horizon'] not in HORIZONS:
        raise HTTPException(422, "Título u horizonte inválido.")
    for name in ('project_id','topic_id'):
        if name in body and not capture.plain(body[name]):
            raise HTTPException(422, "Identificador inválido.")
    if 'description' in body and not capture.plain(body['description'],20000,True,True):
        raise HTTPException(422, "Descripción inválida.")
    if 'checklist' in body and (not isinstance(body['checklist'],list) or len(body['checklist'])>50
            or not all(capture.plain(item,500) for item in body['checklist'])):
        raise HTTPException(422, "Lista inválida.")
    if 'due_date' in body:
        try:
            capture.iso(body['due_date'])
        except (ValueError,TypeError):
            raise HTTPException(422, "Fecha inválida.") from None
    if 'starred' in body and type(body['starred']) is not bool:
        raise HTTPException(422, "La estrella debe ser booleana.")
    return body

def without_empty(item):
    """Null in an optional field means it was left empty: the same as leaving the key out."""
    return {k: v for k, v in item.items()
            if not (k in ('project_id', 'topic_id', 'due_date') and v is None)}


def normalize(item):
    return {'horizon': 'next', **without_empty(item)}


def shape_errors(items):
    """Reuse single-create shape rules; null optional ids mean no selection."""
    if not isinstance(items, list) or not 1 <= len(items) <= 50:
        return [{'detail': 'Indica entre 1 y 50 tareas.'}]
    errors = []
    for index, item in enumerate(items):
        try:
            if not isinstance(item, dict):
                raise HTTPException(422, 'Formato de tarea inválido.')
            validate_item(normalize(item))
        except (HTTPException, TypeError) as error:
            errors.append({'index': index, 'detail': getattr(error, 'detail', 'Formato de tarea inválido.')})
    return errors


def ensure_schema(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS outline_task_batches (
        id TEXT PRIMARY KEY, author TEXT NOT NULL, origin TEXT, title TEXT NOT NULL,
        title_key TEXT NOT NULL, note TEXT NOT NULL, items TEXT NOT NULL,
        state TEXT NOT NULL DEFAULT 'open', created_at INTEGER NOT NULL,
        resolved_at INTEGER, resolved_by TEXT, result TEXT)''')
    conn.execute('''CREATE UNIQUE INDEX IF NOT EXISTS outline_batch_title
        ON outline_task_batches(author,title_key) WHERE state='open' ''')
    conn.execute('''CREATE TABLE IF NOT EXISTS outline_batch_requests (
        key TEXT PRIMARY KEY, body_hash TEXT NOT NULL, answer TEXT)''')


def open_count(conn):
    ensure_schema(conn)
    return conn.execute("SELECT count(*) FROM outline_task_batches WHERE state='open'").fetchone()[0]


class BatchInvalid(HTTPException):
    def __init__(self, errors):
        super().__init__(422, 'Hay tareas inválidas en el lote.')
        self.errors = errors


def reject_items(errors):
    if errors:
        raise BatchInvalid(errors)


def catalog(conn):
    from . import bridge
    return bridge.batch_catalog(conn)


def problems(conn, items):
    from . import bridge
    return [{'index': index, 'detail': issue[1]} for index, item in items
            if (issue := bridge.create_problem(conn, normalize(item))) is not None]


def warnings(conn, items):
    available = catalog(conn)
    projects = {p['id'] for p in available['projects']}
    topics = {t['id'] for t in available['topics']}
    result = []
    for index, item in enumerate(items):
        for field, known, sentence in [('project_id', projects, 'Proyecto desconocido.'),
                                       ('topic_id', topics, 'Topic desconocido.')]:
            if item.get(field) is not None and item[field] not in known:
                result.append({'index': index, 'detail': sentence})
    # What the operator will see as a problem: the creation checks themselves, for items whose ids exist.
    flagged = {w['index'] for w in result}
    result += problems(conn, [(index, item) for index, item in enumerate(items) if index not in flagged])
    return sorted(result, key=lambda w: w['index'])


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def reserved(conn, batch_id):
    return conn.execute('SELECT 1 FROM outline_batch_requests WHERE key=?',
                        ('batch:' + batch_id,)).fetchone() is not None


def require_open(row):
    if row['state'] != 'open':
        raise HTTPException(409, 'Ese lote ya se resolvió.')


def require_revision(row, revision):
    if fingerprint(row['items']) != revision:
        raise HTTPException(409, 'El lote cambió. Revisa las tareas actualizadas.')


def refuse_applied_twin(conn, author, key):
    """A title replaces only an open batch. Once the operator applied it, its tasks exist, and a
    new batch under the same title would hold copies of them (seen on 2026-11-26)."""
    twin = conn.execute("SELECT id, result FROM outline_task_batches WHERE author=? AND title_key=? "
                        "AND state='applied' ORDER BY resolved_at DESC LIMIT 1", (author, key)).fetchone()
    if twin is None:
        return
    result = json.loads(twin['result']) if twin['result'] else {}
    created = len(result.get('created', [])) if isinstance(result, dict) else 0
    raise HTTPException(409, f"El operador ya aplicó un lote con este título ({twin['id']}, {created} tareas "
                             'creadas). Esas tareas ya existen: manda solo las nuevas con otro título y comenta '
                             'en las existentes lo que cambió.')


def store(conn, body, author):
    from . import capture, proposals
    if (not isinstance(body, dict) or set(body) - {'title', 'note', 'tasks', 'origin', 'dry_run'}
            or type(body.get('dry_run', False)) is not bool
            or not capture.plain(body.get('title'), 120)
            or not capture.plain(body.get('note', ''), 600, empty=True)):
        raise HTTPException(422, 'Formato de lote inválido.')
    reject_items(shape_errors(body.get('tasks')))
    try:
        origin = proposals.Origin(**body['origin']).model_dump(exclude_none=True) if body.get('origin') else None
    except (ValueError, TypeError):
        raise HTTPException(422, 'Origen inválido.') from None
    if origin:
        origin.pop('declared', None)
    title = body['title'].strip()
    key = title.casefold()
    row = conn.execute("SELECT id FROM outline_task_batches WHERE author=? AND title_key=? AND state='open'",
                       (author, key)).fetchone()
    if row is None:
        refuse_applied_twin(conn, author, key)
    elif reserved(conn, row['id']):
        raise HTTPException(409, 'El operador ya inició la creación de este lote.')
    if body.get('dry_run'):
        # The agent checks its batch against the dashboard; nothing is stored.
        return {'count': len(body['tasks']), 'warnings': warnings(conn, body['tasks'])}
    if row is None and conn.execute(
            "SELECT count(*) FROM outline_task_batches WHERE author=? AND state='open'", (author,)
    ).fetchone()[0] >= 5:
        raise HTTPException(409, 'Tienes 5 lotes abiertos; espera a que el operador los resuelva.')
    batch_id = row['id'] if row else 'b_' + secrets.token_hex(6)
    values = (json.dumps(origin) if origin else None, title, body.get('note', ''),
              json.dumps(body['tasks']), int(time.time()))
    if row:
        conn.execute('UPDATE outline_task_batches SET origin=?,title=?,note=?,items=?,created_at=? WHERE id=?',
                     (*values, batch_id))
    else:
        conn.execute('INSERT INTO outline_task_batches '
                     '(origin,title,note,items,created_at,id,author,title_key) VALUES(?,?,?,?,?,?,?,?)',
                     (*values, batch_id, author, key))
    return {'id': batch_id, 'count': len(body['tasks']), 'url': '/m#lote=' + batch_id,
            'warnings': warnings(conn, body['tasks'])}


def get(conn, batch_id):
    row = conn.execute('SELECT * FROM outline_task_batches WHERE id=?', (batch_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'El lote no existe.')
    row = dict(row)
    for field in ('items', 'origin', 'result'):
        row[field] = json.loads(row[field]) if row[field] else None
    return row


def listing(conn, state, author):
    from . import bridge
    if state not in ('open', 'applied', 'dismissed'):
        raise HTTPException(422, 'Estado de lote inválido.')
    query = 'SELECT id FROM outline_task_batches WHERE state=?'
    args = [state]
    if author is not None:
        query += ' AND author=?'
        args.append(author)
    rows = []
    for found in conn.execute(query + ' ORDER BY created_at DESC,rowid DESC LIMIT 50', args).fetchall():
        row = get(conn, found['id'])
        row.pop('title_key')
        row['revision'] = fingerprint(row['items'])
        items = []
        for index, item in enumerate(row['items']):
            task = normalize(item)
            eligible = {}
            for horizon in HORIZONS:
                issue = bridge.create_problem(conn, {**task, 'horizon': horizon})
                if issue is not None:
                    eligible[horizon] = issue[1]
            detail = eligible.get(task['horizon'])
            items.append({'index': index, 'task': item, 'problems': [detail] if detail else [],
                          'allowed_horizons': [h for h in HORIZONS if h not in eligible]})
        row['items'] = items
        rows.append(row)
    return {'batches': rows, 'count': len(rows)}


def create_items(request, items, key, payload, *, batch_id=None, revision=None):
    """Reserve the body before writing; keep partial progress in single-create replay records."""
    from . import bridge
    conn = bridge.batch_connection()
    try:
        ensure_schema(conn)
        conn.commit()
        conn.execute('BEGIN IMMEDIATE')
        if batch_id is not None:
            batch = get(conn, batch_id)
            require_open(batch)
            require_revision(batch, revision)
        row = conn.execute('SELECT * FROM outline_batch_requests WHERE key=?', (key,)).fetchone()
        digest = fingerprint(payload)
        if row and row['body_hash'] != digest:
            raise HTTPException(409, 'This Idempotency-Key was used for a different request.')
        if row and row['answer']:
            return JSONResponse(json.loads(row['answer']), status_code=201)
        reject_items(problems(conn, items))
        if row is None:
            conn.execute('INSERT INTO outline_batch_requests(key,body_hash) VALUES(?,?)', (key, digest))
        conn.commit()
    finally:
        conn.close()
    created, failed = [], None
    for index, item in items:
        try:
            response = bridge.mutate(request, None, normalize(item), f'{key}:{index}', create=True)
            answer = json.loads(response.body)
            created.append({'index': index, 'id': answer['row']['id'], 'title': answer['row']['title']})
        except HTTPException as error:
            failed = {'index': index, 'detail': error.detail}
            break
        except Exception:
            failed = {'index': index, 'detail': 'No se pudo crear la tarea.'}
            break
    snapshot, _ = bridge.read()
    answer = {'created': created, 'failed': failed, 'version': snapshot['version'], 'snapshot': snapshot}
    if failed is None:
        conn = bridge.batch_connection()
        try:
            conn.execute('UPDATE outline_batch_requests SET answer=? WHERE key=?', (json.dumps(answer), key))
            conn.commit()
        finally:
            conn.close()
    return JSONResponse(answer, status_code=200 if failed else 201)


def install(app, can_write):
    from . import bridge, proposals
    router = APIRouter()

    @app.exception_handler(BatchInvalid)
    async def invalid_batch(request, error):
        return JSONResponse({'detail': error.detail, 'errors': error.errors}, status_code=422)

    def identity(request, operator=False):
        supplied = request.headers.get('authorization', '')
        token = supplied[7:].strip() if supplied.startswith('Bearer ') else ''
        member = proposals.member_for_token(bridge.agent_token_path(), token)
        if member:
            if operator:
                raise HTTPException(403, 'Solo el operador puede crear tareas.')
            return member
        if not can_write(request):
            raise HTTPException(401, 'Inicia sesión para editar')
        return None

    def connection():
        conn = bridge.batch_connection()
        ensure_schema(conn)
        conn.commit()
        return conn

    @router.post('/api/v1/outline/tasks/batch')
    def create(request: Request, body: dict):
        identity(request, True)
        if set(body) - {'tasks', 'dry_run'} or type(body.get('dry_run', False)) is not bool:
            raise HTTPException(422, 'Formato de lote inválido.')
        reject_items(shape_errors(body.get('tasks')))
        key = request.headers.get('idempotency-key')
        dry = body.get('dry_run', False)
        if key is None and not dry:
            raise HTTPException(422, 'Falta Idempotency-Key.')
        if key is not None and (not 1 <= len(key) <= 200 or any(not 33 <= ord(c) <= 126 for c in key)):
            raise HTTPException(422, 'Clave de captura inválida.')
        items = list(enumerate(body['tasks']))
        if dry:
            conn = connection()
            try:
                reject_items(problems(conn, items))
            finally:
                conn.close()
            return {'valid': True, 'count': len(items)}
        return create_items(request, items, key, body)

    @router.get('/api/v1/agent/catalog')
    def read_catalog(request: Request):
        identity(request)
        conn = connection()
        try:
            return catalog(conn)
        finally:
            conn.close()

    @router.post('/api/v1/agent/task-batches', status_code=201)
    def propose(request: Request, body: dict):
        author = identity(request) or 'operator'
        conn = connection()
        try:
            conn.execute('BEGIN IMMEDIATE')
            answer = store(conn, body, author)
            if 'id' not in answer:
                conn.rollback()
                return JSONResponse(answer, status_code=200)
            conn.commit()
            return answer
        finally:
            conn.close()

    @router.get('/api/v1/task-batches')
    def list_batches(request: Request, state: str = 'open'):
        author = identity(request)
        conn = connection()
        try:
            return listing(conn, state, author)
        finally:
            conn.close()

    def resolve(request, batch_id, body, apply):
        identity(request, True)
        conn = connection()
        try:
            if not apply:
                conn.execute('BEGIN IMMEDIATE')
            row = get(conn, batch_id)
            require_open(row)
            if not apply:
                if reserved(conn, batch_id):
                    raise HTTPException(409, 'La creación de este lote ya comenzó.')
                conn.execute("UPDATE outline_task_batches SET state='dismissed',resolved_at=?,resolved_by=? WHERE id=?",
                             (int(time.time()), 'operator', batch_id))
                conn.commit()
                return {'batch': {'id': batch_id, 'state': 'dismissed'}}
            indexes = body.get('indexes', list(range(len(row['items']))))
            if (set(body) - {'indexes', 'horizons', 'revision'} or not isinstance(indexes, list) or not indexes
                    or any(type(i) is not int or i < 0 or i >= len(row['items']) for i in indexes)
                    or len(set(indexes)) != len(indexes)):
                raise HTTPException(422, 'Índices inválidos.')
            horizons = body.get('horizons', {})
            revision = fingerprint(row['items'])
            selected = {str(i) for i in indexes}
            if (not isinstance(horizons, dict) or horizons.keys() - selected
                    or any(h not in HORIZONS for h in horizons.values())
                    or (horizons and 'revision' not in body)
                    or ('revision' in body and not isinstance(body['revision'], str))):
                raise HTTPException(422, 'Horizontes inválidos.')
            if 'revision' in body:
                require_revision(row, body['revision'])
            items = [(i, {**row['items'][i], 'horizon': horizons[str(i)]})
                     if str(i) in horizons else (i, row['items'][i]) for i in sorted(indexes)]
        finally:
            conn.close()
        response = create_items(request, items, 'batch:' + batch_id, {'items': items},
                                batch_id=batch_id, revision=revision)
        answer = json.loads(response.body)
        if answer['failed']:
            return response
        result = {'created': [{'index': r['index'], 'id': r['id']} for r in answer['created']],
                  'skipped': [i for i in range(len(row['items'])) if i not in indexes]}
        conn = connection()
        try:
            conn.execute('UPDATE outline_task_batches SET state=?,resolved_at=?,resolved_by=?,result=? WHERE id=?',
                         ('applied', int(time.time()), 'operator', json.dumps(result), batch_id))
            conn.commit()
        finally:
            conn.close()
        return JSONResponse({**answer, 'batch': {'id': batch_id, 'state': 'applied'}}, status_code=201)

    @router.post('/api/v1/task-batches/{batch_id}/apply')
    def apply(request: Request, batch_id: str, body: dict = {}):
        return resolve(request, batch_id, body, True)

    @router.post('/api/v1/task-batches/{batch_id}/dismiss')
    def dismiss(request: Request, batch_id: str):
        return resolve(request, batch_id, {}, False)

    app.include_router(router)
