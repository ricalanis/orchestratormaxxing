"""Agent proposal queue: additive schema only."""


def m41_task_status_proposals(conn):
    from ..outline.proposals import ensure_schema
    ensure_schema(conn)
