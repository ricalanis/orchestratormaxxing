---
name: task-update
description: "Use for work linked to Ricardo's tasks. Add a signed progress comment or propose a status change for Ricardo to apply. Never change a status directly."
---

## Find the task

Use only the task system configured for this machine. Keep professional and personal work separate. Never include credentials or other people's private data.

1. Prefer the task ID in the request, then the task linked to the thread. Otherwise run `task-update find <words>`. Ask if multiple tasks match. With no match, stop the task update and continue the original work.
2. Run `task-update show <id>` to check the current status, open proposal and recent comments. `task-update mine` lists your open proposals. Every command accepts `--json`.
3. For a task claimed via `claim_task`, keep using `report_progress` and `report_blocked` for the worker loop.

## Report and propose

Write in Spanish. Use `task-update comment <id> "<text>"` once per material event. In at most 600 characters state what changed, evidence, and what remains. Check recent comments before retrying an uncertain write.

**Only Ricardo changes status.** Even when he confirms completion, propose `done` with the reason "Ricardo lo confirmó en conversación". Never change status directly through any route. A comment leaves status unchanged.

Use `task-update propose <id> <status> "<reason>"` only when the real state differs from the current status. One open proposal exists per task. A new proposal replaces it regardless of author. Skip an equivalent proposal and replace a different one only with newer evidence.

| Status | When and what to include |
|---|---|
| `in_progress` | Work started. Name the step. |
| `blocked` | An external dependency stops work. Say what is needed and from whom. |
| `review` | Work and checks are complete. Identify what to inspect and where. |
| `done` | Nothing remains to review or Ricardo confirmed. Include evidence. |
| `cancelled` | Duplicate or obsolete. Give the reason and related ID. |
| `ready` | Returning a task or correcting an accidental start. Explain why. |

After a confirmed proposal, say "Propuse <estado> para <tarea> por <motivo>. Queda pendiente de que lo apliques en Tareas." Never claim a proposal changed the task.

## Identity and access

The CLI signs as `<agent>@<machine>`. Use your own host. If automatic detection is unavailable, set `OMAXX_AGENT=codex` for Codex or the corresponding host name. Run `task-update doctor` to check access. For missing credentials use the host's own approved setup procedure. Never borrow another identity.

For proposals on behalf of another agent, add `--for <agent>`. T3 supplies `T3CODE_THREAD_ID` or legacy `T3_THREAD_ID`. If absent, pass a known `--thread <id>` on the proposal. These flags do not apply to `comment`.

Without a shell, use the configured task MCP tools when available. Read with `list_tasks`, `get_task` and `list_task_proposals`. Use `comment_task(task_id, comment, agent)` or `propose_task_status(task_id, status, reason, agent)` with your own name. Where supported, supply `origin.on_behalf_of` for delegated work.

If access fails or the tools are unavailable, report "sin acceso a tareas" and leave the update unsent. Continue independent work. See `knowledge/task-proposals.md` for setup and `task-kit doctor --json` for host checks.
