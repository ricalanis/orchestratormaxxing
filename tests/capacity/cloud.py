"""Offline Ollama Cloud contract for the installed-style CLI."""
import io
import json
import os
from pathlib import Path
import runpy
import tempfile
from urllib.error import HTTPError
from unittest.mock import patch

tool = runpy.run_path(str(os.environ.get("CAPACITY_TOOL_UNDER_TEST", Path(__file__).resolve().parents[2] / "bin/capacity")))
balance = {"included": {"session": {"remaining_percent": 0},
                        "weekly": {"remaining_percent": 68.17, "resets_at": "2026-12-21T00:00:00Z"}}}
usage = {"totals": {"request_count": 1152, "private": "secret"}}
calls = []

def respond(request, timeout):
    assert request.get_header("Authorization") == "Bearer fixture"
    calls.append(request.full_url)
    if request.full_url == "https://ollama.com/api/balance":
        return io.BytesIO(json.dumps(balance).encode())
    assert request.full_url == "https://ollama.com/api/usage?range=24h"
    return io.BytesIO(json.dumps(usage).encode())

with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, HOME=home, OLLAMA_API_KEY="fixture"), \
        patch("urllib.request.urlopen", respond):
    fetch = tool["_fetch_hermes"]
    with patch.dict(fetch.__globals__, _http_json=lambda *args: {"ok": True}):
        def read():
            data, errors, shared = fetch(tool["DEFAULT_HERMES_URL"], False, 3)
            return tool["_normalize_ollama"](data.get("ollama"), shared, errors.get("ollama"))
        report = read()
        assert report["available"] and report["status"] == "critical", report
        assert report["weekly"] == {"used_percent": 31.83, "resets_at": "2026-12-21T00:00:00Z"}
        assert report["usage_24h"] == {"request_count": 1152}
        assert read() == report and len(calls) == 2
        assert all("fixture" not in p.read_text() and "secret" not in p.read_text()
                   for p in Path(home).rglob("*") if p.is_file())
        os.environ["OLLAMA_API_KEY"] = "another"
        with patch("urllib.request.urlopen", side_effect=TimeoutError("secret")):
            failed = read()
            assert not failed["available"] and "secret" not in str(failed)
        fallback = {"capacity": {"weekly": {"pct": 73}, "source": "real"}}
        with patch.dict(fetch.__globals__, _http_json=lambda *args: {"ollama": fallback}):
            report = read()
            assert report["source"] == "real" and report["weekly"]["used_percent"] == 73
            assert report["refresh_error"] and report["usage_24h_error"]
        os.environ["OLLAMA_API_KEY"] = "fixture"
        with patch.dict(fetch.__globals__, _http_json=lambda *args: 1 / 0):
            assert read()["source"] == "ollama_api"
        with patch("time.time", return_value=9999999999):
            balance["included"]["session"]["remaining_percent"] = 101
            report = read()
            assert not report["available"] and report["usage_24h"]["request_count"] == 1152
            assert len(calls) == 4
        os.environ["OLLAMA_API_KEY"] = "throttled"
        limited = HTTPError("https://ollama.com/api/balance", 429, "secret", {"Retry-After": "120"}, None)
        with patch("urllib.request.urlopen", side_effect=limited) as http:
            with patch("time.time", return_value=1000):
                assert read()["error"] == "HTTP 429"
            with patch("time.time", return_value=1090):
                assert read()["error"] == "HTTP 429" and http.call_count == 2
        os.environ.pop("OLLAMA_API_KEY")
        assert not read()["available"] and len(calls) == 4
print("Ollama Cloud contract passed")
