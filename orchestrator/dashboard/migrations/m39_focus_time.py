"""Accumulate time from focus membership changes, regardless of their client."""

NOW = "CAST(strftime('%s','now') AS INTEGER)"


def m39_focus_time(conn):
    conn.execute('CREATE TABLE IF NOT EXISTS dashboard_task_focus_time ('
                 'task_id TEXT PRIMARY KEY NOT NULL,'
                 'accumulated_seconds INTEGER NOT NULL DEFAULT 0 CHECK(accumulated_seconds>=0),'
                 'started_at INTEGER)')
    conn.execute(f'INSERT OR IGNORE INTO dashboard_task_focus_time (task_id,started_at) '
                 f'SELECT task_id,{NOW} FROM dashboard_focused_tasks')
    conn.execute(f'CREATE TRIGGER IF NOT EXISTS focus_time_start AFTER INSERT ON dashboard_focused_tasks '
                 f'BEGIN INSERT INTO dashboard_task_focus_time (task_id,started_at) VALUES (NEW.task_id,{NOW}) '
                 'ON CONFLICT(task_id) DO UPDATE SET started_at=excluded.started_at; END')
    conn.execute('CREATE TRIGGER IF NOT EXISTS focus_time_stop BEFORE DELETE ON dashboard_focused_tasks '
                 'BEGIN UPDATE dashboard_task_focus_time SET accumulated_seconds=accumulated_seconds+'
                 f'MAX(0,{NOW}-started_at),started_at=NULL WHERE task_id=OLD.task_id AND started_at IS NOT NULL; END')
    conn.execute('CREATE TRIGGER IF NOT EXISTS focus_time_delete AFTER DELETE ON tasks '
                 'BEGIN DELETE FROM dashboard_task_focus_time WHERE task_id=OLD.id; END')
