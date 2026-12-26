---
name: task-update
description: Keep Ricardo's tasks truthful without owning them. Use when your work relates to one of those tasks: add a signed comment about what you did, or propose a status change that Ricardo applies. Never changes a status by itself.
---

## What you can do with tasks

- A person changes tasks directly. You never do. You can add a signed comment to a task and propose a new status for it. A proposal changes nothing until Ricardo applies it.
- There are two task systems that never mix, professional and personal. You belong to **the system configured for your machine** and you read and write only there.
- A task has at most one open proposal. A new one replaces the earlier one, whoever sent it.
- If you have a shell, use the command `task-update`. It signs with your own name and records where the change came from:
  - `task-update find <words>` and `task-update show <task_id>`
  - `task-update comment <task_id> "<text>"`
  - `task-update propose <task_id> <status> "<reason>"` with status one of `ready`, `in_progress`, `blocked`, `review`, `done`, `cancelled` (or its Spanish name, for example `"en revisión"`)
  - `task-update mine` for your open proposals, `task-update doctor` to check that you are set up and under which name
- If you have no shell, use the task MCP server's tools: `comment_task(task_id, comment, agent)`, `propose_task_status(task_id, status, reason, agent)`, `list_task_proposals(task_id)`, and the read tools you already have (`list_tasks`, `get_task`). Pass `agent` with your own name so the operator knows who spoke.
- Your signature is `<agent>@<machine>`, for example `claude@sun`. HTTP and the command use your credential; MCP accepts your own name in `agent`, within its limits, and marks a proposal's signature as declared. An agent token always wins. Never write a name into the text to look like someone else.
- When you act because another agent asked you to (for example dot handing you a request), say so: `--for <that agent>` with the command, `origin: {"on_behalf_of": "<that agent>"}` with the MCP tool.
- Write comments and reasons in Spanish. Ricardo reads them in a Spanish interface.

## When to comment

- You finished a step that matters, you found something Ricardo should know, or you are stopping with work left.
- One comment per event, at most 600 characters: what was done, the evidence (the check that passed, the link, the commit or pull request), what is left.
- A comment does not change a status. If the status should change, also propose.

## When to propose a status

Propose only when the real state of the work differs from the task's status.

| What happened | Propose | The reason says |
|---|---|---|
| Work on it started | `in_progress` | what started |
| It cannot continue without Ricardo or something external | `blocked` | exactly what is needed, and from whom |
| The work is finished, its checks pass, Ricardo should look | `review` | what to look at and where |
| Nothing is left to review, or Ricardo said it is done | `done` | the evidence, or "Ricardo lo confirmó" |
| It is a duplicate or no longer needed | `cancelled` | why, and the other task's id if it is a duplicate |
| It was started by mistake or is being handed back | `ready` | why |

Before proposing, read the task's open proposal. If it already says the same
thing, do not send it again. If yours is newer and different, send it: it
replaces the old one.

## Finding the task

1. An id given to you in the request.
2. The task linked to your thread or session, when your tool shows one.
3. A search by title: `task-update find <words>`, or `list_tasks` over MCP. If two tasks could match, ask. If none matches, do nothing: do not create a task unless Ricardo asked for one.

## Never

- Change a status yourself, by any tool or route, even when Ricardo tells you in conversation that it is done: propose `done` with the reason "Ricardo lo confirmó en conversación" and say that it is waiting in Tareas for Ricardo to apply.
- Say a task is done because you proposed it.
- Touch tasks of the other system.
- Put passwords, tokens or other people's private data in a comment or a reason.
- Send proposals to look busy. One proposal per real change.

## What you tell Ricardo

One line at the end of your answer: `Propuse <estado> para <tarea>: <motivo>`.
If the tools are missing or answer 401 or 403, say "sin acceso a tareas" and
stop. Do not pretend it was saved.

## When something is refused

Run `task-update doctor` first. It reports the address, whether it answers,
whether a credential is present and its member name, without printing the
credential. On 401 or 403, report "sin acceso a tareas" and stop; do not retry
with another member's credential or claim that a write succeeded.
`--json` is available on every command. Configuration and examples:
`knowledge/task-proposals.md`.

## In a T3 thread

The command records your thread by itself when `T3_THREAD_ID` is set; otherwise pass it with `--thread <id>`. T3 will get its own task tools, tied to the task linked to the thread; until they exist, use the command.

## With the existing worker loop

If you claimed a task with `claim_task`, keep using `report_progress` and `report_blocked` for that task, as today. Use this skill for everything else.
