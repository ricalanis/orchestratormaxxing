#!/usr/bin/env bash
# Only the task-update function is extracted; never source or run the whole installer.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
F=/data/dev/orchestratormaxxing/.results/delegation/taskbar-parity-20261115/task-kit
case "$HOME" in "$F"/*) ;; *) echo "refusing non-fixture HOME" >&2; exit 1 ;; esac
export PYTHONDONTWRITEBYTECODE=1
python3 - "$ROOT" <<'PY_TEST'
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys

root = Path(sys.argv[1])
harness = "orchestratormaxxing"
prefix = harness.upper()
text = (root / "install.sh").read_text()
match = re.search(r"(?ms)^install_task_update\(\) \{\n.*?^\}", text)
assert match, "task-update installer function missing"
block = match.group(0)
assert text.count('python3 "$REPO_DIR/orchestrator/scripts/task-kit" install || exit 1') == 1
assert 'install_task_update || exit 1\npython3 "$REPO_DIR/orchestrator/scripts/task-kit" install' in text
assert len(re.findall(r"^install_task_update \|\| exit 1$", text, re.M)) == 1
base = Path.home()
keys = ("SERVER_HOSTNAME", "SERVER_SSH", "DASHBOARD_URL", "TASK_UPDATE_PYTHON", "TASK_UPDATE_SCRIPT")
base_env = {k: v for k, v in os.environ.items() if not k.startswith(prefix + "_")}
base_env.pop("CODEX_HOME", None)
base_env.pop("TASK_UPDATE_MACHINE", None)


def run(home, values):
    cfg = home / ".config" / harness
    cfg.mkdir(parents=True, exist_ok=True)
    fleet = cfg / "fleet.env"
    fleet.write_text("".join(f'{prefix}_{key}={value}\n' for key, value in values.items()))
    (home / ".hermes").mkdir(exist_ok=True)
    (home / ".hermes/kanban.db").touch(exist_ok=True)
    env = {**base_env, "HOME": str(home), "REPO_DIR": str(root), "CFG_DIR": str(cfg),
           "BIN_DST": str(home / ".local/bin"), "CODEX_DIR": str(home / "custom-codex")}
    # Any child process from the function would mean an unexpected transport or issuer.
    # The function needs only one python3; once inside it all process/network APIs refuse.
    hook = """import socket, subprocess, sys

def deny(event, args):
    if event in ('subprocess.Popen', 'os.system', 'socket.connect', 'socket.getaddrinfo'):
        raise RuntimeError('installer attempted process/network access: ' + event)
sys.addaudithook(deny)
"""
    guard = home / "guard"
    guard.mkdir(exist_ok=True)
    (guard / "sitecustomize.py").write_text(hook)
    env["PYTHONPATH"] = str(guard)
    result = subprocess.run(["bash", "-c", block + "\ninstall_task_update\n"], env=env,
                            text=True, capture_output=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
    config = home / ".config/task-update"
    assert (home / ".local/bin/task-update").read_bytes() == (root / "orchestrator/scripts/task-update").read_bytes()
    assert os.access(home / ".local/bin/task-update", os.X_OK)
    paths = [".claude/skills", ".agents/skills", ".config/opencode/skills", ".hermes/skills"]
    if harness == "orchestratormaxxing":
        paths.append("custom-codex/skills")
    source = root / "plugins" / harness / "skills/task-update/SKILL.md"
    for path in paths:
        assert (home / path / "task-update/SKILL.md").read_bytes() == source.read_bytes(), path
    assert not (root / "orchestrator/skills/task-update").exists()
    assert not list(config.glob("token*")), "installer issued a token"
    return config


def snapshot(home):
    return {str(p.relative_to(home)): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in home.rglob("*") if p.is_file()
            and p.name not in ("fleet.env", "sitecustomize.py", "kanban.db")}


remote = {"SERVER_HOSTNAME": "other-dashboard", "SERVER_SSH": "user@fixture",
          "DASHBOARD_URL": "http://127.0.0.1:38859", "TASK_UPDATE_PYTHON": "/server/venv/bin/python",
          "TASK_UPDATE_SCRIPT": "/server/repo/orchestrator/scripts/dashboard-agent-token.py"}
home = base / "remote"
config = run(home, remote)
assert (config / "url").read_text().strip() == remote["DASHBOARD_URL"]
assert json.loads((config / "issuer").read_text()) == {
    "mode": "ssh", "ssh": "user@fixture", "python": remote["TASK_UPDATE_PYTHON"],
    "script": remote["TASK_UPDATE_SCRIPT"]}
assert (config / "machine").read_text().strip() == socket.gethostname().split('.')[0].lower()
assert all((config / key).stat().st_mode & 0o777 == 0o600 for key in ("url", "issuer", "machine"))
assert config.stat().st_mode & 0o777 == 0o700
before = snapshot(home)
run(home, remote)
assert before == snapshot(home), "second run changed installed files"
for key in ("url", "issuer", "machine"):
    (config / key).write_text("operator-owned\n")
before = snapshot(home)
run(home, remote)
assert before == snapshot(home), "existing config was overwritten"

local = {"SERVER_HOSTNAME": socket.gethostname(), "TASK_UPDATE_LOCAL_URL": "http://127.0.0.1:38858"}
config = run(base / "local", local)
assert (config / "url").read_text().strip() == "http://127.0.0.1:38858"
issuer = json.loads((config / "issuer").read_text())
assert issuer == {"mode": "local", "python": str(root / "orchestrator/.venv/bin/python"),
                  "script": str(root / "orchestrator/scripts/dashboard-agent-token.py")}

# No host binding: never guess which system to connect to.
config = run(base / "unconfigured", {})
assert not (config / "url").exists() and not (config / "issuer").exists()
assert (config / "machine").exists()
for missing in ("SERVER_SSH", "TASK_UPDATE_PYTHON", "TASK_UPDATE_SCRIPT"):
    values = {k: v for k, v in remote.items() if k != missing}
    config = run(base / ("missing-" + missing), values)
    assert not (config / "issuer").exists(), missing
config = run(base / "unsafe", {**remote, "SERVER_SSH": "-bad", "TASK_UPDATE_SCRIPT": "/has a space"})
assert not (config / "issuer").exists()
# Environment keys take precedence over the installed fleet file, without executing shell text.
os.environ[prefix + "_DASHBOARD_URL"] = "http://127.0.0.1:38857"
base_env[prefix + "_DASHBOARD_URL"] = os.environ[prefix + "_DASHBOARD_URL"]
config = run(base / "env-override", remote)
assert (config / "url").read_text().strip() == "http://127.0.0.1:38857"
print("PASS: isolated command/skill/config install; idempotence, preservation, "
      "local/SSH, missing keys, no network/token")
PY_TEST
