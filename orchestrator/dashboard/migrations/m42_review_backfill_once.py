"""m42 — one-shot Phase-3 'invisible predicate' done→review backfill.

Retires the block that lived in `canvas.ensure_schema()` and re-ran on EVERY
schema ensure from EVERY process (dashboard boot, `import mcp_server`, the
`/api/mcp/manifest` endpoint). `kanban_complete` never stamps `reviewed_at`,
so every fresh completion re-armed it; on 2026-12-16 a single manifest
import flipped 10 done cards back to `review` and spawned 5 duplicate
workers (knowledge/orchestrator-daily-backlog-2026-12-16.md).

Recorded in `orch_migrations` by the runner, so this applies exactly once
per DB and can never re-arm. Two exclusions ride along:

- anti-respawn: cards completed 3+ times stay terminal (the Hermes CLI
  dispatcher's `complete_task()` bypasses the loop.py guard);
- born-closed (done OR blocked): a `record_only` card created already
  `done` — or born `blocked` and closed by its creating session — was
  never a completion awaiting review (t_16f82bf6, t_19e1d36f).

Runs on the runner's own connection inside its transaction: no commit, no
close, no private connection here.
"""
import json
import time


def m42_review_backfill_once(conn) -> None:
    rows = conn.execute(
        "SELECT t.id FROM tasks t "
        "WHERE t.status = 'done' AND t.reviewed_at IS NULL "
        "  AND (SELECT COUNT(*) FROM task_events e "
        "       WHERE e.task_id = t.id AND e.kind = 'completed') < 3 "
        "  AND NOT EXISTS ("
        "       SELECT 1 FROM task_events ev "
        "       WHERE ev.task_id = t.id AND ev.kind = 'created' "
        "         AND json_extract(ev.payload, '$.status') IN ('done', 'blocked'))"
    ).fetchall()
    for r in rows:
        conn.execute("UPDATE tasks SET status = 'review' WHERE id = ?", (r[0],))
        conn.execute(
            "INSERT INTO task_events (task_id, kind, payload, created_at) "
            "VALUES (?, 'status_changed', ?, ?)",
            (r[0],
             json.dumps({"from": "done", "to": "review",
                         "via": "phase3-review-migration"}),
             int(time.time())),
        )
