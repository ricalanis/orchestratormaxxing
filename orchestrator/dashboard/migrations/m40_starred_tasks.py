"""Task stars share the task metadata revision and change journal."""


def m40_starred_tasks(conn) -> None:
    columns = {row[1] for row in conn.execute('PRAGMA table_info(dashboard_task_meta)')}
    if 'starred' not in columns:
        conn.execute('ALTER TABLE dashboard_task_meta ADD COLUMN '
                     'starred INTEGER NOT NULL DEFAULT 0 CHECK (starred IN (0, 1))')
