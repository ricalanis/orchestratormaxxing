"""Task kit contract: private temporary homes, loopback dashboard, no real SSH or hosts."""
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

import pytest
from test_task_update_cli import cli, provisioning, client, tokens, integration_client

ROOT = Path(__file__).parents[2]


def load_kit():
    loader = importlib.machinery.SourceFileLoader("task_kit_test", str(ROOT / "orchestrator/scripts/task-kit"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def tree(home):
    return {str(p.relative_to(home)): (p.read_bytes(), stat.S_IMODE(p.stat().st_mode), p.stat().st_mtime_ns)
            for p in home.rglob("*") if p.is_file()}


@pytest.fixture
def kit(provisioning, monkeypatch, tmp_path):
    for key in list(os.environ):
        if key.startswith(("TASK_UPDATE_", "ORCHESTRATORMAXXING_", "ORCHESTRATORMAXXING_")) or key in (
                "TASK_KIT_OFFLINE",
                "CODEX_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "HERMES_HOME", "PI_SESSION_ID",
                "HERMES_SESSION_ID", "TERM_PROGRAM"):
            monkeypatch.delenv(key, raising=False)
    for key, value in provisioning.env.items():
        if key.startswith("TASK_UPDATE_") or key in ("HOME", "OMAXX_AGENT"):
            monkeypatch.setenv(key, value)
    monkeypatch.setenv("PATH", str(tmp_path / "fake-bin") + ":/usr/bin:/bin")
    module = load_kit()
    module.home = tmp_path
    module.fixture = provisioning
    return module


def seed(kit, hosts=("claude", "codex", "opencode", "cursor", "omp", "hermes", "warp", "t3")):
    home = kit.home
    roots = {
        "claude": (".claude/skills", ".claude/CLAUDE.md"),
        "codex": (".codex/skills", ".codex/AGENTS.md"),
        "opencode": (".config/opencode/skills", ".config/opencode/AGENTS.md"),
        "cursor": (".agents/skills", ".cursor/rules/existing.mdc"),
        "omp": (".omp/agent/skills", ".omp/agent/AGENTS.md"),
        "hermes": (".hermes/skills", ".hermes/SOUL.md"),
        "warp": (".agents/skills", ".config/" + kit.harness_name(ROOT) + "/warp-global-rules.md"),
        "t3": (".agents/skills", ".t3/existing"),
        "zed": (".agents/skills", ".config/zed/AGENTS.md"),
        "devin": (".config/devin/skills", ".config/devin/existing"),
    }
    for host in hosts:
        root, instruction = roots[host]
        (home / root).mkdir(parents=True, exist_ok=True)
        path = home / instruction
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("before\n")
        path.chmod(0o640)
    if "hermes" in hosts:
        (home / ".hermes/.env").write_text("# keep\nCUSTOM=untouched\n")


def install(kit, dry_run=False):
    return kit.install(ROOT, dry_run=dry_run)


def test_install_from_empty_home_and_absent_roots(kit):
    before = tree(kit.home)
    assert install(kit)["ok"]
    assert (kit.home / ".local/bin/task-kit").read_bytes() == (ROOT / "orchestrator/scripts/task-kit").read_bytes()
    assert (kit.home / ".local/bin/task-update").read_bytes() == (
        ROOT / "orchestrator/scripts/task-update").read_bytes()
    assert not (kit.home / ".claude").exists()
    assert not (kit.home / ".agents").exists()
    assert not (kit.home / ".cursor").exists()
    assert not (kit.home / ".hermes").exists()
    assert before.items() <= tree(kit.home).items()


def test_install_all_hosts_once_and_readonly_doctor(kit):
    seed(kit)
    assert install(kit)["ok"]
    expected = {"claude", "codex", "opencode", "cursor", "omp", "hermes", "warp", "t3"}
    assert kit.fixture.count.read_text().splitlines() == ["issue"] * len(expected)
    first = tree(kit.home)
    assert install(kit)["ok"]
    assert tree(kit.home) == first
    result = kit.doctor(ROOT)
    assert result["ok"], result
    assert {row["host"] for row in result["hosts"]} == expected
    for row in result["hosts"]:
        assert row["installed"] and row["skill_current"] and row["instruction_current"]
        assert row["command_reachable"] and row["token_present"] and row["recognized"]
        assert row["signs_as"] == row["host"] + "@fixture"
    assert result["command_current"] and result["kit_current"] and result["dashboard"]["ok"]
    assert result["autoupdate_current"]
    assert first == tree(kit.home), "doctor wrote state"


def test_replaces_only_block_and_keeps_backup_and_mode(kit):
    seed(kit, ("claude",))
    path = kit.home / ".claude/CLAUDE.md"
    original = b"prefix\r\n<!-- task-update:begin v1 -->\nold\n<!-- task-update:end -->\r\nsuffix"
    path.write_bytes(original)
    assert install(kit)["ok"]
    assert path.read_bytes() == b"prefix\r\n" + kit.BLOCK.encode() + b"\r\nsuffix"
    backup = Path(str(path) + ".before-task-kit")
    assert backup.read_bytes() == original
    assert stat.S_IMODE(path.stat().st_mode) == 0o640
    assert stat.S_IMODE(backup.stat().st_mode) == 0o640
    path.write_text("new prefix\n" + kit.BLOCK + "\nnew suffix")
    assert install(kit)["ok"]
    assert backup.read_bytes() == original
    assert len(kit.BLOCK) <= 700


def test_dry_run_writes_nothing_and_issues_no_tokens(kit):
    seed(kit)
    before = tree(kit.home)
    assert install(kit, dry_run=True)["ok"]
    assert tree(kit.home) == before
    assert not kit.fixture.count.exists()


@pytest.mark.parametrize("damage,field", [("skill", "skill_current"), ("block", "instruction_current"),
                                         ("token", "token_present")])
def test_doctor_names_broken_host_and_reason(kit, damage, field):
    seed(kit, ("claude",))
    assert install(kit)["ok"]
    paths = {"skill": ".claude/skills/task-update/SKILL.md", "block": ".claude/CLAUDE.md",
             "token": ".config/task-update/token.claude"}
    path = kit.home / paths[damage]
    if damage == "block":
        path.write_text("no block\n")
    else:
        path.unlink()
    before = tree(kit.home)
    result = kit.doctor(ROOT)
    assert not result["ok"]
    row = next(row for row in result["hosts"] if row["host"] == "claude")
    assert not row[field] and field in row["errors"]
    assert tree(kit.home) == before


def test_setup_failure_does_not_stop_other_hosts(kit):
    seed(kit, ("claude", "codex"))
    kit.fixture.issuer.write_text(kit.fixture.issuer.read_text().replace(
        "import os, runpy, sys", "import os, runpy, sys\nif sys.argv[-1].startswith('claude@'): sys.exit(1)"))
    result = install(kit)
    assert not result["ok"] and any("claude" in error for error in result["errors"])
    assert (kit.home / ".config/task-update/token.codex").exists()


def test_custom_codex_root_and_hermes_env_preserved(kit, monkeypatch):
    seed(kit, ("hermes",))
    custom = kit.home / "custom-codex"
    (custom / "skills").mkdir(parents=True)
    (custom / "AGENTS.md").write_text("custom\n")
    monkeypatch.setenv("CODEX_HOME", str(custom))
    install(kit)
    assert (custom / "skills/task-update/SKILL.md").is_file()
    env = kit.home / ".hermes/.env"
    assert env.read_text() == "# keep\nCUSTOM=untouched\nOMAXX_AGENT=hermes\n"
    env.write_text("export OMAXX_AGENT=existing\n")
    install(kit)
    assert env.read_text() == "export OMAXX_AGENT=existing\n"
    assert not (kit.home / ".codex").exists()


def test_stale_commands_and_wrong_token_are_red(kit):
    seed(kit, ("claude",))
    install(kit)
    (kit.home / ".local/bin/task-update").write_text("outdated")
    (kit.home / ".local/bin/task-kit").write_text("outdated")
    (kit.home / ".config/task-update/token.claude").write_text(kit.fixture.env["TASK_UPDATE_TOKEN"] or "wrong")
    result = kit.doctor(ROOT)
    assert not result["ok"] and not result["command_current"] and not result["kit_current"]
    assert not result["hosts"][0]["recognized"]


def test_installed_cli_source_receipt_and_exit_status(kit):
    seed(kit, ("claude",))
    install(kit)
    command = kit.home / ".local/bin/task-kit"
    result = subprocess.run([sys.executable, str(command), "doctor", "--json"],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr + result.stdout
    assert json.loads(result.stdout)["ok"]
    (kit.home / ".config/task-update/token.claude").unlink()
    result = subprocess.run([sys.executable, str(command), "doctor", "--json"],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode != 0 and not json.loads(result.stdout)["ok"]


def test_fleet_fake_ssh_failure_json_and_arguments(kit, monkeypatch):
    seed(kit, ("claude",))
    install(kit)
    (kit.home / ".config/task-update/fleet").write_text("good user@other\nbad unreachable\nunsafe -bad\n")
    fake = kit.home / "fake-bin/ssh"
    fake.parent.mkdir(exist_ok=True)
    remote = kit.doctor(ROOT)
    remote["machine"] = "other"
    fake.write_text("#!/usr/bin/python3\nimport sys\n"
                    "if 'unreachable' in sys.argv: sys.exit(255)\n"
                    f"print({json.dumps(remote)!r})\n")
    fake.chmod(0o755)
    real_run = subprocess.run
    calls = []

    def run(argv, **kwargs):
        if argv[0] == "/usr/bin/ssh":
            calls.append((argv, kwargs))
            return real_run([shutil.which("ssh"), *argv[1:]], **kwargs)
        return real_run(argv, **kwargs)

    monkeypatch.setattr(kit.subprocess, "run", run)
    result = kit.fleet(ROOT)
    assert not result["ok"] and len(result["machines"]) == 4
    assert result["machines"][1]["ok"] and not result["machines"][2]["ok"]
    assert not result["machines"][3]["ok"]
    assert len(calls) == 2
    assert calls[0][0] == ["/usr/bin/ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
                           "user@other", ".local/bin/task-kit", "doctor", "--json"]
    assert calls[0][1]["timeout"] == 30 and not calls[0][1].get("shell")
    saved = json.loads((kit.home / ".local/state/task-kit/fleet.json").read_text())
    assert saved == result and saved["timestamp"] and saved["dashboards"][0]["ok"]
    assert "claude" in kit.render_fleet(result) and "unreachable" in kit.render_fleet(result)


def test_fleet_malformed_remote_response_is_failed_line(kit, monkeypatch):
    seed(kit, ("claude",))
    install(kit)
    (kit.home / ".config/task-update/fleet").write_text("bad fixture\n")
    monkeypatch.setattr(kit.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, 0, '[]', ''))
    result = kit.fleet(ROOT)
    assert not result["ok"] and not result["machines"][1]["ok"]


def test_config_rule_reused_and_existing_values_preserved(kit, monkeypatch):
    prefix = kit.harness_name(ROOT).upper()
    monkeypatch.delenv("TASK_UPDATE_URL")
    monkeypatch.delenv("TASK_UPDATE_ISSUER")
    config = kit.home / ".config/task-update"
    for name in ("url", "issuer", "machine"):
        path = config / name
        if path.exists():
            path.unlink()
    monkeypatch.setenv(prefix + "_SERVER_HOSTNAME", "other")
    monkeypatch.setenv(prefix + "_SERVER_SSH", "user@fixture")
    monkeypatch.setenv(prefix + "_DASHBOARD_URL", "http://127.0.0.1:38859")
    monkeypatch.setenv(prefix + "_TASK_UPDATE_PYTHON", "/venv/bin/python")
    monkeypatch.setenv(prefix + "_TASK_UPDATE_SCRIPT", "/repo/issuer.py")
    kit.configure(ROOT)
    assert json.loads((config / "issuer").read_text())["ssh"] == "user@fixture"
    assert (config / "url").read_text().strip() == "http://127.0.0.1:38859"
    before = tree(kit.home)
    monkeypatch.setenv(prefix + "_DASHBOARD_URL", "http://127.0.0.1:38858")
    kit.configure(ROOT)
    assert tree(kit.home) == before



def test_devin_zed_and_shared_roots(kit):
    seed(kit, ("devin", "zed", "t3"))
    (kit.home / ".config/cognition/skills").mkdir(parents=True)
    install(kit)
    report = kit.doctor(ROOT)
    assert report["ok"], json.dumps(report)
    assert {row["host"] for row in report["hosts"]} == {"devin", "zed", "t3"}
    assert (kit.home / ".config/cognition/skills/task-update/SKILL.md").is_file()
    assert not (kit.home / ".config/devin/AGENTS.md").exists()
    for row in report["hosts"]:
        assert row["identity_method"] == "OMAXX_AGENT=" + row["host"]


def test_host_without_instruction_file_is_not_created(kit):
    (kit.home / ".claude/skills").mkdir(parents=True)
    install(kit)
    report = kit.doctor(ROOT)
    assert report["ok"] and not report["hosts"][0]["instruction_applicable"]
    assert not (kit.home / ".claude/CLAUDE.md").exists()


def test_offline_install_deploys_skills_without_provisioning(kit, monkeypatch):
    seed(kit, ("claude",))
    monkeypatch.setenv("TASK_KIT_OFFLINE", "1")
    real_run = kit.subprocess.run

    def local_only(argv, **kwargs):
        assert "setup" not in argv
        return real_run(argv, **kwargs)

    monkeypatch.setattr(kit.subprocess, "run", local_only)
    result = install(kit)
    assert result["ok"] and result["offline"]
    for name in ("task-update", "task-batch"):
        assert (kit.home / ".claude/skills" / name / "SKILL.md").is_file()
    assert not (kit.home / ".config/task-update/token.claude").exists()


def test_optional_autoupdate_hook_and_dry_run(kit, monkeypatch):
    seed(kit, ("claude",))
    calls = []
    real_run = kit.subprocess.run

    def run(argv, **kwargs):
        if argv[-1] == "install-hooks":
            calls.append(argv)
        return real_run(argv, **kwargs)

    monkeypatch.setattr(kit.subprocess, "run", run)
    install(kit, dry_run=True)
    assert calls == []
    assert install(kit)["ok"]
    assert calls == [[str(kit.home / ".local/bin/task-autoupdate"), "install-hooks"]]
    settings = json.loads((kit.home / ".claude/settings.json").read_text())
    assert "task-autoupdate" in settings["hooks"]["Stop"][0]["hooks"][0]["command"]


def test_doctor_token_mode_and_foreign_identity(kit):
    seed(kit, ("claude",))
    install(kit)
    token = kit.home / ".config/task-update/token.claude"
    token.chmod(0o644)
    assert not kit.doctor(ROOT)["hosts"][0]["recognized"]
    token.chmod(0o600)
    token.write_text(kit.fixture.folder.joinpath("token.codex").read_text()
                     if kit.fixture.folder.joinpath("token.codex").exists() else "invalid")
    assert not kit.doctor(ROOT)["hosts"][0]["recognized"]


def test_all_hosts_and_roots_in_one_install(kit):
    seed(kit, kit.HOSTS)
    install(kit)
    report = kit.doctor(ROOT)
    assert report["ok"], json.dumps(report)
    assert {row["host"] for row in report["hosts"]} == set(kit.HOSTS)
    assert kit.fixture.count.read_text().splitlines() == ["issue"] * len(kit.HOSTS)


def test_broken_block_is_reported_without_clobbering(kit):
    seed(kit, ("claude",))
    path = kit.home / ".claude/CLAUDE.md"
    original = "keep\n<!-- task-update:begin v1 -->\nno end"
    path.write_text(original)
    report = install(kit)
    assert not report["ok"] and any("CLAUDE.md" in error for error in report["errors"])
    assert path.read_text() == original


def test_doctor_does_not_create_bytecode_and_skill_stays_managed(kit):
    seed(kit, ("claude",))
    install(kit)
    folder = kit.home / "standalone-source"
    (folder / "orchestrator/scripts").mkdir(parents=True)
    (folder / "plugins").mkdir()
    skill = ROOT / "plugins" / kit.harness_name(ROOT) / "skills/task-update"
    source_skill = folder / "plugins" / kit.harness_name(ROOT) / "skills/task-update"
    shutil.copytree(skill, source_skill)
    for name in ("task-kit", "task-update"):
        shutil.copyfile(ROOT / "orchestrator/scripts" / name, folder / "orchestrator/scripts" / name)
    before = tree(folder)
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    result = subprocess.run([sys.executable, str(folder / "orchestrator/scripts/task-kit"), "doctor", "--json"],
                            env=env, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
    assert tree(folder) == before
    marker = kit.home / ".claude/skills/task-update/.orchestratormaxxing-source.json"
    provenance = json.loads(marker.read_text())
    assert provenance["name"] == "task-update"
    assert provenance["managed_by"] == "orchestratormaxxing/bin/sync-agent-skills"


def test_upgrade_refreshes_task_skill_provenance(kit):
    seed(kit, ("claude",))
    assert install(kit)["ok"]
    root = kit.home / ".claude/skills"
    for name in ("task-update", "task-batch"):
        marker = root / name / ".orchestratormaxxing-source.json"
        expected = json.loads(marker.read_text())
        marker.write_text(json.dumps(dict(expected, tree_sha256="0" * 64)))
        harness = kit.harness_name(ROOT)
        native = root / name / f".{harness}-source.json"
        owned = dict(expected, managed_by=f"{harness}/bin/sync-agent-skills")
        native.write_text(json.dumps(dict(owned, tree_sha256="0" * 64)))
        assert install(kit)["ok"]
        assert json.loads(marker.read_text()) == expected
        assert json.loads(native.read_text()) == owned


def test_symlinked_instruction_and_env_files_keep_their_links(kit):
    """Root, 2026-11-16: on the work machine these files are links into a state folder."""
    seed(kit, ("claude", "hermes"))
    state = kit.home / "state"
    state.mkdir()
    links = {}
    for name in (".claude/CLAUDE.md", ".hermes/SOUL.md", ".hermes/.env"):
        link = kit.home / name
        real = state / name.replace("/", "_")
        real.write_bytes(link.read_bytes())
        link.unlink()
        link.symlink_to(real)
        links[link] = real
    assert install(kit)["ok"]
    for link, real in links.items():
        assert link.is_symlink() and link.resolve() == real.resolve(), link
    assert kit.BLOCK in (state / ".claude_CLAUDE.md").read_text()
    assert kit.BLOCK in (state / ".hermes_SOUL.md").read_text()
    assert (state / ".hermes_.env").read_text().endswith("OMAXX_AGENT=hermes\n")
    assert Path(str(state / ".claude_CLAUDE.md") + ".before-task-kit").read_text() == "before\n"
    assert kit.doctor(ROOT)["ok"]


def test_host_without_own_skill_folder_uses_shared_root(kit):
    """Root, 2026-11-16: omp and Devin read the shared skill folder when they have none of their own."""
    seed(kit, ("cursor",))
    (kit.home / ".omp/agent").mkdir(parents=True)
    (kit.home / ".omp/agent/AGENTS.md").write_text("before\n")
    assert install(kit)["ok"]
    result = kit.doctor(ROOT)
    assert result["ok"], result
    assert {row["host"] for row in result["hosts"]} == {"cursor", "omp"}
    assert not (kit.home / ".omp/agent/skills").exists()


def test_fleet_trusts_each_machine_for_its_own_dashboard(kit, monkeypatch):
    """Root, 2026-11-16: a remote machine's address may be its own loopback or a name this machine cannot resolve."""
    seed(kit, ("claude",))
    install(kit)
    (kit.home / ".config/task-update/fleet").write_text("other user@other\n")
    remote = kit.doctor(ROOT)
    remote["machine"] = "other"
    remote["dashboard"] = {"url": "https://name-that-does-not-resolve.invalid:5555", "ok": True}
    fake = kit.home / "fake-bin/ssh"
    fake.parent.mkdir(exist_ok=True)
    fake.write_text("#!/usr/bin/python3\n" f"print({json.dumps(remote)!r})\n")
    fake.chmod(0o755)
    real_run = subprocess.run
    monkeypatch.setattr(kit.subprocess, "run", lambda argv, **kw: real_run(
        [shutil.which("ssh"), *argv[1:]] if argv[0] == "/usr/bin/ssh" else argv, **kw))
    result = kit.fleet(ROOT)
    assert result["ok"], result
    assert [d["machine"] for d in result["dashboards"]] == [result["machines"][0]["name"], "other"]
    assert all(d["ok"] for d in result["dashboards"])


def test_doctor_detects_stale_autoupdate(kit):
    seed(kit, ("claude",))
    assert install(kit)["ok"]
    (kit.home / ".local/bin/task-autoupdate").write_text("stale")
    result = kit.doctor(ROOT)
    assert not result["autoupdate_current"] and not result["ok"]
