"""Run task tools of the MCP server on an interpreter that cannot import it.

`orchestrator/mcp_server.py` and `orchestrator/dashboard/api.py` import the
web framework at module level, which the bare interpreter these checks run on
does not have. The functions under test need none of it, so they are taken out
of the source file by name and compiled exactly as written: the syntax node is
compiled directly (only the route decorator is dropped), with the file's own
line numbers, and bound to the real `dashboard` modules.

One hop is replaced. An MCP task tool reaches the dashboard by HTTP (`_dash`
runs curl against the API). Here `_dash` calls the route function that URL
maps to, with the same arguments the web framework would pass and the same
answer shape the real `_dash` returns for a 2xx and for an error. The bearer
gate of the HTTP layer is therefore not part of what these checks measure.
"""
import ast
import json
import re
from pathlib import Path
from urllib.parse import quote, unquote

import dfi


class HTTPError(Exception):
    """Stands in for fastapi.HTTPException inside the extracted route functions."""

    def __init__(self, status_code, detail=None):
        super().__init__(detail)
        self.status_code, self.detail = status_code, detail


def load(path, names, namespace: dict) -> dict:
    """Compile the named top-level functions of `path` into `namespace`."""
    path = Path(path)
    tree = ast.parse(path.read_text(), filename=str(path))
    for name in names:
        found = [n for n in tree.body
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
        if len(found) != 1:
            raise LookupError(f"{path.name} defines {len(found)} top-level functions named {name}")
        found[0].decorator_list = []
        exec(compile(ast.Module(body=found, type_ignores=[]), str(path), "exec"), namespace)
    return namespace


_ROUTES = (
    ("POST", re.compile(r"^/api/tasks/([^/]+)/accept$"), "api_accept_task", False),
    ("POST", re.compile(r"^/api/tasks/([^/]+)/heartbeat$"), "api_heartbeat", True),
)


def task_tools():
    """(tools, calls): `tool_review_accept`, `tool_heartbeat` and `_tid` from the
    MCP server, wired to the dashboard route functions their request reaches.
    `calls` records every request a tool made: method, path and body."""
    from dashboard import loop, sprints
    api = load(dfi.ORCH / "dashboard" / "api.py", [r[2] for r in _ROUTES],
               {"sprints": sprints, "loop": loop, "HTTPException": HTTPError})
    calls = []

    def _dash(method, path, body=None, timeout=30):
        calls.append({"method": method, "path": path, "body": body})
        wire = None if body is None else json.loads(json.dumps(body))
        for verb, pattern, fn, takes_body in _ROUTES:
            hit = pattern.match(path)
            if verb != method or not hit:
                continue
            args = (unquote(hit.group(1)), wire) if takes_body else (unquote(hit.group(1)),)
            try:
                data = api[fn](*args)
            except HTTPError as e:
                return json.dumps({"error": e.detail or f"HTTP {e.status_code}",
                                   "status": int(e.status_code)}, indent=2, default=str)
            return json.dumps(data, indent=2, default=str)
        raise LookupError(f"no route function wired for {method} {path}")

    tools = load(dfi.ORCH / "mcp_server.py", ["_tid", "tool_review_accept", "tool_heartbeat"],
                 {"json": json, "quote": quote, "_dash": _dash})
    return tools, calls


def tool_schema(name: str) -> dict:
    """The `inputSchema` the MCP server advertises for one tool, read from the
    TOOLS literal without importing the module."""
    tree = ast.parse((dfi.ORCH / "mcp_server.py").read_text())
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "TOOLS"):
            for item in node.value.elts:
                try:
                    tool = ast.literal_eval(item)
                except ValueError:
                    continue
                if isinstance(tool, dict) and tool.get("name") == name:
                    return tool.get("inputSchema") or {}
    raise LookupError(f"mcp_server.py advertises no tool named {name}")
