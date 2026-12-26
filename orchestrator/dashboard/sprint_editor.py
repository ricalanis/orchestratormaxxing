"""A live outline over canonical sprint tasks, with revision-checked arrangement.

Topics are global (`dashboard_topics`) and a task's topic is its membership in
`dashboard_task_meta`. The per-sprint layout keeps only the order of topics and
tasks, plus `project:*` groups, which are views over tasks with no topic.
"""
import json
import re
import time
from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import current_focus, db, sprints

router = APIRouter(prefix="/api/sprint-editor", tags=["sprint-editor"])
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Identifier = Annotated[str, StringConstraints(min_length=1, max_length=160)]
PROJECT_PREFIX = 'project:'
# The browser makes new topic ids itself; that id is the save's idempotency key.
NEW_TOPIC_ID = re.compile(r'^topic:[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$')


class Topic(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Identifier
    name: Name
    task_ids: list[Identifier] = Field(max_length=10000)


class Layout(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sprint_id: Identifier
    revision: int = Field(ge=0, strict=True)
    groups: list[Topic] = Field(max_length=200)


def _tasks(conn, sprint_id):
    return [dict(row) for row in conn.execute(
        "SELECT t.id,t.title,t.body,t.status,t.priority,t.assignee,t.project_id,"
        "t.due_date,t.reviewed_at,p.name AS project_name "
        "FROM tasks t LEFT JOIN projects p ON p.id=t.project_id "
        "WHERE t.sprint_id=? AND t.archived_at IS NULL AND t.status != 'archived' "
        "ORDER BY COALESCE(t.board_order,2000000000),t.priority DESC,t.created_at,t.id",
        (sprint_id,)).fetchall()]


def _live_topics(conn):
    return {row['id']: row['name'] for row in conn.execute(
        "SELECT id,name FROM dashboard_topics WHERE archived_at IS NULL")}


def _membership(conn, task_ids, live_topics):
    """Task -> live topic. A task whose topic is archived shows in its project group."""
    if not task_ids:
        return {}
    marks = ','.join('?' * len(task_ids))
    return {row['task_id']: row['topic_id'] for row in conn.execute(
        f"SELECT task_id,topic_id FROM dashboard_task_meta WHERE task_id IN ({marks})", task_ids)
        if row['topic_id'] in live_topics}


def reconcile(groups, tasks, membership=None, live_topics=None):
    """Place every sprint task once, without writing on a read.

    A task sits in its topic; a task without one sits in the saved project group
    that lists it, else in its own `project:<id>` group. Saved order wins, new
    members append. Saved topics that are archived or unknown drop out.
    """
    membership = membership or {}
    live_topics = live_topics or {}
    project_of = {task['id']: task for task in tasks}
    seen, result = set(), []
    for group in groups:
        is_project = group['id'].startswith(PROJECT_PREFIX)
        if not is_project and group['id'] not in live_topics:
            continue
        ids = [tid for tid in group['task_ids'] if tid in project_of and tid not in seen
               and membership.get(tid) == (None if is_project else group['id'])]
        seen.update(ids)
        name = group['name'] if is_project else live_topics[group['id']]
        result.append({'id': group['id'], 'name': name, 'task_ids': ids})
    by_id = {group['id']: group for group in result}
    for task in tasks:
        if task['id'] in seen:
            continue
        topic_id = membership.get(task['id'])
        key = topic_id or PROJECT_PREFIX + (task['project_id'] or 'other')
        if key not in by_id:
            name = live_topics[topic_id] if topic_id else (task['project_name'] or 'Other work')
            by_id[key] = {'id': key, 'name': name, 'task_ids': []}
            result.append(by_id[key])
        by_id[key]['task_ids'].append(task['id'])
        seen.add(task['id'])
    return result


def outline(conn, sprint_id):
    """(tasks, reconciled groups, layout revision) for one sprint, on the caller's connection."""
    tasks = _tasks(conn, sprint_id)
    row = conn.execute('SELECT layout_json,revision FROM sprint_editor_layouts WHERE sprint_id=?',
                       (sprint_id,)).fetchone()
    live_topics = _live_topics(conn)
    membership = _membership(conn, [task['id'] for task in tasks], live_topics)
    groups = reconcile(json.loads(row['layout_json']) if row else [], tasks, membership, live_topics)
    return tasks, groups, (row['revision'] if row else 0)


def _write_layout(conn, sprint_id, groups, revision):
    conn.execute(
        'INSERT INTO sprint_editor_layouts (sprint_id,layout_json,revision,updated_at) '
        'VALUES (?,?,?,?) ON CONFLICT(sprint_id) DO UPDATE SET '
        'layout_json=excluded.layout_json,revision=excluded.revision,updated_at=excluded.updated_at',
        (sprint_id, json.dumps(groups), revision, int(time.time())))


def touch_outline(conn, add_topic=None, position=None):
    """Bump the active sprint's layout revision inside the caller's transaction,
    so an open browser draft refreshes instead of overwriting a topic edit.
    `add_topic` (a live topic id) is shown in the outline even while empty."""
    cycle = sprints.get_active_cycle(conn)
    if not cycle:
        return
    _tasks_, groups, revision = outline(conn, cycle['id'])
    if add_topic and all(group['id'] != add_topic for group in groups):
        name = _live_topics(conn)[add_topic]
        groups.insert(len(groups) if position is None else min(position, len(groups)),
                      {'id': add_topic, 'name': name, 'task_ids': []})
    _write_layout(conn, cycle['id'], groups, revision + 1)


def set_task_topic(conn, task_id, topic_id):
    """Set one task's topic (None clears it). Bumps the task revision when it changes."""
    row = conn.execute('SELECT topic_id FROM dashboard_task_meta WHERE task_id=?', (task_id,)).fetchone()
    if row is not None and row['topic_id'] == topic_id:
        return False
    if row is None and topic_id is None:
        return False
    conn.execute(
        'INSERT INTO dashboard_task_meta (task_id,topic_id,revision,updated_at) VALUES (?,?,1,?) '
        'ON CONFLICT(task_id) DO UPDATE SET topic_id=excluded.topic_id,'
        'revision=revision+1,updated_at=excluded.updated_at',
        (task_id, topic_id, int(time.time())))
    return True


@router.get("")
def read_outline():
    conn = db.get_conn()
    try:
        conn.execute('BEGIN')
        cycle = sprints.get_active_cycle(conn)
        if not cycle:
            return {'cycle': None, 'tasks': [], 'groups': [], 'revision': 0,
                    'current_focus': current_focus.read(conn), 'focus_timing': current_focus.read_timing(conn, None)}
        tasks, groups, revision = outline(conn, cycle['id'])
        return {'cycle': cycle, 'tasks': tasks, 'groups': groups, 'revision': revision,
                'current_focus': current_focus.read(conn), 'focus_timing': current_focus.read_timing(conn, cycle['id'])}
    finally:
        conn.close()


@router.get('/focus-time')
def read_focus_time():
    conn = db.get_conn()
    try:
        conn.execute('BEGIN')
        cycle = sprints.get_active_cycle(conn)
        sprint_id = cycle['id'] if cycle else None
        return {'sprint_id': sprint_id, 'current_focus': current_focus.read(conn),
                'focus_timing': current_focus.read_timing(conn, sprint_id)}
    finally:
        conn.close()


@router.put('/layout')
def save_outline(body: Layout):
    conn = db.get_conn()
    try:
        conn.execute('BEGIN IMMEDIATE')
        # The lock prevents a cycle roll or task move between validation and commit.
        cycle = sprints.get_active_cycle(conn)
        if not cycle or cycle['id'] != body.sprint_id:
            raise HTTPException(409, 'The active sprint changed. Refresh before arranging tasks.')
        row = conn.execute('SELECT revision FROM sprint_editor_layouts WHERE sprint_id=?',
                           (body.sprint_id,)).fetchone()
        if (row['revision'] if row else 0) != body.revision:
            raise HTTPException(409, 'This outline changed in another window. Refresh to reconcile your draft.')
        groups = [group.model_dump() for group in body.groups]
        topic_ids = [group['id'] for group in groups]
        task_ids = [tid for group in groups for tid in group['task_ids']]
        if len(set(topic_ids)) != len(topic_ids) or len(set(task_ids)) != len(task_ids):
            raise HTTPException(422, 'Topics and tasks must appear only once.')
        if set(task_ids) != {task['id'] for task in _tasks(conn, body.sprint_id)}:
            raise HTTPException(409, 'Sprint membership changed. Refresh before arranging tasks.')
        known = {r['id']: r['archived_at'] for r in conn.execute('SELECT id,archived_at FROM dashboard_topics')}
        if any(known.get(tid) for tid in topic_ids):
            raise HTTPException(409, 'A topic in this draft was archived. Refresh before arranging tasks.')
        unknown = [tid for tid in topic_ids if tid not in known and not tid.startswith(PROJECT_PREFIX)]
        if bad := [tid for tid in unknown if not NEW_TOPIC_ID.match(tid)]:
            raise HTTPException(422, f'A new topic id must be topic:<uuid4>: {", ".join(bad)}')
        now = int(time.time())
        live_topics = _live_topics(conn)
        for group in groups:
            if group['id'].startswith(PROJECT_PREFIX):
                # A task dropped into a project group leaves its live topic;
                # one whose topic is archived keeps that membership.
                current = _membership(conn, group['task_ids'], live_topics)
                for tid in group['task_ids']:
                    if tid in current:
                        set_task_topic(conn, tid, None)
                continue
            conn.execute(
                'INSERT INTO dashboard_topics (id,name,created_at,updated_at,revision) VALUES (?,?,?,?,1) '
                'ON CONFLICT(id) DO UPDATE SET name=excluded.name,updated_at=excluded.updated_at,'
                'revision=revision+1 WHERE dashboard_topics.name IS NOT excluded.name',
                (group['id'], group['name'], now, now))
            for tid in group['task_ids']:
                set_task_topic(conn, tid, group['id'])
        revision = body.revision + 1
        _write_layout(conn, body.sprint_id, groups, revision)
        conn.commit()
        return {'revision': revision}
    finally:
        conn.close()
