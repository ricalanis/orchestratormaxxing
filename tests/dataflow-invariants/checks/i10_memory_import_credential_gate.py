#!/usr/bin/env python3
"""I10 — authentication (credential handling).

Flow: a legacy Claude memory file -> `memoryctl import-claude --apply` or
`memoryctl bridge-claude --apply` -> the private notes directory that
HARNESS_MEMORY_DIR names, outside Git.

`memoryctl add` and `supersede` refuse credential-shaped content at write time.
The import is a third write path into the same store.

Real boundary: real files, the real CLI, a scratch git repository as the
project and a notes directory beside it. The "credentials" are sentinels
assembled at run time; nothing secret is involved.
"""
import os
from pathlib import Path

import dfi

ID = "I10"
INVARIANT = "the credential gate that guards memoryctl add also guards import-claude and bridge-claude: a refused import writes and moves nothing"

# Assembled here so the literal never sits in a tracked file or a scanner hit.
SENTINELS = ["pass" + "word: " + "dfi-sentinel-not-a-secret",
             "s" + "k-" + "D" * 24]
MC = dfi.tool("memoryctl")


def notes(name):
    """A private notes directory outside Git, and the environment that selects it.
    memoryctl has no default store: it refuses to run without HARNESS_MEMORY_DIR."""
    store = dfi.SBX / f"notes-{name}"
    return store, {"HARNESS_MEMORY_DIR": str(store)}


def fact(name, body):
    return ("---\n"
            f"name: {name}\n"
            f"description: fixture {name}\n"
            "metadata:\n"
            "  type: project\n"
            "  created: 2026-12-01\n"
            "  last_verified: 2026-12-01\n"
            "  status: active\n"
            "  sensitivity: normal\n"
            "  source: \"fixture\"\n"
            "---\n"
            f"{body}\n")


def leaked(store: Path) -> list:
    hits = []
    if store.is_dir():
        for p in sorted(store.rglob("*")):
            if p.is_file():
                text = p.read_text(errors="replace")
                hits += [p.name for s in SENTINELS if s in text]
    return hits


def refusal_is_usable(r, label):
    """A refusal has to say which file and what to do, and must be the tool's
    own refusal rather than a crash that happens to exit non-zero."""
    out = r.stdout + r.stderr
    if "Traceback" in out:
        problems.append(f"{label} crashed instead of refusing: {out.strip().splitlines()[-1][:160]}")
    elif r.returncode != 0 and ("leaky-note.md" not in out or "emove the secret" not in out):
        problems.append(f"{label} refused without naming the file and the remedy: {out.strip()[-200:]!r}")
    if any(s in out for s in SENTINELS):
        problems.append(f"{label}: the refusal message echoes the credential-shaped value")


problems = []

# ── the gate exists on `add` (otherwise this check compares against nothing) ──
repo = dfi.git_repo("repo-add")
store, env = notes("add")
r = dfi.run(["python3", MC, "add", "leaky-add", "--description", "fixture", "--type", "project",
             "--source", "fixture", "--sensitivity", "normal", "--body", SENTINELS[0]], cwd=repo, env=env)
if "outside Git" in r.stderr:
    # The store was refused before the gate was reached, so nothing below would measure the gate.
    dfi.finish(ID, INVARIANT, [f"fixture: memoryctl does not accept the sandbox notes directory "
                               f"{store}: {r.stderr.strip()[-160:]}"])
if r.returncode == 0 or leaked(store):
    problems.append("fixture: `memoryctl add` accepted the sentinel; nothing to compare against")

# ── import-claude --apply ────────────────────────────────────────────────────
for i, sentinel in enumerate(SENTINELS):
    repo = dfi.git_repo(f"repo-import-{i}")
    store, env = notes(f"import-{i}")
    legacy = dfi.SBX / f"legacy-{i}"
    legacy.mkdir()
    (legacy / "clean-note.md").write_text(fact("clean-note", "an ordinary fact"))
    (legacy / "leaky-note.md").write_text(fact("leaky-note", f"deploy notes\n{sentinel}"))
    r = dfi.run(["python3", MC, "import-claude", "--from-dir", str(legacy), "--apply"], cwd=repo, env=env)
    hits = leaked(store)
    if hits:
        problems.append(f"import-claude --apply stored credential-shaped content in {hits} "
                        f"(exit {r.returncode}); `add` refuses the same text")
    elif r.returncode == 0:
        problems.append("import-claude --apply exited 0 on a file it had to refuse")
    refusal_is_usable(r, "import-claude --apply")
    if (store / "clean-note.md").exists():
        problems.append("a refused import still wrote the clean file beside the refused one "
                        "(the plan must be checked whole, before the first write)")

# A credential in the description line is as stored as one in the body.
repo = dfi.git_repo("repo-import-desc")
store, env = notes("import-desc")
legacy = dfi.SBX / "legacy-desc"
legacy.mkdir()
(legacy / "leaky-note.md").write_text(
    fact("leaky-note", "an ordinary body").replace("description: fixture leaky-note",
                                                   "description: " + SENTINELS[1]))
r = dfi.run(["python3", MC, "import-claude", "--from-dir", str(legacy), "--apply"], cwd=repo, env=env)
if leaked(store) or r.returncode == 0:
    problems.append(f"import-claude --apply accepted a credential in the description line "
                    f"(exit {r.returncode})")
refusal_is_usable(r, "import-claude --apply (description)")

# ── bridge-claude --apply ────────────────────────────────────────────────────
repo = dfi.git_repo("repo-bridge")
store, env = notes("bridge")
slug = str(repo.resolve()).replace("/", "-")
legacy = Path.home() / ".claude" / "projects" / slug / "memory"
dfi.guard(legacy)
legacy.mkdir(parents=True)
(legacy / "leaky-note.md").write_text(fact("leaky-note", SENTINELS[0]))
r = dfi.run(["python3", MC, "bridge-claude", "--apply"], cwd=repo, env=env)
hits = leaked(store)
if hits:
    problems.append(f"bridge-claude --apply stored credential-shaped content in {hits} "
                    f"(exit {r.returncode})")
elif r.returncode == 0:
    problems.append("bridge-claude --apply exited 0 on a file it had to refuse")
refusal_is_usable(r, "bridge-claude --apply")
if legacy.is_symlink() or not (legacy / "leaky-note.md").is_file():
    problems.append("the refused bridge still moved or replaced the legacy directory")

# ── a clean legacy directory still imports ───────────────────────────────────
repo = dfi.git_repo("repo-clean")
store, env = notes("clean")
legacy = dfi.SBX / "legacy-clean"
legacy.mkdir()
(legacy / "clean-note.md").write_text(fact("clean-note", "an ordinary fact"))
r = dfi.run(["python3", MC, "import-claude", "--from-dir", str(legacy), "--apply"], cwd=repo, env=env)
if r.returncode != 0 or not (store / "clean-note.md").is_file():
    problems.append(f"a clean legacy file no longer imports (exit {r.returncode}): "
                    f"{r.stderr.strip()[-160:]}")

dfi.finish(ID, INVARIANT, problems)
