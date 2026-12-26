"""Token storage is private, hash-only, system-local and revocable."""
import json
import os
import subprocess
import sys
from pathlib import Path
import pytest


def test_token_storage_rotation_revoke(tmp_path):
    from dashboard.outline import proposals
    path = tmp_path / "config" / "agent-tokens.json"
    token = proposals.issue_token(path, "codex@sun")
    assert proposals.member_for_token(path, token) == "codex@sun"
    assert token not in path.read_text()
    assert path.stat().st_mode & 0o777 == 0o600
    second = proposals.issue_token(path, "codex@sun")
    assert proposals.member_for_token(path, token) is None
    assert proposals.member_for_token(path, second) == "codex@sun"
    assert proposals.token_members(path) == ["codex@sun"]
    proposals.revoke_token(path, "codex@sun")
    assert proposals.member_for_token(path, second) is None
    assert proposals.member_for_token(tmp_path / "other-system.json", second) is None
    path.write_text("broken")
    assert proposals.member_for_token(path, second) is None
    with pytest.raises(ValueError):
        proposals.issue_token(path, "codex@sun")


def test_token_cli(tmp_path):
    script = Path(__file__).parents[1] / "scripts" / "dashboard-agent-token.py"
    env = {**os.environ, "HOME": str(tmp_path), "PYTHONDONTWRITEBYTECODE": "1"}
    def run(*args):
        return subprocess.run([sys.executable, str(script), *args], env=env,
                              capture_output=True, text=True, check=True).stdout.strip()
    token = run("add", "grokbot")
    assert token and token not in run("list")
    assert "grokbot" in run("list")
    run("revoke", "grokbot")
    assert "grokbot" not in run("list")


@pytest.mark.parametrize("name", ["x", "x" * 41, "BadCase", "bad name", "-option", "a\nb", "a/b",
                                  "ricardo", "RICARDO", "operator", "operador", "tu", "tú"])
def test_token_cli_refuses_reserved_or_invalid_name(tmp_path, name):
    script = Path(__file__).parents[1] / "scripts/dashboard-agent-token.py"
    env = {**os.environ, "HOME": str(tmp_path), "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run([sys.executable, str(script), "add", name], env=env,
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 1
    assert not result.stdout
    assert len(result.stderr.splitlines()) == 1
    assert "Traceback" not in result.stderr
    assert not list(tmp_path.rglob("agent-tokens.json"))
