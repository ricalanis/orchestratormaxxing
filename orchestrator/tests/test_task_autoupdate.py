"""Offline end-of-turn contract; every transcript and home here is invented."""
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import time

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts/task-autoupdate"
TASK = "t_ab12cd34"


@pytest.fixture
def auto(tmp_path):
    home = tmp_path / "home"
    binary = home / ".local/bin/task-update"
    binary.parent.mkdir(parents=True)
    binary.write_text('''#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
p = Path(os.environ["HOME"])
with (p / "calls").open("a") as f:
    f.write(json.dumps([sys.argv[1:], os.environ.get("OMAXX_AGENT"),
                        os.environ.get("ORCHESTRATORMAXXING_HARNESS_CHILD")]) + "\\n")
if sys.argv[1] == "propose" and len(sys.argv) != 5:
    sys.exit(2)
if sys.argv[1] == "show":
    print(json.dumps({"task": {"status": "review", "native_status": os.environ.get("STATUS", "ready")}}))
time.sleep(float(os.environ.get("DELAY", "0")))
sys.exit(int(os.environ.get("FAIL", "0")))
''')
    binary.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith((
        "ORCHESTRATORMAXXING_", "ORCHESTRATORMAXXING_", "T3CODE_", "TASK_UPDATE_"))}
    env.update(HOME=str(home), PATH=str(binary.parent) + ":/usr/bin:/bin")

    class Fixture:
        def __init__(self):
            self.home, self.env = home, env
            self.rows = [self.msg("user", "Please fix " + TASK), self.msg("assistant", [
                {"type": "tool_use", "name": "Bash", "input": {"command": "run tests"}}]),
                self.msg("assistant", "**Fixed** the issue. Tests pass.")]

        @staticmethod
        def msg(role, content):
            return {"type": role, "message": {"role": role, "content": content}}

        def input(self, **extra):
            transcript = home / "invented.jsonl"
            transcript.write_text("\n".join(json.dumps(row) for row in self.rows))
            path = home / ("input-" + str(time.time_ns()) + ".json")
            path.write_text(json.dumps({"session_id": "invented-session", "transcript_path": str(transcript),
                                        **extra}))
            return path

        def launch(self, **extra):
            path = self.input(**extra)
            return subprocess.Popen([sys.executable, str(SCRIPT), "run", "--host", "claude", "--input", str(path)],
                                    env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        def run(self, **extra):
            proc = self.launch(**extra)
            assert proc.communicate(timeout=10) == (b"", b"")
            assert proc.returncode == 0

        def calls(self):
            path = home / "calls"
            return [json.loads(s) for s in path.read_text().splitlines()] if path.exists() else []

        def cli(self, *args):
            return subprocess.run([sys.executable, str(SCRIPT), *args], env=env,
                                  capture_output=True, text=True, timeout=10)

    return Fixture()


def test_comment_proposal_and_private_state(auto):
    path = auto.input()
    auto.run()
    calls = auto.calls()
    assert [c[0][0] for c in calls] == ["comment", "show", "propose"]
    assert calls[0][0] == ["comment", TASK, "[auto · claude] Fixed the issue. Tests pass."]
    assert all(c[1:] == ["claude", "1"] for c in calls)
    assert calls[-1][0][2] == "in_progress"
    states = list((auto.home / ".local/state/task-update/autoupdate/claude").glob("*.json"))
    assert len(states) == 1 and stat.S_IMODE(states[0].stat().st_mode) == 0o600
    assert len(list(auto.home.glob("input-*"))) == 1  # only the unused input remains
    path.unlink()


@pytest.mark.parametrize("case", ["no-id", "later-id", "subagent", "sidechain", "child", "other-child",
                                      "off", "t3", "own-comment", "no-tool", "no-close", "unsafe-session"])
def test_silent_skip(auto, case):
    extra = {}
    if case in ("no-id", "later-id"):
        auto.rows[0] = auto.msg("user", "ordinary request")
        if case == "later-id":
            auto.rows.insert(1, auto.msg("user", TASK))
    elif case == "subagent":
        extra["agent_id"] = "invented-agent"
    elif case == "sidechain":
        auto.rows[1]["isSidechain"] = True
    elif case in ("child", "other-child"):
        key = "ORCHESTRATORMAXXING_HARNESS_CHILD" if case == "child" else "ORCHESTRATORMAXXING_HARNESS_CHILD"
        auto.env[key] = "1"
    elif case in ("off", "t3"):
        config = auto.home / ".config/task-update"
        config.mkdir(parents=True)
        (config / ("autoupdate" if case == "off" else "t3-reports")).write_text("off")
        if case == "t3":
            auto.env["T3CODE_THREAD_ID"] = "invented-thread"
    elif case == "own-comment":
        auto.rows[1]["message"]["content"][0]["input"]["command"] = "task-update comment " + TASK + " done"
    elif case == "no-tool":
        auto.rows.pop(1)
    elif case == "no-close":
        auto.rows.pop()
    else:
        extra["session_id"] = "../../escape"
    auto.run(**extra)
    assert auto.calls() == []


def test_t3_without_marker_and_rate_limit(auto):
    auto.env["T3CODE_THREAD_ID"] = "invented"
    auto.run()
    auto.run()
    assert len([c for c in auto.calls() if c[0][0] == "comment"]) == 1
    state = next((auto.home / ".local/state/task-update/autoupdate/claude").glob("*.json"))
    data = json.loads(state.read_text())
    data["time"] -= 901
    state.write_text(json.dumps(data))
    auto.run()
    assert len([c for c in auto.calls() if c[0][0] == "comment"]) == 2


@pytest.mark.parametrize("status", ["ready", "in_progress", "done", "backlog"])
@pytest.mark.parametrize("tool", ["Bash", "Edit", "Read"])
def test_proposal_only_ready_and_activity(auto, status, tool):
    auto.env["STATUS"] = status
    auto.rows[1]["message"]["content"][0]["name"] = tool
    auto.run()
    proposed = [c for c in auto.calls() if c[0][0] == "propose"]
    assert bool(proposed) == (status == "ready" and tool in ("Bash", "Edit"))


def test_trim_and_redact(auto):
    auto.rows[-1] = auto.msg("assistant", "api_key: " + "a" * 40 + "\nBearer hidden\n-----BEGIN KEY-----\n"
                            + "Updated **tests**. " + "word " * 160)
    auto.run()
    text = auto.calls()[0][0][2]
    assert len(text) <= 500 and text.endswith(("word", "."))
    assert "hidden" not in text and "aaaa" not in text and "BEGIN" not in text and "**" not in text


def test_failure_recorded_once(auto):
    auto.env["FAIL"] = "1"
    auto.run()
    auto.run()
    assert len(auto.calls()) == 1
    status = json.loads(auto.cli("status", "--json").stdout)
    assert status["runs"][0]["outcome"] == "comment_failed"


def test_concurrent_runs(auto):
    auto.env["DELAY"] = "0.1"
    children = [auto.launch(), auto.launch()]
    for child in children:
        assert child.communicate(timeout=10) == (b"", b"")
    assert len([c for c in auto.calls() if c[0][0] == "comment"]) == 1


def test_hook_fast_silent_detached(auto):
    path = auto.input()
    auto.env["DELAY"] = "0.4"
    start = time.monotonic()
    result = subprocess.run([sys.executable, str(SCRIPT), "hook", "--host", "claude"],
                            input=path.read_bytes(), env=auto.env, capture_output=True, timeout=2)
    assert time.monotonic() - start < 0.3
    assert result.returncode == 0 and result.stdout == result.stderr == b""
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if len(auto.calls()) == 3:
            break
        time.sleep(0.05)
    assert len(auto.calls()) == 3


def test_hook_bad_input_silent(auto):
    for host, data in [("../bad", b"{}"), ("claude", b"x" * 65537), ("claude", b"oops")]:
        result = subprocess.run([sys.executable, str(SCRIPT), "hook", "--host", host], input=data,
                                env=auto.env, capture_output=True, timeout=2)
        assert result.returncode == 0 and result.stdout == result.stderr == b""
    assert auto.calls() == []


def test_install_symlink_backup_idempotence_and_status(auto):
    target = auto.home / "settings-real.json"
    original = '{"first":1,"hooks":{"Stop":[{"hooks":[{"type":"command","command":"keep"}]}]},"last":2}\n'
    target.write_text(original)
    settings = auto.home / ".claude/settings.json"
    settings.parent.mkdir()
    settings.symlink_to(target)
    assert auto.cli("install-hooks", "--dry-run").returncode == 0
    assert target.read_text() == original
    assert auto.cli("install-hooks").returncode == 0
    content, stamp = target.read_bytes(), target.stat().st_mtime_ns
    assert auto.cli("install-hooks").returncode == 0
    assert target.read_bytes() == content and target.stat().st_mtime_ns == stamp
    assert settings.is_symlink()
    assert Path(str(target) + ".before-task-autoupdate").read_text() == original
    data = json.loads(content)
    assert list(data) == ["first", "hooks", "last"] and len(data["hooks"]["Stop"]) == 2
    status = json.loads(auto.cli("status", "--json").stdout)
    assert status["enabled"] and status["hosts"] == ["claude"] and status["runs"] == []
    assert auto.cli("uninstall-hooks").returncode == 0
    assert json.loads(target.read_text()) == json.loads(original)


def test_absent_claude_is_not_created(auto):
    assert auto.cli("install-hooks").returncode == 0
    assert not (auto.home / ".claude").exists()


def test_stale_state_cleanup_and_recent_ten(auto):
    folder = auto.home / ".local/state/task-update/autoupdate/claude"
    folder.mkdir(parents=True)
    old = folder / "old.json"
    old.write_text('{}')
    os.utime(old, (time.time() - 15 * 86400,) * 2)
    for i in range(12):
        (folder / f"recent-{i}.json").write_text(json.dumps(
            {"time": i, "host": "claude", "task": TASK, "outcome": "commented"}))
    auto.run()
    assert not old.exists()
    rows = json.loads(auto.cli("status", "--json").stdout)["runs"]
    assert len(rows) == 10 and rows[0]["task"] == TASK
    assert rows[-1]["time"] == 3
    config = auto.home / ".config/task-update"
    config.mkdir(parents=True)
    (config / "autoupdate").write_text("off\n")
    assert not json.loads(auto.cli("status", "--json").stdout)["enabled"]
    assert auto.cli("status").stdout.startswith("off")


def test_manual_comment_previous_turn_does_not_suppress(auto):
    auto.rows[1]["message"]["content"][0]["input"]["command"] = "task-update comment " + TASK + " done"
    auto.rows.extend([auto.msg("user", "Continue"),
                      auto.msg("assistant", [{"type": "tool_use", "name": "Read", "input": {}}]),
                      auto.msg("assistant", "Checked the result.")])
    auto.run()
    assert len(auto.calls()) == 1


def test_oversized_transcript_is_not_mistaken_for_session_start(auto):
    path = auto.input()
    (auto.home / "invented.jsonl").write_text(" " * (2 * 1024 * 1024 + 1))
    result = subprocess.run([sys.executable, str(SCRIPT), "run", "--host", "claude", "--input", str(path)],
                            env=auto.env, capture_output=True, timeout=10)
    assert result.returncode == 0 and result.stdout == result.stderr == b""
    assert not path.exists() and auto.calls() == []


def test_long_session_reads_first_message_at_the_head_and_last_turn_at_the_tail(auto):
    """Root, 2026-11-16: a working session passes 2 MB quickly; it must keep reporting."""
    filler = auto.msg("user", [{"type": "tool_result", "content": "x" * 300000}])
    auto.rows = ([auto.msg("user", "Please fix " + TASK)] + [filler] * 9
                 + [auto.msg("user", "go on"), auto.msg("assistant", [
                     {"type": "tool_use", "name": "Edit", "input": {"file_path": "a.py"}}]),
                    auto.msg("assistant", "Second step done.")])
    auto.run()
    assert (auto.home / "invented.jsonl").stat().st_size > 2 * 1024 * 1024
    assert auto.calls()[0][0] == ["comment", TASK, "[auto · claude] Second step done."]


def test_long_session_without_an_id_at_the_start_stays_silent(auto):
    filler = auto.msg("user", [{"type": "tool_result", "content": "x" * 300000}])
    auto.rows = ([auto.msg("user", "Please fix the build")] + [filler] * 9
                 + [auto.msg("user", "now look at " + TASK), auto.msg("assistant", [
                     {"type": "tool_use", "name": "Edit", "input": {"file_path": "a.py"}}]),
                    auto.msg("assistant", "Done.")])
    auto.run()
    assert auto.calls() == []


def test_meta_rows_are_not_the_first_user_message(auto):
    meta = {**auto.msg("user", "Caveat: generated by local commands"), "isMeta": True}
    auto.rows = [meta] + auto.rows
    auto.run()
    assert auto.calls()[0][0][:2] == ["comment", TASK]
