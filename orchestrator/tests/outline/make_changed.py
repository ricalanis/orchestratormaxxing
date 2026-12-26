#!/usr/bin/env python3
"""Write work/data-changed.json for gate G6 (same schema, changed content).

- every topic and project renamed (tasks' project names follow);
- one horizon of one context emptied (work.week, the default view);
- a third status mix: statuses reassigned in a fixed cycle that includes
  statuses the original data barely uses and one the page has never seen.
Prints counts only.
"""
import json
import pathlib
import sys

here = pathlib.Path(__file__).resolve().parent
src = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else here.parent / "data.json")
dst = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else here / "data-changed.json")
d = json.loads(src.read_text(encoding="utf-8"))

CYCLE = ["review", "backlog", "cancelled", "todo", "blocked", "running", "waiting", "done", "rejected"]
n = 0
for c in d["contexts"]:
    names = {}
    for i, t in enumerate(c["topics"], 1):
        t["name"] = f"Tema renombrado {i:02d} con un nombre bastante largo para probar"
    for i, p in enumerate(c["projects"], 1):
        p["name"] = f"Proyecto {c['id']} {i:02d}"
        names[p["id"]] = p["name"]
    c["horizons"]["week" if c["id"] == "work" else "today"] = []
    for h in ("today", "week", "next", "later"):
        for t in c["horizons"][h]:
            t["project"] = names.get(t["project_id"], "Proyecto sin id")
            t["status"] = CYCLE[n % len(CYCLE)]
            n += 1
d["status_values"] = d["status_values"] + ["waiting"]
dst.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"make_changed: {n} tasks restatused, {sum(len(c['topics']) for c in d['contexts'])} topics and "
      f"{sum(len(c['projects']) for c in d['contexts'])} projects renamed -> {dst.name}")
