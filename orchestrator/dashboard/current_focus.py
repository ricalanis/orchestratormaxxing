"""Revision-checked task focus shared by every Hermes client."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import db, sprints

router = APIRouter(prefix='/api/v1/current-focus', tags=['integration'])


class FocusChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    task_id: str | None = Field(max_length=160)
    focused: bool
    revision: int = Field(ge=0, strict=True)

    @model_validator(mode='after')
    def require_task_to_add(self):
        if self.focused and self.task_id is None:
            raise ValueError('Choose a task to focus on.')
        return self


def read(conn):
    revision = conn.execute('SELECT revision FROM dashboard_focus_state WHERE id=1').fetchone()[0]
    tasks = [dict(row) for row in conn.execute(
        'SELECT f.task_id,t.title FROM dashboard_focused_tasks f '
        'JOIN tasks t ON t.id=f.task_id ORDER BY f.rowid')]
    return {'tasks': tasks, 'revision': revision}


def read_timing(conn, sprint_id):
    sampled_at = conn.execute("SELECT CAST(strftime('%s','now') AS INTEGER)").fetchone()[0]
    rows = conn.execute(
        'SELECT f.task_id,f.accumulated_seconds,f.started_at FROM dashboard_task_focus_time f '
        'JOIN tasks t ON t.id=f.task_id WHERE t.sprint_id=? AND t.archived_at IS NULL '
        "AND t.status!='archived'", (sprint_id,)) if sprint_id else []
    tasks = {row['task_id']: {
        'elapsed_seconds': row['accumulated_seconds'] + (
            max(0, sampled_at - row['started_at']) if row['started_at'] is not None else 0),
        'running': row['started_at'] is not None,
    } for row in rows}
    return {'sampled_at': sampled_at, 'tasks': tasks}


@router.get('')
def get_focus():
    conn = db.get_conn()
    try:
        conn.execute('BEGIN')
        return read(conn)
    finally:
        conn.close()


@router.put('')
def set_focus(body: FocusChange):
    conn = db.get_conn()
    status_change = None
    try:
        conn.execute('BEGIN IMMEDIATE')
        current = read(conn)
        if current['revision'] != body.revision:
            raise HTTPException(409, 'Current focus changed. Refresh before selecting again.')
        if body.focused:
            task = conn.execute('SELECT status,archived_at FROM tasks WHERE id=?',
                                (body.task_id,)).fetchone()
            if task is None:
                raise HTTPException(404, 'This task no longer exists.')
            if task['archived_at'] is not None or task['status'] == 'archived':
                raise HTTPException(409, 'An archived task cannot be focused.')
            if task['status'] != 'in_progress':
                status_change = sprints.write_task_status(conn, body.task_id, 'in_progress')
            changed = conn.execute('INSERT OR IGNORE INTO dashboard_focused_tasks (task_id) VALUES (?)',
                                   (body.task_id,)).rowcount
        elif body.task_id is None:
            changed = conn.execute('DELETE FROM dashboard_focused_tasks').rowcount
        else:
            changed = conn.execute('DELETE FROM dashboard_focused_tasks WHERE task_id=?',
                                   (body.task_id,)).rowcount
        if changed:
            conn.execute('UPDATE dashboard_focus_state SET revision=revision+1 WHERE id=1')
        result = read(conn)
        conn.commit()
    finally:
        conn.close()
    if status_change is not None:
        sprints.after_task_status(body.task_id, 'in_progress', status_change)
    return result
