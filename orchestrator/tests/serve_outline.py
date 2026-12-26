"""Local-only outline fixture; copies the supplied database before importing app."""

import atexit
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
temp = tempfile.TemporaryDirectory(prefix="outline-")
atexit.register(temp.cleanup)
target = Path(temp.name) / "kanban.db"
shutil.copyfile(os.environ["HERMES_KANBAN_BASE"], target)
target.chmod(384)
os.environ["HERMES_KANBAN_DB"] = str(target)
os.environ["HERMES_BACKUP_DIR"] = str(Path(temp.name) / "backups")
os.environ["HERMES_DASHBOARD_TOKEN"] = "outline-local-test"
os.environ.pop("TESTING", None)
os.environ["HERMES_OLLAMA_SCRAPE_INTERVAL"] = "0"
os.environ["ORCHESTRATORMAXXING_HARNESS_CHILD"] = "1"
from dashboard import api, db


import asyncio
import json
import uuid
from types import SimpleNamespace


def fake_cli_run(command, **kwargs):
    task_id = "t_" + uuid.uuid4().hex[:12]
    connection = db.get_conn()
    connection.execute(
        "INSERT INTO tasks (id,title,body,assignee,status,priority,created_by,created_at,workspac"
        "e_kind,consecutive_failures,goal_mode) VALUES "
        "(?,?,?,?,'ready',99,'test',?,'scratch',0,0)",
        (
            task_id,
            command[3],
            command[command.index("--body") + 1] if "--body" in command else "",
            command[command.index("--assignee") + 1],
            int(time.time()),
        ),
    )
    connection.commit()
    connection.close()
    return SimpleNamespace(returncode=0, stdout=json.dumps({"id": task_id}), stderr="")


api.subprocess = SimpleNamespace(run=fake_cli_run)
connection = db.get_conn()
connection.execute("DELETE FROM tasks")
connection.execute("UPDATE sprints SET status='planning' WHERE status='active'")
now = int(time.time())
connection.execute(
    "INSERT INTO sprints(id,name,status,start_date,end_date,created_at) VALUES('outline-"
    "cycle','Semana de trabajo','active',?,?,?)",
    (now - 3600, now + 604800, now),
)
connection.execute(
    "INSERT OR IGNORE INTO projects(id,slug,name,kind,created_at) VALUES('outline-"
    "product','outline-product','Proyecto de prueba','product',?)",
    (now,),
)
connection.commit()
connection.close()
from dashboard.outline import bridge

for index in range(160):
    title = (
        ["Preparar la revisión", "Revisar el borrador", "Cerrar pendientes"][index]
        if index < 3
        else f"Tarea sintética {index}"
    )
    created = asyncio.run(
        api.api_create_task(
            api.TaskCreate(
                title=title,
                body="Notas de prueba\n- [ ] Leer el borrador\n- [x] Reunir referencias\n"
                + "Descripción sintética. " * 20,
                assignee="ricardo",
                project_id="outline-product",
            )
        )
    )
    bridge.placement(
        created["task_id"], {"horizon": "today" if index < 3 else ("today", "week", "next", "later")[index % 4]}
    )
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(api.app, host="127.0.0.1", port=int(os.environ.get("TEST_PORT", "8938")), log_level="warning")
