---
name: task-batch
description: Prepare several tasks for Ricardo in one batch. Use when Ricardo asks to turn notes, a plan, a meeting, a thread or a document into several tasks, or says "crea tareas para…" with more than one. You prepare the batch and leave it as a proposal; Ricardo creates the tasks in Tareas. Never creates a task by itself.
---

## Scope

Use the machine's configured system only. Keep professional and personal tasks separate. Omit out-of-scope tasks without copying their details into the other system.

A batch proposes 1–50 tasks. Only Ricardo creates them from `Lotes` in Tareas. Reusing a title replaces your open proposal. If already applied, send only new tasks under a new title and comment on existing tasks when the source adds evidence.

## The file

    {"title": "Seguimiento de la reunión con carriers (14 nov)",
     "note": "De las notas de la reunión. Dos tareas dependen de la respuesta de Ana.",
     "tasks": [
       {"title": "Enviar a Ana el reporte de calidad de carriers",
        "description": "Acordado en la reunión del 14 nov. Fuente: <link>",
        "checklist": ["Exportar el reporte", "Revisar los carriers nuevos"],
        "due_date": "2026-11-20",
        "horizon": "week",
        "project_id": "<id from the catalog>",
        "topic_id": null,
        "starred": false}
     ]}

Only `title` is required in a task. Leave out what you do not know.

## How to prepare the tasks

1. Run `task-update catalog` for valid projects, topics and cycle state.
2. One task per outcome that someone can finish, not one per step. Steps of the same outcome go in `checklist`. If the source has one outcome, it is one task: do not use a batch.
3. Search before you add (`task-update find`). If a task for it exists, leave it out and say so in your answer; comment on the existing task with `task-update comment` when the source adds something.
4. Title: one line, starts with a verb, says the result, at most 200 characters, no date and no project name in it.
5. Description: why it exists and where it comes from (a link or the name of the source), plus what "done" means when it is not obvious. Never invent facts, names, amounts or dates.
6. `due_date`: only when the source states a date; write it as an absolute ISO date. No date in the source, no date in the task.
7. `horizon`: `today` or `week` only when the date falls there and the catalog says a cycle is active; otherwise `next`, or `later` for things with no date that can wait. A task WITHOUT a project usually fits only `week` or `today`: tasks without a project go to the Inbox, which Próxima and Después do not show. The dry run tells you; then give the task a project or the horizon `week`.
8. `project_id` and `topic_id`: only ids from the catalog, and only when the fit is clear from the source or from how similar existing tasks are filed. When in doubt leave them out: Ricardo chooses.
9. `starred`: only when the source says it is urgent.
10. Write titles, descriptions and steps in Spanish unless the source is in another language and Ricardo works on it in that language.

## How to send

1. Validate with `task-update batch --dry-run <file>`. This sends the proposal to the configured dashboard for checks without saving it. Keep local-only drafts offline.
2. Show Ricardo the batch in your answer as a short table (title, project, date), with what you left out and why.
3. For a draft, stop before submission. Otherwise run `task-update batch <file>` and check the returned ID and link. Add `--for <agent>` when acting for another agent.
4. End your answer with one line: `Preparé el lote <id> con <N> tareas. Puedes crearlas en Tareas (Lotes).`

## Never

- Create a task by any other tool or route, even when Ricardo says "créalas": prepare the batch and say it waits in Tareas.
- Apply or discard a batch, or change a task's status.
- Put passwords, tokens or other people's private data in a task.
- Send a batch to look busy, split one outcome into many tasks, or send more than one batch for the same source.
- Say the tasks exist because you sent the batch.

If the command is missing or answers "sin acceso a tareas", say so and give Ricardo the table in your answer instead. Do not pretend it was sent.
