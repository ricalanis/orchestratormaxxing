"""Pure outline projection and byte-preserving checklist edits."""

import hashlib
import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

CHECK = re.compile("^(\\s*[-*+] \\[)([ xX])(\\] )(.*?)(\\r?\\n)?$")


def checklist(body):
    return [
        {"text": match[4], "done": match[2].lower() == "x"}
        for line in (body or "").splitlines(keepends=True)
        if (match := CHECK.match(line))
    ]


def edit_checklist(body, operation):
    body = body or ""
    lines = body.splitlines(keepends=True)
    indices = [line_index for line_index, line in enumerate(lines) if CHECK.match(line)]
    operation_name = operation["op"]
    text = operation.get("text", "")
    if "\n" in text or "\r" in text or (operation_name in ("add", "rename") and (not text.strip())):
        raise ValueError("Escribe una sola línea.")
    marker = "- [x] " if operation.get("done") else "- [ ] "
    if operation_name == "add" and operation.get("index") is not None:
        index = operation["index"]
        if index < len(indices):
            lines.insert(indices[index], marker + text + ("\r\n" if "\r\n" in body else "\n"))
            return "".join(lines)
    if operation_name == "add":
        return body + ("" if not body or body.endswith("\n") else "\n") + marker + text + "\n"
    index = operation.get("index")
    if not isinstance(index, int) or index < 0 or index >= len(indices):
        raise ValueError("El elemento ya no existe.")
    line_index = indices[index]
    match = CHECK.match(lines[line_index])
    if operation_name == "remove":
        lines.pop(line_index)
    elif operation_name == "toggle":
        lines[line_index] = (
            match[1] + (" " if match[2].lower() == "x" else "x") + match[3] + match[4] + (match[5] or "")
        )
    elif operation_name == "rename":
        lines[line_index] = match[1] + match[2] + match[3] + text + (match[5] or "")
    else:
        raise ValueError("Operación desconocida.")
    return "".join(lines)


def horizon(row, active, today, next_week, humans, personal):
    if (
        row["planned_for"] == today
        and (row["assignee"] is None or row["assignee"] in humans)
        and (row["project_id"] is not None)
        and (row["project_id"] != personal)
    ):
        return "today"
    if active and row["sprint_id"] == active["id"]:
        return "week"
    if row["sprint_id"] is None and row["project_kind"] not in ("personal", "system", "sales"):
        if row["scheduled_week"] is not None and row["scheduled_week"] <= next_week:
            return "next"
        return "later"
    return None


def slim(row, focused):
    return {
        **{field: row[field] for field in ("id", "title", "status", "revision", "due_date", "project_id", "topic_id")},
        "project": row["project_name"],
        "checklist": checklist(row["body"]),
        "starred": bool(row["starred"]),
        "proposal": row.get("proposal"),
        "focused": row["id"] in focused,
        "links": {"count": row["link_count"], "primary": row["primary_link"],
                  "primary_url": row.get("primary_url"),
                  "primary_desktop_url": row.get("primary_desktop_url")},
    }


def encode(body):
    raw = json.dumps(body, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    return (raw, '"' + hashlib.sha256(raw).hexdigest() + '"')


def page_info(rows):
    opened = [row for row in rows if row["status"] not in ("done", "rejected", "cancelled", "canceled", "archived")]
    return {"count": len(rows), "open_count": len(opened),
            "starred_open_count": sum(bool(row["starred"]) for row in opened),
            "version": encode(rows)[1]}


_CALENDAR_ZONE = ZoneInfo("America/Monterrey")


def calendar_today(now=None):
    return (now or datetime.now(_CALENDAR_ZONE)).astimezone(_CALENDAR_ZONE).date().isoformat()


def calendar_horizon(row, today):
    if row.get("archived_at") is not None or row["status"] == "archived":
        return None
    day = date.fromisoformat(today)
    monday = day - timedelta(days=day.weekday())
    current_week = monday.isocalendar()[:2]
    next_week = (monday + timedelta(days=7)).isocalendar()[:2]
    if row.get("planned_for"):
        target = date.fromisoformat(row["planned_for"])
        if target == day:
            return "today"
        week = target.isocalendar()[:2]
    elif row.get("scheduled_week"):
        try:
            year, week_number = row["scheduled_week"].split("-W")
            week = date.fromisocalendar(int(year), int(week_number), 1).isocalendar()[:2]
        except (ValueError, TypeError):
            return "later"
    elif row.get("cycle_start"):
        start = row["cycle_start"]
        end = row.get("cycle_end") or start
        # The midpoint preserves a weekly cycle saved in either server timezone.
        week = datetime.fromtimestamp((start + end) / 2, _CALENDAR_ZONE).date().isocalendar()[:2]
    else:
        return "later"
    return "week" if week == current_week else "next" if week == next_week else "later"
