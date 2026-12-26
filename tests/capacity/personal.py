"""Exercise default-host quota readers and both output modes without live accounts."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import time
from unittest.mock import patch

main = runpy.run_path(str(os.environ.get("CAPACITY_TOOL_UNDER_TEST",
                          Path(__file__).resolve().parents[2] / "bin/capacity")))["main"]
g = main.__globals__
go = {"reports": [{"provider": "opencode-go", "fetchedAt": int(time.time()*1000)-600000,
                   "limits": [{"window": {"id": name, "resetsAt": 1797811200000},
                               "scope": {"provider": "opencode-go", "shared": True},
                               "amount": {"unit": "percent", "used": pct}}
                              for name, pct in [("5h", 0), ("7d", 43), ("monthly", 91)]]}]}
agy = {"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": [
    {"name": "Gemini Models", "buckets": [
        {"window": "weekly", "remaining_fraction": .144, "reset_time": "2026-12-23T01:16:35Z"},
        {"window": "5h", "remaining_fraction": .986}]},
    {"name": "Claude and GPT models", "buckets": [{"window": "weekly", "remaining_fraction": 1}]}
]}}}

def run(*args):
    out = io.StringIO()
    with redirect_stdout(out):
        code = main(list(args))
    return code, out.getvalue()

with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"T3CODE_HOME": home,
        "CAPACITY_REMOTE": "never"}, clear=True), patch.dict(g,
        _fetch_hermes=lambda *a: ({}, {}, "offline"),
        _fetch_codex=lambda *a: g["_unavailable"]("offline"),
        _personal_usage=lambda cmd, *a, **kw: {"omp": go, "agy": agy}[cmd[0]]):
    os.environ["PATH"] = "/nonexistent"
    profile = Path(home) / "userdata/providers/antigravity" / g["hashlib"].sha256(b"antigravity").hexdigest()
    (profile / "antigravity-acp").mkdir(parents=True)
    code, text = run()
    assert code == 0 and "OpenCode Go" in text and "Antigravity" in text, text
    for value in ("43%", "0%", "91% monthly", "stale", "Dec 20 18:00",
                  "Gemini", "85.6%", "1.4%", "Dec 22 19:16"):
        assert value in text, (value, text)
    for width in (40, 60, 80, 132):
        os.environ["COLUMNS"] = str(width)
        _, text = run()
        names = ("Antigravity", "Claude", "Codex", "Ollama", "OpenCode Go")
        positions = [text.index(name) for name in names]
        assert positions == sorted(positions), text
        rows = [line for line in text.splitlines() if "█" in line]
        assert len(rows) == 2 and rows[0].index("█") == rows[1].index("█"), text
        assert "OpenCode Go" in rows[1] and "████░░░░░░" in rows[1] and "43%" in rows[1]
        assert "Antigravity" in rows[0] and "█████████░" in rows[0] and "85.6%" in rows[0]
        assert max(map(len, text.splitlines())) <= width, text
        assert "Dec 22 19:16" in text and "91% monthly" in text and "1.4%" in text
    assert "Claude and GPT models" not in text, text
    data = json.loads(run("--json")[1])
    assert data["status"] == "critical" and data["providers"]["opencode-go"]["stale"]
    assert data["providers"]["antigravity"]["windows"][0]["used_percent"] == 85.6
    assert data["providers"]["antigravity"]["windows"][-1]["label"] == "Claude and GPT models · Weekly"
    go["reports"][0]["limits"].pop()
    code, text = run()
    assert code == 0 and "OpenCode Go" in text and "unavailable" in text and "85.6%" in text
    with patch.dict(g, _personal_usage=lambda *a, **kw: (_ for _ in ()).throw(subprocess.TimeoutExpired("private", 1))):
        code, text = run()
        assert code == 1 and "private" not in text and "Antigravity" in text
print("OpenCode Go and Antigravity contract passed")
