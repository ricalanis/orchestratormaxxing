"""Root-owned admission and prospective efficiency accounting. No model calls.

This is an accident barrier for managed entrypoints, not a shared-UID sandbox.
Provider tokens are a declared quota proxy; Root attention is explicit testimony.
"""
import argparse
import contextlib
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid

SCHEMA = 1
BUDGETS = {"wall_s", "root_s", "tokens", "attempts", "planned_attempts"}
CARD_KEYS = {"schema", "task_id", "task_class", "kind", "contract_sha256", "brief_sha256", "budgets"}
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}\Z")


class Refused(ValueError):
    pass


def utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical_model(model):
    return model.removeprefix("ollama-cloud/") if isinstance(model, str) else model


def read_file(path, immutable=False, limit=1048576):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        s = os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_size > limit:
            raise Refused(f"{Path(path).name}: bounded regular file required")
        if immutable and s.st_mode & 0o222:
            raise Refused(f"{Path(path).name}: must be read-only")
        return f.read(limit + 1)


def atomic(path, data, mode=0o600, exclusive=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(prefix=".scorecard-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, sort_keys=True, indent=2, allow_nan=False)
            f.write("\n"); f.flush(); os.fsync(f.fileno())
        os.chmod(name, mode)
        if exclusive:
            os.link(name, path)  # atomic no-clobber publication
            os.unlink(name)
        else:
            os.replace(name, path)
    finally:
        if os.path.exists(name): os.unlink(name)


def policy_path():
    return Path(os.environ.get("DELEGATE_SCORECARD_POLICY", str(Path.home() / ".config/orchestratormaxxing/active-delegation-cohort.json")))


def policy():
    path = policy_path()
    if not path.exists():
        return None  # unconfigured clients and isolated historical fixtures
    p = json.loads(read_file(path))
    if set(p) != {"schema", "registry", "manifest_sha256"} or p["schema"] != SCHEMA:
        raise Refused("invalid scorecard policy; refusing execution")
    return p


@contextlib.contextmanager
def locked(p):
    base = Path(p["registry"])
    fd = os.open(base / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        raw = read_file(base / "manifest.json", immutable=True)
        if digest(raw) != p["manifest_sha256"]:
            raise Refused("preregistered cohort manifest changed")
        state = json.loads(read_file(base / "state.json", limit=16 * 1048576))
        if state.get("manifest_sha256") != p["manifest_sha256"]:
            raise Refused("cohort state does not match manifest")
        yield state
        atomic(base / "state.json", state)


def validate_card(run_dir):
    if not run_dir:
        raise Refused("scorecard required: set DELEGATE_RUN_DIR to the Root-authored run directory")
    run = Path(run_dir).resolve()
    raw = read_file(run / "scorecard.json", immutable=True)
    c = json.loads(raw)
    if set(c) != CARD_KEYS or c["schema"] != SCHEMA:
        raise Refused("scorecard.json: invalid closed schema")
    if not isinstance(c["task_id"], str) or not ID.fullmatch(c["task_id"]):
        raise Refused("scorecard: invalid task identity")
    if not isinstance(c["task_class"], str) or not ID.fullmatch(c["task_class"]):
        raise Refused("scorecard: invalid task class")
    if c["kind"] not in ("production", "internal"):
        raise Refused("scorecard kind must be production or internal")
    b = c["budgets"]
    if not isinstance(b, dict) or set(b) != BUDGETS:
        raise Refused("scorecard: all five budget fields required")
    for k, v in b.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
            raise Refused("scorecard budgets must be positive finite numbers")
        if k in ("attempts", "planned_attempts", "tokens") and not isinstance(v, int):
            raise Refused(f"scorecard {k} must be an integer")
    if b["planned_attempts"] > b["attempts"]:
        raise Refused("planned attempts exceed attempt budget")
    for name in ("contract", "brief"):
        data = read_file(run / f"{name}.md", immutable=True)
        if not data.strip(): raise Refused(f"{name}.md: must be nonempty")
        if name == "brief" and b"<!-- delegation-acceptance: root-judgment -->" in data:
            raise Refused("subjective acceptance stays with Root; delegate only a checkable component")
        actual = digest(data)
        if c[f"{name}_sha256"] != actual:
            raise Refused(f"scorecard: {name}.md changed after preregistration")
    return run, c, digest(raw)


def task_identity(c):
    return {k: c[k] for k in ("task_id", "task_class", "kind", "contract_sha256", "budgets")}


def bound_task(s, run, card, sha, create=False):
    key = str(run)
    if key in s["cards"] and s["cards"][key] != sha:
        raise Refused("registered scorecard changed")
    task = s["tasks"].get(card["task_id"])
    if task and task["identity"] != task_identity(card):
        raise Refused("task identity/criteria/budgets conflict across runs; no post-hoc edits")
    if task and task["final"] is not None:
        raise Refused("task already finalized; cannot reopen or replace cohort membership")
    if not task and create:
        slot = None
        if card["kind"] == "production" and len(s["cohort"]) < s["target"]:
            s["cohort"].append(card["task_id"]); slot = len(s["cohort"])
        task = {"identity": task_identity(card), "slot": slot, "started_at": utc(),
                "started_epoch": time.time(), "attempts": [], "final": None}
        s["tasks"][card["task_id"]] = task
    if create: s["cards"][key] = sha
    return task


def totals(task, s):
    rows = [s["attempts"][i] for i in task["attempts"]]
    values = [r["usage"]["total_tokens"] if r.get("usage") else None for r in rows]
    return rows, sum(v for v in values if v is not None), all(v is not None for v in values)


def budget_check(task, s, card, needed=1):
    if task is None: return
    rows, tokens, covered = totals(task, s)
    b = card["budgets"]
    if len(rows) + needed > b["attempts"]:
        raise Refused("attempt budget exhausted")
    if time.time() - task["started_epoch"] >= b["wall_s"]:
        raise Refused("wall-time budget exhausted")
    if tokens >= b["tokens"]:
        raise Refused("reported-token budget exhausted")
    # In-flight planned fanout is allowed; unknown completed usage cannot fund retries.
    if len(rows) >= b["planned_attempts"] and any(r["ended_at"] and r["usage"]["total_tokens"] is None for r in rows):
        raise Refused("usage unknown: cannot establish token headroom for another attempt")


def check(run_dir=None, lane=None, model=None, needed=1):
    model = canonical_model(model)
    p = policy()
    if p is None: return {"status": "unconfigured", "active": False}
    run, card, sha = validate_card(run_dir or os.environ.get("DELEGATE_RUN_DIR"))
    with locked(p) as s:
        task = bound_task(s, run, card, sha)
        inherited = os.environ.get("DELEGATE_SCORECARD_ATTEMPT")
        if os.environ.get("DELEGATE_SCORECARD_EXECUTING") == "1" and not inherited:
            raise Refused("execution marker without an admitted attempt")
        if inherited:
            a = s["attempts"].get(inherited)
            if not a or a["run_dir"] != str(run) or a["ended_at"] or a["lane"] != lane or a["model"] != model:
                raise Refused("invalid nested attempt binding")
            budget_check(task, s, card, needed=0)
        else:
            budget_check(task, s, card, needed)
        remaining = max(1, int(card["budgets"]["wall_s"]-(time.time()-task["started_epoch"]))) if task else card["budgets"]["wall_s"]
    return {"status": "ready", "active": True, "scorecard_sha256": sha, "remaining_s": remaining}


def start(run_dir=None, lane=None, model=None):
    model = canonical_model(model)
    p = policy()
    if p is None: return {"active": False, "attempt": None, "remaining_s": None}
    if not lane or not model: raise Refused("lane and exact model required")
    if model in ("caller-configured", "unresolved") or model.startswith("agent:"):
        raise Refused("resolve and pin the actual model before admission")
    run, card, sha = validate_card(run_dir or os.environ.get("DELEGATE_RUN_DIR"))
    inherited = os.environ.get("DELEGATE_SCORECARD_ATTEMPT")
    if os.environ.get("DELEGATE_SCORECARD_EXECUTING") == "1" and not inherited:
        raise Refused("execution marker without an admitted attempt")
    if inherited:
        ready=check(str(run), lane, model)
        return {"active": True, "attempt": inherited, "nested": True, "remaining_s": ready["remaining_s"]}
    with locked(p) as s:
        task = bound_task(s, run, card, sha)
        budget_check(task, s, card)
        task = bound_task(s, run, card, sha, create=True)
        ident = "sca_" + uuid.uuid4().hex
        s["attempts"][ident] = {"task_id": card["task_id"], "run_dir": str(run), "lane": lane,
                               "model": model, "started_at": utc(), "started_epoch": time.time(),
                               "ended_at": None, "elapsed_s": None, "status": "running", "usage": None}
        task["attempts"].append(ident)
        remaining = max(1, int(card["budgets"]["wall_s"] - (time.time() - task["started_epoch"])))
    return {"active": True, "attempt": ident, "nested": False, "remaining_s": remaining}


def number(value):
    return value if type(value) is int and value >= 0 else None


def usage(raw=None, fmt="ollama"):
    raw = raw if isinstance(raw, dict) else {}
    if fmt == "normalized":
        a, b, cached, total = [number(raw.get(k)) for k in ("input_tokens", "output_tokens", "cached_input_tokens", "total_tokens")]
    elif fmt == "opencode":
        a, b = number(raw.get("input")), number(raw.get("output"))
        cache = raw.get("cache") if isinstance(raw.get("cache"), dict) else {}
        cached, written = number(cache.get("read")), number(cache.get("write"))
        # OpenCode input excludes cache buckets; all are required for an honest total.
        total = sum((a, b, cached, written)) if all(v is not None for v in (a, b, cached, written)) else None
    else:
        a = number(raw.get("prompt_tokens", raw.get("input_tokens")))
        b = number(raw.get("completion_tokens", raw.get("output_tokens")))
        detail = raw.get("prompt_tokens_details") or {}
        cached = number(detail.get("cached_tokens")) if isinstance(detail, dict) else None
        total = number(raw.get("total_tokens"))
        if total is None and a is not None and b is not None: total = a + b
    return {"input_tokens": a, "output_tokens": b, "cached_input_tokens": cached,
            "total_tokens": total, "basis": "provider-token-proxy", "account_quota": None,
            "source_sha256": digest(json.dumps(raw, sort_keys=True, allow_nan=False).encode())}


def stream_usage(path):
    """Only normalized, complete per-message records; never infer missing usage as 0."""
    records = {}
    try:
        for line in read_file(path, limit=8 * 1048576).splitlines():
            try: ev = json.loads(line)
            except ValueError: continue
            part = ev.get("part") or {}
            if ev.get("type") == "scorecard_usage":
                for r in ev.get("messages", []):
                    if isinstance(r, dict) and isinstance(r.get("id"), str): records[r["id"]] = usage(r.get("tokens"), "opencode")
            elif ev.get("type") == "step_finish" and isinstance(part, dict) and isinstance(part.get("tokens"), dict):
                records[part.get("id", part.get("messageID", str(len(records))))] = usage(part["tokens"], "opencode")
    except (OSError, Refused):
        pass
    if not records or any(r["total_tokens"] is None for r in records.values()): return usage()
    return usage({k: sum(r[k] for r in records.values()) if all(r[k] is not None for r in records.values()) else None
                  for k in ("input_tokens", "output_tokens", "cached_input_tokens", "total_tokens")}, "normalized")


def message_usage(messages):
    records={m.get("id"):usage(m.get("tokens"),"opencode") for m in messages if isinstance(m,dict) and isinstance(m.get("id"),str)}
    if not records or any(r["total_tokens"] is None for r in records.values()): return usage()
    return usage({k:sum(r[k] for r in records.values()) if all(r[k] is not None for r in records.values()) else None
                  for k in ("input_tokens","output_tokens","cached_input_tokens","total_tokens")},"normalized")


def end(ident, status, raw_usage=None, fmt="ollama", elapsed_s=None):
    if not ident: return
    if status not in ("completed", "infra", "abandoned"): raise Refused("invalid terminal status")
    p = policy()
    if p is None: raise Refused("active attempt lost its policy")
    with locked(p) as s:
        a = s["attempts"].get(ident)
        if not a: raise Refused("unknown attempt")
        if a["ended_at"]: return  # idempotent terminal events never replace evidence
        a.update(ended_at=utc(), status=status,
                 elapsed_s=max(0, time.time() - a["started_epoch"]) if elapsed_s is None else elapsed_s,
                 usage=usage(raw_usage, fmt))


def abandon(run_dir):
    p = policy()
    if p is None: return
    # Cleanup must remain available even when the scorecard has been damaged.
    with locked(p) as s:
        for a in s["attempts"].values():
            if a["run_dir"] == str(Path(run_dir).resolve()) and not a["ended_at"]:
                a.update(ended_at=utc(), status="abandoned", elapsed_s=max(0, time.time()-a["started_epoch"]), usage=usage())


class Attempt:
    def __init__(self, lane, model, run_dir=None):
        self.run_dir = run_dir or os.environ.get("DELEGATE_RUN_DIR")
        self.info = start(self.run_dir, lane, model)
        self.started = time.monotonic()
        self.finished = False

    def __enter__(self): return self

    def complete(self, raw=None, fmt="ollama", status="completed"):
        if self.info["active"] and not self.info.get("nested"):
            end(self.info["attempt"], status, raw, fmt, time.monotonic()-self.started)
        self.finished = True

    def __exit__(self, typ, value, tb):
        if not self.finished: self.complete(status="infra" if typ else "abandoned")

    def timeout(self, default):
        return min(default, self.info["remaining_s"]) if self.info.get("remaining_s") else default


def prepare(args):
    run = Path(args.run_dir).resolve()
    card = {"schema": SCHEMA, "task_id": args.task_id, "task_class": args.task_class,
            "kind": args.kind, "budgets": {"wall_s": args.max_wall_s, "root_s": args.max_root_s,
            "tokens": args.max_tokens, "attempts": args.max_attempts, "planned_attempts": args.planned_attempts}}
    for name in ("contract", "brief"):
        card[name+"_sha256"] = digest(read_file(run / (name+".md"), immutable=True))
    target = run / "scorecard.json"
    if target.exists() or target.is_symlink(): raise Refused("scorecard already exists; cannot overwrite preregistration")
    atomic(target, card, 0o444, exclusive=True)
    try: validate_card(str(run))
    except Exception:
        target.unlink(); raise
    return {"status": "prepared", "run_dir": str(run), "task_id": args.task_id}


def initialize(args):
    base = Path(args.registry).resolve()
    if not ID.fullmatch(args.id) or args.target != 20: raise Refused("valid cohort id and exact target 20 required")
    if base.exists(): raise Refused("registry already exists; no cohort replacement")
    if policy_path().exists(): raise Refused("an active policy already exists; no silent cohort reset")
    base.mkdir(parents=True, mode=0o700)
    manifest = {"schema": SCHEMA, "id": args.id, "created_at": utc(), "target": 20,
                "eligibility": "first 20 distinct production task identities at managed admission; no exclusions or replacements",
                "exclusions": ["internal verification", "smoke", "planner-only"],
                "host_scope": "one user/host across projects; unmanaged/raw calls and other hosts uncovered",
                "measure": "artifact acceptance and task-budget compliance separately; tokens are a quota proxy",
                "decision": "all 20 retained, all finalized and complete measurements before sample assessment; no causal or universal claim"}
    atomic(base / "manifest.json", manifest, 0o444)
    h = digest(read_file(base / "manifest.json"))
    atomic(base / "state.json", {"schema": SCHEMA, "manifest_sha256": h, "target": 20,
                               "cohort": [], "cards": {}, "tasks": {}, "attempts": {}})
    atomic(policy_path(), {"schema": SCHEMA, "registry": str(base), "manifest_sha256": h}, exclusive=True)
    return {"status": "active", "target": 20, "enrolled": 0, "policy": str(policy_path())}


def finalize(args):
    p = policy()
    if p is None: raise Refused("no active cohort")
    run, card, sha = validate_card(args.run_dir)
    for v in (args.root_supervision_s, args.root_rewrite_s):
        if v is not None and (not math.isfinite(v) or v < 0): raise Refused("Root seconds must be nonnegative or explicitly unknown")
    evidence_hash = digest(read_file(args.evidence))
    artifact_hash = digest(read_file(args.artifact, limit=64*1048576)) if args.artifact else None
    if args.outcome == "accepted" and artifact_hash is None: raise Refused("accepted outcome requires an artifact")
    with locked(p) as s:
        task = bound_task(s, run, card, sha)
        if not task: raise Refused("task has no admitted attempts")
        rows, tokens, covered = totals(task, s)
        if any(not a["ended_at"] for a in rows): raise Refused("task has running attempts; finish or abandon them first")
        task["final"] = {"outcome": args.outcome, "at": utc(), "wall_s": max(0,time.time()-task["started_epoch"]),
                         "root_supervision_s": args.root_supervision_s, "root_rewrite_s": args.root_rewrite_s,
                         "root_effort_source": "Root-declared, not an attention sensor", "artifact_sha256": artifact_hash,
                         "evidence_sha256": evidence_hash, "final_scorecard_sha256": sha}
        result = dict(task["final"], task_id=card["task_id"])
    atomic(run / "scorecard-result.json", result, 0o444)
    return result


def report():
    p = policy()
    if p is None: return {"status": "unconfigured", "enrolled": 0}
    with locked(p) as s:
        cases = []
        for key in s["cohort"]:
            t = s["tasks"][key]; rows, tokens, covered = totals(t,s); f=t["final"]; b=t["identity"]["budgets"]
            wall = f["wall_s"] if f else max(0,time.time()-t["started_epoch"])
            breaches = []
            if wall > b["wall_s"]: breaches.append("wall_s")
            if len(rows)>b["attempts"]: breaches.append("attempts")
            if tokens>b["tokens"]: breaches.append("tokens")
            root_s = f["root_supervision_s"]+f["root_rewrite_s"] if f and all(f[k] is not None for k in ("root_supervision_s","root_rewrite_s")) else None
            if root_s is not None and root_s>b["root_s"]: breaches.append("root_s")
            complete = bool(f and covered and root_s is not None and all(a["ended_at"] for a in rows))
            cases.append({"task_id":key,"slot":t["slot"],"outcome":f["outcome"] if f else "pending",
                          "attempts":len(rows),"retries":max(0,len(rows)-b["planned_attempts"]),
                          "wall_s":wall,"worker_s":sum(a["elapsed_s"] if a["elapsed_s"] is not None else max(0,time.time()-a["started_epoch"]) for a in rows),
                          "attempt_outcomes":{k:sum(a["status"]==k for a in rows) for k in ("running","completed","infra","abandoned")},
                          "root_s":root_s,"root_rewrite_s":f["root_rewrite_s"] if f else None,
                          "tokens":tokens if covered else None,"observed_tokens_lower_bound":tokens,
                          "usage_complete":covered,"measurement_complete":complete,"budget_breaches":breaches,
                          "efficiency":("fail" if breaches else "pass" if complete and f["outcome"]=="accepted" else "unknown" if not complete else "fail")})
        accepted = sum(c["outcome"]=="accepted" for c in cases)
        complete = len(cases)==s["target"] and all(c["measurement_complete"] for c in cases)
        all_usage = bool(cases) and all(c["usage_complete"] for c in cases)
        all_root = bool(cases) and all(c["root_s"] is not None for c in cases)
        metrics = {"wall_s":sum(c["wall_s"] for c in cases),"worker_s":sum(c["worker_s"] for c in cases),
                   "root_s":sum(c["root_s"] for c in cases) if all_root else None,
                   "tokens":sum(c["tokens"] for c in cases) if all_usage else None}
        return {"status":"sample_ready_for_review" if complete else "incomplete", "target":s["target"],
                "enrolled":len(cases),"accepted":accepted,"outcomes":{k:sum(c["outcome"]==k for c in cases) for k in ("accepted","rejected","infra","abandoned","pending")},
                "measurement_complete":complete,"usage_basis":"provider-token-proxy; account quota unknown",
                "total_expenditure_all_enrolled":metrics,
                "expenditure_per_accepted_deliverable":{k:v/accepted if accepted and v is not None else None for k,v in metrics.items()},
                "sample_budget_result":("all_observed_tasks_accepted_within_budgets" if complete and all(c["efficiency"]=="pass" for c in cases) else "inefficiency_observed" if any(c["efficiency"]=="fail" for c in cases) else "insufficient_evidence"),
                "claim":"observational sample only; no proof of future nonrecurrence, causality or model superiority",
                "tasks":cases}


def internal_probe():
    p = policy()
    if p is None: return {"run_dir": None}
    # Fixed Root-authored health operation; never a production classification.
    run = Path(p["registry"]) / "internal" / uuid.uuid4().hex
    run.mkdir(parents=True, mode=0o700)
    for name in ("contract", "brief"):
        (run / (name+".md")).write_text("Fixed health probe: ask for the single word OK; no tools or other work.\n")
        (run / (name+".md")).chmod(0o444)
    return prepare(argparse.Namespace(run_dir=str(run), task_id="internal:health-"+uuid.uuid4().hex,
                   task_class="health-probe", kind="internal", max_wall_s=60, max_root_s=1,
                   max_tokens=1000000, max_attempts=1, planned_attempts=1))


def run_command(args):
    command=args.command[1:] if args.command[:1]==["--"] else args.command
    if not command: raise Refused("execution command required")
    with Attempt(args.lane,args.model,args.run_dir) as a:
        env=dict(os.environ,DELEGATE_SCORECARD_EXECUTING="1")
        if a.run_dir: env["DELEGATE_RUN_DIR"]=str(Path(a.run_dir).resolve())
        if a.info["active"]: env["DELEGATE_SCORECARD_ATTEMPT"]=a.info["attempt"]
        env["DELEGATE_EXECUTION_MODEL"]=args.model
        usage_file=args.usage_file
        if a.info["active"] and not usage_file:
            usage_file=str(Path(a.run_dir)/(a.info["attempt"]+".usage.json"))
        if usage_file: env["DELEGATE_USAGE_FILE"]=usage_file
        child=None
        previous={}
        def interrupted(sig,frame): raise KeyboardInterrupt
        try:
            for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):
                previous[sig]=signal.signal(sig,interrupted)
            child=subprocess.Popen(command,env=env,start_new_session=True)
            rc=child.wait(timeout=a.timeout(args.timeout))
            raw=None
            if usage_file and Path(usage_file).is_file():
                try: raw=json.loads(read_file(usage_file))
                except (OSError,ValueError): pass
            a.complete(raw,"normalized",status="completed" if rc==0 else "infra")
            return rc
        except (subprocess.TimeoutExpired,KeyboardInterrupt):
            if child:
                with contextlib.suppress(ProcessLookupError):os.killpg(child.pid,signal.SIGTERM)
                try:child.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    with contextlib.suppress(ProcessLookupError):os.killpg(child.pid,signal.SIGKILL)
                    child.wait()
            a.complete(status="abandoned")
            return 124
        finally:
            # A CLI can exit while an MCP/tool descendant remains in its group.
            if child:
                with contextlib.suppress(ProcessLookupError): os.killpg(child.pid, signal.SIGTERM)
            for sig,handler in previous.items():signal.signal(sig,handler)


def seconds(value):
    if value == "unknown": return None
    result = float(value)
    if not math.isfinite(result) or result < 0: raise argparse.ArgumentTypeError("nonnegative seconds or unknown required")
    return result


def extract(args):
    """Normalize official CLI usage without persisting prompt/event bodies."""
    data = read_file(args.file, limit=16*1048576).decode()
    if args.provider == "openai":
        events = []
        for line in data.splitlines():
            try: events.append(json.loads(line))
            except ValueError: pass
        values = [e.get("usage") for e in events if isinstance(e,dict) and e.get("type")=="turn.completed"]
        records = [usage(v) for v in values]
        normalized = usage({k:sum(r[k] for r in records) if records and all(r[k] is not None for r in records) else None
                            for k in ("input_tokens","output_tokens","cached_input_tokens","total_tokens")}, "normalized")
        atomic(args.usage_file, normalized)
    else:
        result = json.loads(data)
        raw = result.get("usage") or {}
        values = [number(raw.get(k)) for k in ("input_tokens","output_tokens","cache_read_input_tokens","cache_creation_input_tokens")]
        normalized = usage({"input_tokens":values[0],"output_tokens":values[1],"cached_input_tokens":values[2],
                            "total_tokens":sum(values) if all(v is not None for v in values) else None}, "normalized")
        atomic(args.usage_file,normalized)
        if not isinstance(result.get("result"),str) or result.get("is_error"): raise Refused("provider did not return a successful text result")
        print(result["result"])
    return 0


def main(argv):
    p=argparse.ArgumentParser(description="Root-owned efficiency scorecards and prospective 20-task cohort")
    sub=p.add_subparsers(dest="cmd",required=True)
    i=sub.add_parser("init");i.add_argument("--id",required=True);i.add_argument("--target",type=int,default=20);i.add_argument("--registry",required=True)
    q=sub.add_parser("prepare");q.add_argument("--run-dir",required=True);q.add_argument("--task-id",required=True);q.add_argument("--class",dest="task_class",required=True)
    q.add_argument("--kind",choices=("production","internal"),required=True)
    for flag,typ in (("wall-s",float),("root-s",float),("tokens",int),("attempts",int)):q.add_argument("--max-"+flag,type=typ,required=True)
    q.add_argument("--planned-attempts",type=int,default=1)
    for name in ("check","start"):
        q=sub.add_parser(name);q.add_argument("--run-dir");q.add_argument("--lane");q.add_argument("--model");q.add_argument("--needed",type=int,default=1)
    q=sub.add_parser("end");q.add_argument("--attempt");q.add_argument("--status",choices=("completed","infra","abandoned"),required=True);q.add_argument("--stream")
    q=sub.add_parser("abandon");q.add_argument("--run-dir",required=True)
    q=sub.add_parser("finalize");q.add_argument("--run-dir",required=True);q.add_argument("--outcome",choices=("accepted","rejected","infra","abandoned"),required=True)
    q.add_argument("--root-supervision-s",required=True,type=seconds);q.add_argument("--root-rewrite-s",required=True,type=seconds);q.add_argument("--evidence",required=True);q.add_argument("--artifact")
    sub.add_parser("report")
    sub.add_parser("probe")
    q=sub.add_parser("extract");q.add_argument("--provider",choices=("openai","anthropic"),required=True);q.add_argument("--file",required=True);q.add_argument("--usage-file",required=True)
    q=sub.add_parser("run");q.add_argument("--run-dir");q.add_argument("--lane",required=True);q.add_argument("--model",required=True);q.add_argument("--timeout",type=float,default=300);q.add_argument("--usage-file");q.add_argument("command",nargs=argparse.REMAINDER)
    args=p.parse_args(argv)
    try:
        if args.cmd=="init":out=initialize(args)
        elif args.cmd=="prepare":out=prepare(args)
        elif args.cmd=="check":out=check(args.run_dir,args.lane,args.model,args.needed)
        elif args.cmd=="start":out=start(args.run_dir,args.lane,args.model)
        elif args.cmd=="end":
            u=stream_usage(args.stream) if args.stream else usage()
            end(args.attempt,args.status,u,"normalized");out={"status":"recorded"}
        elif args.cmd=="abandon":abandon(args.run_dir);out={"status":"cleanup_recorded"}
        elif args.cmd=="finalize":out=finalize(args)
        elif args.cmd=="report":out=report()
        elif args.cmd=="probe":out=internal_probe()
        elif args.cmd=="extract":return extract(args)
        else:return run_command(args)
        print(json.dumps(out,sort_keys=True,allow_nan=False));return 0
    except (OSError,ValueError,KeyError,TypeError) as e:
        print("scorecard refused: "+str(e),file=sys.stderr);return 3
