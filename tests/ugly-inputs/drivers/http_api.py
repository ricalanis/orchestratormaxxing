#!/usr/bin/env python3
"""http_api.py — send requests to the orchestrator's HTTP API, in process.

Usage: http_api.py <repo>          (requests on stdin, one JSON object per line)

  {"method": "POST", "path": "/api/x", "headers": {...}, "body": "<content>"}

`body` uses the corpus content encoding (plain text, `base64:`, `expand:`).

Uses FastAPI's TestClient, so the real routing, validation and handlers run,
against the database $HERMES_KANBAN_DB names (the runner points it at a private
copy). The app's startup hooks are not run: no scheduler, no watcher.

Prints one line per request, {"n", "method", "status"}, and never the response
body, which can hold rows of the copied database. A 422 also lists the names of
the validation rules that fired ("rules"). Exit 0 when every request was
answered below 500. A 5xx, or an exception escaping a handler, is exit 1: a
handler given garbage must answer 4xx, not fall over. An escaping exception is
printed with its traceback, which is what a real server would have logged.
"""
import json
import os
import sys
import traceback
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import ugly  # noqa: E402


def main():
    repo = sys.argv[1]
    requests = [json.loads(line) for line in sys.stdin.buffer.read().splitlines() if line.strip()]
    sys.path.insert(0, os.path.join(repo, "orchestrator"))
    from dashboard import api
    from fastapi.testclient import TestClient

    logs = os.environ.get("UGLY_API_LOG_DIR")
    if logs:
        os.makedirs(logs, exist_ok=True)
        api.API_LOG_DIR = Path(logs)
        for handle in ("_API_LOG", "_API_ERR"):
            if isinstance(getattr(api, handle, None), dict):
                getattr(api, handle).update({"day": None, "fh": None})
    client = TestClient(api.app, raise_server_exceptions=True)
    worst = 0
    for n, req in enumerate(requests, 1):
        method, path = req["method"], req["path"]
        body = ugly.dec(req.get("body") or "")
        shown = path if len(path) <= 120 else path[:117] + "..."
        try:
            response = client.request(method, path, headers=req.get("headers") or {},
                                      content=body if body or method != "GET" else None)
            status = response.status_code
        except Exception:  # an exception escaped the handler: the server's 500
            status = 500
            sys.stderr.write(f"http_api: request {n} {method} {shown}: unhandled exception\n")
            traceback.print_exc()
        else:
            if status >= 500:
                why = " ".join(response.text.split())[:200]
                sys.stderr.write(f"http_api: request {n} {method} {shown} answered {status}: {why}\n")
        worst = max(worst, status)
        line = {"n": n, "method": method, "status": status}
        if status == 422:
            # Only the names of the validation rules that fired, never the body.
            try:
                detail = response.json().get("detail")
                line["rules"] = sorted({str(item.get("type")) for item in detail})
            except (ValueError, AttributeError, TypeError):
                line["rules"] = None
        print(json.dumps(line))
    # The app's request logger catches an escaping exception, answers 500 and
    # writes the traceback to its error log. Replay that log on stderr, so the
    # root cause is in the case's output the way a served process would log it.
    causes = []
    if logs:
        for name in sorted(os.listdir(logs)):
            if not name.startswith("api-errors-"):
                continue
            with open(os.path.join(logs, name), encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    try:
                        record = json.loads(line)
                    except ValueError:
                        continue
                    sys.stderr.write(str(record.get("traceback", "")))
                    cause = f"{record.get('exception')}: {' '.join(str(record.get('message', '')).split())[:160]}"
                    if cause not in causes:
                        causes.append(cause)
    if causes:
        sys.stderr.write(f"http_api: {len(causes)} distinct unhandled exception(s): " + " ; ".join(causes[:4]) + "\n")
    return 1 if worst >= 500 else 0


if __name__ == "__main__":
    sys.exit(main())
