#!/usr/bin/env bash
# capacity-status — tmux status-right segment: live subscription capacity.
#
# Wraps the terminal `capacity` command (bin/capacity: Claude / Ollama
# Cloud / Codex weekly %). The 60s cache keeps tmux's 15s status tick a
# file read — the probe (Hermes HTTP + a Codex app-server spawn) runs at
# most once a minute. Any failure serves the last good text: stale beats
# blank, and the segment never errors into the status bar.
set -uo pipefail
exec python3 - <<'PY'
import json, os, subprocess, sys, time
from pathlib import Path

TTL = int(os.environ.get("CAPACITY_SEGMENT_TTL", "60"))
CACHE = Path.home() / ".cache" / "orchestratormaxxing" / "capacity-status.json"
LABELS = (("claude", "C"), ("ollama", "O"), ("codex", "X"))


def pct(provider):
    if not provider.get("available"):
        return "--"
    v = ((provider.get("weekly") or {}).get("used_percent"))
    return "--" if v is None else str(int(round(v)))


def render(report):
    parts = []
    providers = report.get("providers") or {}
    for key, label in LABELS:
        parts.append(f"{label}{pct(providers.get(key) or {})}")
    bang = "!" if report.get("status") == "critical" else ""
    return "⚡" + bang + " ".join(parts)


def cached():
    try:
        d = json.loads(CACHE.read_text())
        return d["ts"], d["text"]
    except Exception:
        return None, None


def main():
    ts, text = cached()
    if text is not None and ts is not None and time.time() - ts < TTL:
        print(text)
        return 0
    try:
        out = subprocess.run(
            ["capacity", "--json", "--no-refresh", "--timeout", "5"],
            capture_output=True, text=True, timeout=10, check=True).stdout
        text = render(json.loads(out))
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"ts": int(time.time()), "text": text}))
        tmp.replace(CACHE)
    except Exception:
        text = text or "⚡--"
    print(text)
    return 0


sys.exit(main())
PY
