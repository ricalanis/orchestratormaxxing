#!/usr/bin/env python3
"""I05 — authentication.

Flow: MCP `tools/call` -> mcp_server.handle_request -> _scope_allows(name) ->
PRIVILEGED_TOOLS -> the tool handler (delete a deal, delete a project, change
a session's auto-abort flag, start a usage scrape).

The gate is a set of names. A tool whose own description tells the client it
is PRIVILEGED / operator-only, but whose name is missing from the set, is
served to every default-scope connection: the description promises a gate the
dispatcher never applies.

Read statically (the module imports the web framework, which a bare
interpreter does not have): the set and the tool table are both literals.
"""
import ast
import re

import dfi

ID = "I05"
INVARIANT = "every MCP tool that declares itself PRIVILEGED is refused on the default scope"

src = (dfi.ORCH / "mcp_server.py").read_text()
tree = ast.parse(src)

privileged, tools = None, None
for node in tree.body:
    if isinstance(node, ast.Assign) and len(node.targets) == 1 \
            and isinstance(node.targets[0], ast.Name):
        if node.targets[0].id == "PRIVILEGED_TOOLS":
            privileged = set(ast.literal_eval(node.value))
        elif node.targets[0].id == "TOOLS":
            tools = node.value

problems = []
if privileged is None or tools is None or not isinstance(tools, ast.List):
    problems.append("could not read PRIVILEGED_TOOLS / TOOLS from mcp_server.py — "
                    "the check cannot see the gate, which is not a pass")
    dfi.finish(ID, INVARIANT, problems)

declared = {}
for elt in tools.elts:
    if not isinstance(elt, ast.Dict):
        continue
    entry = {}
    for k, v in zip(elt.keys, elt.values):
        if isinstance(k, ast.Constant) and k.value in ("name", "description"):
            try:
                entry[k.value] = ast.literal_eval(v)
            except ValueError:
                entry[k.value] = None
    if entry.get("name"):
        declared[entry["name"]] = entry.get("description") or ""

if len(declared) < 150:
    problems.append(f"only {len(declared)} tools parsed from TOOLS — the table moved or "
                    "stopped being a literal; the check would pass on nothing")

# "PRIVILEGED" as a scope declaration; "NOT privileged" (review_accept) is lower-case.
says_privileged = sorted(n for n, d in declared.items()
                         if re.search(r"(?<!NOT )\bPRIVILEGED\b", d))
if len(says_privileged) < 40:
    problems.append(f"only {len(says_privileged)} tools declare PRIVILEGED — expected dozens")

for name in says_privileged:
    if name not in privileged:
        problems.append(f"{name}: description says PRIVILEGED, dispatcher serves it on the "
                        f"default scope — \"{declared[name][:70]}…\"")

dfi.finish(ID, INVARIANT, problems)
