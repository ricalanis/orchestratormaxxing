#!/usr/bin/env python3
"""runner.py — run ugly-input cases against a checkout and judge each one.

Every case runs the shipped tool as a subprocess in a private sandbox and is
judged by five oracle checks:

  traceback  no Python traceback on stdout or stderr
  exit       the exit code is in the tool's documented set
  json       under --json, stdout is strict JSON (NaN/Infinity rejected)
  store      the store is byte-identical, or was updated atomically: no stray
             temporary file, no torn tail, no record that parsed before missing
  time       the run finished inside the case's time budget (a case that fails
             only this check is run once more alone before it counts)

Usage:
  runner.py [--repo PATH] [--cases DIR]... [--only SUBSTR,...] [--skip SUBSTR,...] [--json OUT]
            [--strict] [--jobs N] [--verbose]

--repo    checkout whose tools are run (default: the one this file is in).
          Pointing it at an export of `main` is how the baseline is measured.
--strict  ignore open-defects.json, so known-open cases count as failures.

Exit: 0 when no case fails unexpectedly, 1 otherwise, 2 on a usage error.
A surface that cannot run here (the orchestrator without FastAPI) is reported
as NOT MEASURED. It is never counted as a pass.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ugly  # noqa: E402
from surfaces import SURFACES  # noqa: E402

CHECKS = ("traceback", "exit", "json", "store", "time")
TRACEBACK = b"Traceback (most recent call last)"
SNAPSHOT_SKIP = ("tmp", "bin", ".git")
TEMP_NAME = re.compile(r"(^|\.)tmp[A-Za-z0-9_]{6,}$|\.tmp(\.|$)|\.partial$|~$|^\.#")
BIG_FILE = 8 * 1024 * 1024


STDERR_TAIL = int(os.environ.get("UGLY_STDERR_TAIL", "600"))  # characters kept per failing case


# ── case loading ────────────────────────────────────────────────────────────
def _terms(text):
    return [t for t in (text or "").split(",") if t]


def load_cases(dirs, only=None, skip=None):
    """`only` and `skip` are comma-separated substrings of a case id or surface."""
    only, skip = _terms(only), _terms(skip)
    cases = []
    for base in dirs:
        for root, _dirs, files in sorted(os.walk(base)):
            for name in sorted(files):
                if not name.endswith(".json"):
                    continue
                path = os.path.join(root, name)
                with open(path, encoding="utf-8") as fh:
                    case = json.load(fh)
                case.setdefault("id", os.path.splitext(name)[0])
                case["_path"] = path
                names = (case["id"], case["surface"])
                if only and not any(t in n for t in only for n in names):
                    continue
                if any(t in n for t in skip for n in names):
                    continue
                cases.append(case)
    return cases


def load_open(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {}


# ── the orchestrator needs FastAPI and a schema ─────────────────────────────
def orchestrator_python(repo):
    """The interpreter that can import the dashboard, or None (not measured)."""
    candidates = [os.environ.get("UGLY_ORCH_PYTHON"),
                  os.path.join(repo, "orchestrator", ".venv", "bin", "python"),
                  os.path.join(os.path.dirname(HERE), "..", "orchestrator", ".venv", "bin", "python"),
                  sys.executable]
    for cand in candidates:
        if not cand or not os.path.exists(cand):
            continue
        try:
            ok = subprocess.run([cand, "-c", "import fastapi, httpx"], capture_output=True,
                                timeout=30, env={"PATH": "/usr/bin:/bin"}).returncode == 0
        except (OSError, subprocess.SubprocessError):
            ok = False
        if ok:
            return os.path.abspath(cand)
    return None


def build_db_template(repo, python, workdir):
    """A private copy of the operator's database, the way the orchestrator's own
    tests get one (`tests/conftest.py`: copy, never open). The live file is only
    read. The copy is folded into one file and the repo's migrations run on it
    once, so each case starts from an identical, already-migrated database that
    never leaves the run's scratch directory. Returns a path or None."""
    source = os.environ.get("UGLY_ORCH_DB_SOURCE") or os.path.expanduser("~/.hermes/kanban.db")
    if not os.path.isfile(source):
        return None
    template = os.path.join(workdir, "kanban-template.db")
    try:
        shutil.copyfile(source, template)
        if os.path.isfile(source + "-wal"):
            shutil.copyfile(source + "-wal", template + "-wal")
        con = sqlite3.connect(template)
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        con.execute("PRAGMA journal_mode=DELETE")
        con.close()
    except (OSError, sqlite3.Error):
        return None
    home = os.path.join(workdir, "template-home")
    os.makedirs(home, exist_ok=True)
    env = {"PATH": "/usr/bin:/bin", "HOME": home, "HERMES_KANBAN_DB": template,
           "DASHBOARD_INTERNAL_URL": "http://127.0.0.1:9", "TESTING": "1",
           "PYTHONDONTWRITEBYTECODE": "1", "ORCHESTRATORMAXXING_HARNESS_CHILD": "1"}
    try:
        subprocess.run([python, os.path.join(repo, "orchestrator", "mcp_server.py")],
                       input=b"", capture_output=True, timeout=120, env=env)
        con = sqlite3.connect(template)
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        con.execute("PRAGMA journal_mode=DELETE")
        con.close()
    except (OSError, subprocess.SubprocessError, sqlite3.Error):
        return None
    for extra in ("-wal", "-shm", ".migrate.lock"):
        try:
            os.remove(template + extra)
        except OSError:
            pass
    return template


# ── sandbox ─────────────────────────────────────────────────────────────────
def subst(value, sandbox, ctx=None, port=None):
    value = value.replace("{SANDBOX}", sandbox)
    if ctx is not None:
        value = value.replace("{REPO}", ctx["repo"]).replace("{TASK}", ctx.get("task_id") or "t_missing")
    if port is not None:
        value = value.replace("{PORT}", str(port))
    return value


# Only these programs exist on a case's PATH. No tmux, ssh, tailscale, hermes,
# codex, claude or systemctl: a tool handed garbage cannot reach a live session,
# another machine or a service through the sandbox.
PATH_ALLOW = ("python3", "git", "curl", "sh", "bash", "env", "uname", "hostname",
              "cat", "true", "false", "id")


def workdir_of(case, sandbox):
    """Where the tool runs: the sandbox, or the subdirectory the case names in "cwd"."""
    return os.path.join(sandbox, case["cwd"]) if case.get("cwd") else sandbox


def materialise(case, sandbox, ctx):
    for sub in ("home", "tmp", "bin"):
        os.makedirs(os.path.join(sandbox, sub), exist_ok=True)
    spec = SURFACES[case["surface"]]
    for name in PATH_ALLOW:
        if name == "python3":
            # The JSON oracle and its subprocesses need the same interpreter.
            # A symlink outside a venv can lose its packages, including PyYAML.
            launcher = os.path.join(sandbox, "bin", name)
            with open(launcher, "w", encoding="utf-8") as fh:
                fh.write(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
            os.chmod(launcher, 0o755)
            continue
        real = shutil.which(name, path="/usr/bin:/bin")
        if real:
            os.symlink(real, os.path.join(sandbox, "bin", name))
    for name, driver in (spec.get("stubs") or {}).items():
        dst = os.path.join(sandbox, "bin", name)
        shutil.copyfile(os.path.join(HERE, "drivers", driver), dst)
        os.chmod(dst, 0o755)
    if spec.get("needs") == "orchestrator":
        shutil.copyfile(ctx["db_template"], os.path.join(sandbox, "kanban.db"))
    for rel in case.get("dirs", []):
        os.makedirs(os.path.join(sandbox, rel), exist_ok=True)
    for rel, content in (case.get("files") or {}).items():
        # {CWD_SLUG} in a path: the working directory with "/" as "-", which is how
        # a host names its per-project folder under the home directory
        path = os.path.join(sandbox, rel.replace("{CWD_SLUG}", os.path.realpath(sandbox).replace("/", "-")))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data = ugly.dec(content)
        if b"{SANDBOX}" in data:
            data = data.replace(b"{SANDBOX}", sandbox.encode())
        with open(path, "wb") as fh:
            fh.write(data)
    for rel, target in (case.get("symlinks") or {}).items():
        path = os.path.join(sandbox, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        os.symlink(subst(target, sandbox), path)
    if "git-init" in case.get("setup", []):
        # The repository is the case's working directory: the sandbox itself, or the
        # subdirectory "cwd" names. A tool whose store has to live outside Git gets a
        # repository beside its store this way, not around it.
        work = workdir_of(case, sandbox)
        os.makedirs(work, exist_ok=True)
        inside = (case["cwd"].strip("/") + "/") if case.get("cwd") else ""
        git = ["git", "-c", "user.name=ugly", "-c", "user.email=ugly@example.invalid",
               "-c", "init.defaultBranch=main", "-c", "commit.gpgsign=false"]
        env = {"PATH": "/usr/bin:/bin", "HOME": os.path.join(sandbox, "home"),
               "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
        # Track the case's own files only: never home/, tmp/ or the bin/ symlinks,
        # which a tool that scans tracked files would follow into /usr/bin.
        tracked = sorted(rel[len(inside):]
                         for rel in list(case.get("files") or {}) + list(case.get("symlinks") or {})
                         if rel.startswith(inside)
                         and rel[len(inside):].split("/")[0] not in SNAPSHOT_SKIP + ("home",))
        for args in (["init", "-q"], ["add", "--"] + tracked, ["commit", "-q", "-m", "seed", "--allow-empty"]):
            if args[:2] == ["add", "--"] and not tracked:
                continue
            subprocess.run(git + args, cwd=work, env=env, capture_output=True, timeout=30)
        for rel, content in (case.get("files_after_commit") or {}).items():
            path = os.path.join(sandbox, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(ugly.dec(content))


def sandbox_env(case, sandbox, ctx=None, port=None):
    home = os.path.join(sandbox, "home")
    env = {
        "PATH": os.path.join(sandbox, "bin"),
        "TMUX_TMPDIR": os.path.join(sandbox, "tmp"),
        "HOME": home,
        "TMPDIR": os.path.join(sandbox, "tmp"),
        "XDG_CONFIG_HOME": os.path.join(home, ".config"),
        "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
        "XDG_CACHE_HOME": os.path.join(home, ".cache"),
        "XDG_STATE_HOME": os.path.join(home, ".local", "state"),
        "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TZ": "UTC",
        "PYTHONDONTWRITEBYTECODE": "1",
        "ORCHESTRATORMAXXING_HARNESS_CHILD": "1",
        "GIT_CEILING_DIRECTORIES": os.path.dirname(sandbox),
        "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
        "USER": "ugly", "LOGNAME": "ugly",
    }
    for key, value in SURFACES[case["surface"]].get("env", {}).items():
        env[key] = subst(value, sandbox, ctx, port)
    for key, value in (case.get("env") or {}).items():
        env[key] = subst(value, sandbox, ctx, port)
    return env


# ── snapshots and the store check ───────────────────────────────────────────
def db_digest(path):
    """Logical state of a SQLite file: integrity plus row count per table."""
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        ok = con.execute("PRAGMA integrity_check").fetchone()[0]
        counts = {}
        for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
            try:
                counts[name] = con.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
            except sqlite3.Error:
                counts[name] = None
        con.close()
        return ("db", ok, tuple(sorted(counts.items())))
    except sqlite3.Error as exc:
        return ("db", f"unreadable: {exc}", ())


def snapshot(sandbox):
    """Every file in the sandbox, without following symlinks (a loop must not
    hang the snapshot). Big files are kept as a hash."""
    state = {}
    for root, dirs, files in os.walk(sandbox, followlinks=False):
        rel_root = os.path.relpath(root, sandbox)
        if rel_root == ".":
            dirs[:] = [d for d in dirs if d not in SNAPSHOT_SKIP]
        else:
            # a repository in a subdirectory ("cwd"): git rewrites its own index on a read
            dirs[:] = [d for d in dirs if d != ".git"]
        for name in sorted(files + [d for d in dirs if os.path.islink(os.path.join(root, d))]):
            path = os.path.join(root, name)
            rel = os.path.normpath(os.path.join(rel_root, name))
            if os.path.islink(path):
                state[rel] = ("link", os.readlink(path))
            elif name.endswith(".db"):
                state[rel] = db_digest(path)
            elif name.endswith(("-wal", "-shm")):
                continue
            else:
                try:
                    size = os.path.getsize(path)
                    with open(path, "rb") as fh:
                        data = fh.read()
                except OSError:
                    state[rel] = ("unreadable",)
                    continue
                state[rel] = ("hash", hashlib.sha256(data).hexdigest()) if size > BIG_FILE else ("bytes", data)
    return state


def _records(data):
    """(keys of the lines that parse to an object, count of lines that do not)."""
    keys, garbage = [], 0
    for line in data.split(b"\n"):
        if not line.strip():
            continue
        try:
            obj = json.loads(line.decode("utf-8"))
        except (ValueError, RecursionError):
            garbage += 1
            continue
        if not isinstance(obj, dict):
            garbage += 1
            continue
        key = obj.get("id") if isinstance(obj.get("id"), str) else None
        keys.append(key or json.dumps(obj, sort_keys=True))
    return keys, garbage


def _judge_update(rel, before, after, expect, exit_code):
    problems = []
    if before[0] != "bytes" or after[0] != "bytes":
        if before[0] == "db" and after[0] == "db":
            if after[1] != "ok":
                problems.append(f"{rel}: integrity_check {after[1]}")
            was, now = dict(before[2]), dict(after[2])
            for table, count in was.items():
                if count is not None and (now.get(table) is None or now[table] < count):
                    problems.append(f"{rel}: table {table} lost rows ({count} -> {now.get(table)})")
        return problems
    old, new = before[1], after[1]
    if rel.endswith(".jsonl"):
        if new and not new.endswith(b"\n"):
            problems.append(f"{rel}: torn tail (no final newline)")
        old_keys, old_garbage = _records(old)
        new_keys, new_garbage = _records(new)
        lost = [k for k in old_keys if k not in set(new_keys)]
        if lost:
            problems.append(f"{rel}: {len(lost)} record(s) that parsed before are gone")
        if new_garbage > old_garbage:
            problems.append(f"{rel}: {new_garbage - old_garbage} more unparseable line(s) than before")
        adds = expect.get("adds_records")
        if adds and exit_code == 0 and len(new_keys) < len(old_keys) + adds:
            problems.append(f"{rel}: exit 0 but the new record does not read back "
                            f"({len(old_keys)} -> {len(new_keys)} readable)")
    elif old and not new:
        problems.append(f"{rel}: truncated to empty")
    elif rel.endswith(".json"):
        try:
            json.loads(old.decode("utf-8"))
            was_json = True
        except (ValueError, RecursionError):
            was_json = False
        if was_json:
            try:
                json.loads(new.decode("utf-8"))
            except (ValueError, RecursionError):
                problems.append(f"{rel}: was valid JSON, no longer parses")
    return problems


def check_store(case, before, after, exit_code, appended=None):
    expect = case.get("expect", {})
    mode = expect.get("store", "atomic")
    if mode == "any":
        return []
    problems = []
    for rel in sorted(after):
        if rel not in before and TEMP_NAME.search(os.path.basename(rel)) \
                and not rel.startswith(os.path.join("home", ".cache")):
            problems.append(f"stray temporary file {rel}")
    for rel in sorted(case.get("files") or {}):
        rel = os.path.normpath(rel)
        was, now = before.get(rel), after.get(rel)
        if was is None:
            continue
        if now is None:
            problems.append(f"{rel}: deleted")
            continue
        if appended and rel == os.path.normpath(appended[0]):
            if now != ("bytes", was[1] + appended[1]):
                problems.append(f"{rel}: differs from what the second writer appended")
            continue
        if now == was:
            if mode == "atomic" and expect.get("adds_records") and exit_code == 0 and rel.endswith(".jsonl"):
                problems.append(f"{rel}: exit 0 but nothing was written")
            continue
        if mode == "unchanged":
            problems.append(f"{rel}: modified by a read-only verb")
        else:
            problems.extend(_judge_update(rel, was, now, expect, exit_code))
    for rel, texts in sorted((expect.get("file_has") or {}).items()):
        now = after.get(os.path.normpath(rel))
        body = now[1] if now and now[0] == "bytes" else b""
        for text in texts:
            if text.encode("utf-8") not in body:
                problems.append(f"{rel}: lacks {text!r} after the run")
    if mode == "unchanged":
        for rel in sorted(after):
            if rel.endswith(".db") and rel in before and after[rel] != before[rel]:
                problems.append(f"{rel}: database changed under a read-only request")
    elif mode == "atomic":
        for rel in sorted(after):
            if rel.endswith(".db") and rel in before and after[rel] != before[rel]:
                problems.extend(_judge_update(rel, before[rel], after[rel], expect, exit_code))
    return problems


# ── running one case ────────────────────────────────────────────────────────
def command(case, sandbox, ctx, port=None):
    spec = SURFACES[case["surface"]]
    argv = [subst(ugly.dec(a).decode("utf-8") if a.startswith("expand:") else a, sandbox, ctx, port)
            for a in case.get("argv", [])]
    if spec.get("needs") == "orchestrator":
        if spec.get("driver"):
            return [ctx["orch_python"], os.path.join(HERE, "drivers", spec["driver"]), ctx["repo"]] + argv
        return [ctx["orch_python"], os.path.join(ctx["repo"], case["surface"])] + argv
    return [os.path.join(ctx["repo"], case["surface"])] + argv


def stdin_bytes(case, sandbox, ctx):
    data = ugly.dec(case.get("stdin") or "")
    if b"{SANDBOX}" in data:
        data = data.replace(b"{SANDBOX}", sandbox.encode())
    if b"{TASK}" in data:
        data = data.replace(b"{TASK}", (ctx.get("task_id") or "t_missing").encode())
    return data


def first_task_id(template):
    """The id of one task in the private copy: `{TASK}` in a case stands for it,
    so a case can address a row that exists without naming it in a tracked file."""
    try:
        con = sqlite3.connect(f"file:{template}?mode=ro", uri=True)
        row = con.execute("SELECT id FROM tasks ORDER BY id LIMIT 1").fetchone()
        con.close()
    except sqlite3.Error:
        return None
    return row[0] if row and isinstance(row[0], str) else None


def redact(text, sandbox, ctx):
    text = text.replace(sandbox, "{SANDBOX}")
    if ctx.get("task_id"):
        text = text.replace(ctx["task_id"], "{TASK}")
    return text


def invoke(cmd, data, env, cwd, budget):
    hard = max(budget * 2.0, budget + 3.0)  # then the process group is killed
    start = time.monotonic()
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=env, cwd=cwd, start_new_session=True)
    except OSError as exc:
        return {"exit": None, "stdout": b"", "stderr": f"cannot start: {exc}".encode(),
                "secs": 0.0, "timed_out": False}
    try:
        out, err = proc.communicate(data, timeout=hard)
        timed_out = False
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        out, err = proc.communicate()
        timed_out = True
    return {"exit": proc.returncode, "stdout": out, "stderr": err,
            "secs": time.monotonic() - start, "timed_out": timed_out}


def strict_json(text, fmt):
    def reject(token):
        raise ValueError(f"non-standard constant {token}")
    if fmt == "jsonl":
        for line in text.splitlines():
            if line.strip():
                json.loads(line, parse_constant=reject)
        return
    json.loads(text, parse_constant=reject)


def judge_run(case, run, label=""):
    """Checks 1, 2, 3 and 5 for one invocation. Returns {check: detail}."""
    expect = case.get("expect", {})
    failed = {}
    tag = f"[{label}] " if label else ""
    if expect.get("no_traceback", True) and (TRACEBACK in run["stdout"] or TRACEBACK in run["stderr"]):
        tail = run["stderr"].decode("utf-8", "replace").strip().splitlines()
        failed["traceback"] = tag + (tail[-1][:200] if tail else "traceback on stdout")
    allowed = expect.get("exit", SURFACES[case["surface"]]["exits"])
    if run["exit"] not in allowed:
        failed["exit"] = f"{tag}exit {run['exit']} not in {allowed}"
    silent = [w for w in expect.get("stderr_has", []) if w.encode() not in run["stderr"]]
    if silent and "exit" not in failed:
        failed["exit"] = f"{tag}exit {run['exit']} without saying why (stderr lacks {silent[0]!r})"
    if expect.get("stdout_json"):
        text = run["stdout"].decode("utf-8", "replace")
        if run["exit"] == 0 or text.strip():
            try:
                strict_json(text, expect.get("stdout_format", "json"))
            except (ValueError, RecursionError) as exc:
                failed["json"] = f"{tag}stdout is not strict JSON: {str(exc)[:120]}"
    absent = [w for w in expect.get("stdout_has", []) if w.encode() not in run["stdout"]]
    if absent and "json" not in failed:
        more = f" and {len(absent) - 1} more" if len(absent) > 1 else ""
        failed["json"] = f"{tag}stdout lacks {absent[0]!r}{more}"
    budget = float(expect.get("max_seconds", 5))
    if run["timed_out"] or run["secs"] > budget:
        failed["time"] = f"{tag}{run['secs']:.2f}s over the {budget:g}s budget" + \
                         (" (killed)" if run["timed_out"] else "")
    return failed


def serve(routes):
    """A loopback HTTP fixture for tools that read a provider over HTTP. It
    answers each configured path with the case's bytes and 404 otherwise.
    Returns (server, port); the caller shuts it down."""
    import http.server
    import socketserver
    import threading

    class Handler(http.server.BaseHTTPRequestHandler):
        def _answer(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length:
                self.rfile.read(length)
            body = routes.get(self.path.split("?", 1)[0])
            if body is None:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = _answer

        def log_message(self, *_args):
            pass

    # Each case needs a listener, without a reverse DNS lookup or a long shutdown poll.
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    return server, server.server_address[1]


def wait_for(path, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if os.path.exists(path):
            return True
        time.sleep(0.005)
    return False


def run_case(case, ctx):
    spec = SURFACES.get(case["surface"])
    result = {"id": case["id"], "surface": case["surface"], "kinds": case.get("kinds", []),
              "failed": {}, "status": "pass"}
    if spec is None:
        result.update(status="not_measured", reason="surface not in the registry")
        return result
    if spec.get("needs") == "orchestrator" and not (ctx["orch_python"] and ctx["db_template"]):
        result.update(status="not_measured", reason=ctx["orch_reason"])
        return result
    sandbox = tempfile.mkdtemp(prefix="case-", dir=ctx["workdir"])
    server = None
    try:
        materialise(case, sandbox, ctx)
        work = workdir_of(case, sandbox)
        os.makedirs(work, exist_ok=True)
        port = None
        if "serve" in case:
            server, port = serve({path: ugly.dec(body) for path, body in case["serve"].items()})
        env = sandbox_env(case, sandbox, ctx, port)
        cmd = command(case, sandbox, ctx, port)
        data = stdin_bytes(case, sandbox, ctx)
        budget = float(case.get("expect", {}).get("max_seconds", 5))
        before = snapshot(sandbox)
        appended = None
        failed = {}
        race = case.get("concurrent")
        if race:
            # A second process appends to the store and stops mid-line; the tool
            # reads the torn state for real, then again once the line is whole.
            target = os.path.join(sandbox, race["file"])
            flags = os.path.join(sandbox, "tmp")
            torn, rest = ugly.dec(race["torn"]), ugly.dec(race["rest"])
            writer = subprocess.Popen(
                [sys.executable, os.path.join(HERE, "drivers", "appender.py"), target, flags],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            writer.stdin.write(json.dumps({"torn": ugly.enc(torn), "rest": ugly.enc(rest)}).encode())
            writer.stdin.close()
            if not wait_for(os.path.join(flags, "torn.flag"), 15):
                writer.kill()
                result.update(status="fail", failed={"store": "the appender never reached its torn point"})
                return result
            run = invoke(cmd, data, env, work, budget)
            failed.update(judge_run(case, run, "while torn"))
            open(os.path.join(flags, "go.flag"), "w").close()
            writer.wait(timeout=15)
            second = invoke(cmd, data, env, work, budget)
            for check, detail in judge_run(case, second, "after the append").items():
                failed.setdefault(check, detail)
            appended = (race["file"], torn + rest)
        else:
            run = invoke(cmd, data, env, work, budget)
            failed.update(judge_run(case, run))
        after = snapshot(sandbox)
        if case.get("expect", {}).get("store_unchanged_or_atomic", True):
            problems = check_store(case, before, after, run["exit"], appended)
            if problems:
                failed["store"] = "; ".join(problems)[:400]
        result["exit"] = run["exit"]
        result["secs"] = round(run["secs"], 3)
        if failed:
            result["status"] = "fail"
            result["failed"] = {check: redact(detail, sandbox, ctx) for check, detail in failed.items()}
            result["stderr_tail"] = redact(run["stderr"].decode("utf-8", "replace")[-STDERR_TAIL:], sandbox, ctx)
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
        shutil.rmtree(sandbox, ignore_errors=True)
    return result


# ── the whole corpus ────────────────────────────────────────────────────────
def run_all(cases, repo, jobs=None, workdir=None):
    own = workdir is None
    workdir = workdir or tempfile.mkdtemp(prefix="ugly-inputs-")
    os.makedirs(workdir, exist_ok=True)
    ctx = {"repo": repo, "workdir": workdir, "orch_python": None, "db_template": None,
           "task_id": None, "orch_reason": "no orchestrator case selected"}
    try:
        if any(SURFACES.get(c["surface"], {}).get("needs") == "orchestrator" for c in cases):
            ctx["orch_python"] = orchestrator_python(repo)
            if not ctx["orch_python"]:
                ctx["orch_reason"] = "no interpreter with fastapi+httpx (set UGLY_ORCH_PYTHON)"
            else:
                ctx["db_template"] = build_db_template(repo, ctx["orch_python"], workdir)
                if not ctx["db_template"]:
                    ctx["orch_reason"] = "no database to copy (set UGLY_ORCH_DB_SOURCE)"
                else:
                    ctx["task_id"] = first_task_id(ctx["db_template"])
        jobs = jobs or min(12, os.cpu_count() or 2)
        # Processes, not threads: judging a case (hashing snapshots, parsing its
        # output) is Python work that threads would serialise behind the GIL.
        with concurrent.futures.ProcessPoolExecutor(max_workers=jobs) as pool:
            results = list(pool.map(run_case, cases, [ctx] * len(cases), chunksize=4))
        # A case that failed nothing but its time budget is measured once more
        # with the machine to itself: the budget is about the tool, and a busy
        # pool or a loaded host can spend it. A tool that really is slow goes
        # over again here, and one that was killed also failed its exit check.
        for i, res in enumerate(results):
            if res["status"] == "fail" and set(res["failed"]) == {"time"}:
                results[i] = run_case(cases[i], ctx)
    finally:
        if own:
            shutil.rmtree(workdir, ignore_errors=True)
    return results


def summarise(results, open_defects, strict):
    report = {"total": len(results), "passed": 0, "failed": 0, "open": 0, "fixed_open": 0,
              "not_measured": 0, "by_surface": {}, "by_check": {c: 0 for c in CHECKS},
              "failures": [], "open_cases": [], "fixed_open_cases": [], "not_measured_cases": []}
    for res in results:
        row = report["by_surface"].setdefault(res["surface"], {"total": 0, "crashing": 0, "not_measured": 0})
        row["total"] += 1
        known = None if strict else open_defects.get(res["id"])
        if res["status"] == "not_measured":
            report["not_measured"] += 1
            row["not_measured"] += 1
            report["not_measured_cases"].append({"id": res["id"], "reason": res.get("reason", "")})
        elif res["status"] == "pass":
            report["passed"] += 1
            if known:
                report["fixed_open"] += 1
                report["fixed_open_cases"].append(res["id"])
        else:
            row["crashing"] += 1
            for check in res["failed"]:
                report["by_check"][check] += 1
            entry = {"id": res["id"], "surface": res["surface"], "exit": res.get("exit"),
                     "checks": sorted(res["failed"]), "detail": res["failed"],
                     "stderr_tail": res.get("stderr_tail", "")}
            if known:
                report["open"] += 1
                entry["handoff"] = known.get("handoff")
                report["open_cases"].append(entry)
            else:
                report["failed"] += 1
                report["failures"].append(entry)
    report["crashing_cases"] = report["failed"] + report["open"]
    report["cases"] = {res["id"]: {"status": res["status"], "exit": res.get("exit"), "secs": res.get("secs")}
                       for res in results}
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description="run ugly-input cases and apply the five oracle checks")
    ap.add_argument("--repo", default=os.path.abspath(os.path.join(HERE, "..", "..")))
    ap.add_argument("--cases", action="append")
    ap.add_argument("--only", help="comma-separated substrings of a case id or surface to run")
    ap.add_argument("--skip", help="comma-separated substrings of a case id or surface to leave out")
    ap.add_argument("--json", dest="json_out")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--jobs", type=int)
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args(argv)
    repo = os.path.abspath(args.repo)
    if not os.path.isdir(os.path.join(repo, "bin")):
        print(f"runner: {repo} is not a checkout (no bin/)", file=sys.stderr)
        return 2
    dirs = args.cases or [os.path.join(HERE, "cases"), os.path.join(HERE, "cases-received")]
    cases = load_cases([d for d in dirs if os.path.isdir(d)], args.only, args.skip)
    if not cases:
        print("runner: no cases selected", file=sys.stderr)
        return 2
    started = time.monotonic()
    results = run_all(cases, repo, args.jobs)
    report = summarise(results, load_open(os.path.join(HERE, "open-defects.json")), args.strict)
    report["repo"] = repo
    report["seconds"] = round(time.monotonic() - started, 1)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=1, sort_keys=True)
            fh.write("\n")
    for entry in report["failures"]:
        print(f"FAIL {entry['id']}  [{', '.join(entry['checks'])}]")
        for check in entry["checks"]:
            print(f"       {check}: {entry['detail'][check]}")
    for entry in report["open_cases"]:
        print(f"OPEN {entry['id']}  [{', '.join(entry['checks'])}]  -> {entry.get('handoff')}")
    for cid in report["fixed_open_cases"]:
        print(f"NOTE {cid} is listed in open-defects.json but passes now; remove the entry")
    if args.verbose:
        for res in results:
            if res["status"] == "pass":
                print(f"ok   {res['id']}  exit={res.get('exit')} {res.get('secs')}s")
    surfaces = sorted(report["by_surface"])
    skipped = {}
    for entry in report["not_measured_cases"]:
        skipped[entry["reason"]] = skipped.get(entry["reason"], 0) + 1
    for reason, count in sorted(skipped.items()):
        print(f"NOT MEASURED: {count} case(s): {reason}")
    print(f"ugly-inputs: {report['total']} cases on {len(surfaces)} surfaces in {report['seconds']}s: "
          f"{report['passed']} pass, {report['failed']} fail, {report['open']} open, "
          f"{report['not_measured']} not measured")
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
