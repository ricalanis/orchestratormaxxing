"""Per-sprint outline arrangement; task content stays in canonical tasks."""


def m36_sprint_editor(conn) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sprint_editor_layouts (
            sprint_id TEXT PRIMARY KEY REFERENCES sprints(id) ON DELETE CASCADE,
            layout_json TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
            updated_at INTEGER NOT NULL
        )
    """)
