"""Keep any number of focused tasks independent of sprint membership."""
# Safe to re-apply: the runner tests replay registered migrations on a database
# whose ledger was wiped, so every statement tolerates existing objects.


def m38_current_focus(conn):
    conn.execute('CREATE TABLE IF NOT EXISTS dashboard_focus_state ('
                 'id INTEGER PRIMARY KEY CHECK(id=1),'
                 'revision INTEGER NOT NULL DEFAULT 0 CHECK(revision>=0))')
    conn.execute('INSERT OR IGNORE INTO dashboard_focus_state (id) VALUES (1)')
    conn.execute('CREATE TABLE IF NOT EXISTS dashboard_focused_tasks (task_id TEXT PRIMARY KEY NOT NULL)')
    for name, event, condition in [
        ('archive', 'UPDATE OF archived_at,status',
         "NEW.archived_at IS NOT NULL OR NEW.status='archived'"),
        ('delete', 'DELETE', '1'),
    ]:
        conn.execute(f'CREATE TRIGGER IF NOT EXISTS current_focus_{name} AFTER {event} ON tasks '
                     f'WHEN {condition} BEGIN '
                     'UPDATE dashboard_focus_state SET revision=revision+1 WHERE id=1 '
                     'AND EXISTS(SELECT 1 FROM dashboard_focused_tasks WHERE task_id=OLD.id); '
                     'DELETE FROM dashboard_focused_tasks WHERE task_id=OLD.id; END')
