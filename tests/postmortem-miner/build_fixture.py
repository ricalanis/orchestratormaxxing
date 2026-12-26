#!/usr/bin/env python3
"""Build the synthetic history that tests/postmortem-miner/run.sh mines.

Usage: build_fixture.py <dest>

Writes <dest>/repo (a real git repository with fixed author dates),
<dest>/transcripts (Claude-style JSONL sessions), and <dest>/expected.json
(the planted signatures, the decoys and the holdout answers).

Everything is fixed: no clock, no randomness. The planted clusters and the
thresholds they are scored against were written down in the thread's plan.md
before bin/postmortem-mine existed.
"""
import json
import os
import pathlib
import subprocess
import sys

GIT_SENTINEL = "SENTINEL_GIT_91bc"
TX_SENTINEL = "SENTINEL_TX_7f3a"
OUTSIDE_PATH = "/home/someone/secret-project/notes.md"


def main() -> int:
    dest = pathlib.Path(sys.argv[1]).resolve()
    repo = dest / "repo"
    repo.mkdir(parents=True)
    env = dict(os.environ)
    env.update({
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_AUTHOR_NAME": "Fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_NAME": "Fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
    })

    def git(*args, date=None):
        e = dict(env)
        if date:
            e["GIT_AUTHOR_DATE"] = date
            e["GIT_COMMITTER_DATE"] = date
        subprocess.run(["git", "-C", str(repo), *args], check=True, env=e,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    git("init", "-q", "-b", "main")
    counter = [0]

    def commit(day, subject, paths, body=""):
        """day is 'MM-DD' in 2026; each call lands at a distinct minute."""
        counter[0] += 1
        minute = counter[0] % 60
        hour = 9 + (counter[0] // 60) % 8
        date = f"2026-{day}T{hour:02d}:{minute:02d}:00+00:00"
        for rel in paths:
            target = repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8") as fh:
                fh.write(f"line {counter[0]}\n")
        git("add", "-A")
        message = subject + ("\n\n" + body if body else "")
        git("commit", "-q", "-m", message, date=date)

    body = f"Body text that must never be emitted: {GIT_SENTINEL}"
    log = "docs/changelog.md"  # bookkeeping decoy: touched by most fix commits

    # Seed files.
    commit("01-05", "feat: seed the tree", [
        "src/alpha.py", "src/beta.py", "bin/gamma", "lib/delta.sh",
        "src/epsilon.py", "docs/guide.md", "src/churn.py", "src/late.py",
        "src/two_a.py", "src/two_b.py", "src/sameday.py", "src/notfix.py", log,
    ])

    # P1 git:fix:src/alpha.py  (3 before 04-01, 1 after)
    commit("01-10", f"fix: alpha off by one {GIT_SENTINEL}", ["src/alpha.py", log], body)
    commit("01-20", "fix: alpha handles empty input", ["src/alpha.py", log], body)
    commit("02-05", "fix: alpha rounding", ["src/alpha.py", log], body)
    commit("04-10", "fix: alpha again", ["src/alpha.py", log], body)

    # P2 git:fix:src/beta.py  (4 before, 1 after; one fix within 48 h of a feat)
    commit("01-11", "feat(beta): new parser", ["src/beta.py"])
    commit("01-12", "fix(beta): parser crash on quotes", ["src/beta.py", log], body)
    commit("02-01", "fix(beta): trailing newline", ["src/beta.py"], body)
    commit("02-20", "fix(beta): unicode", ["src/beta.py"], body)
    commit("03-10", "fix(beta): timeout", ["src/beta.py", log], body)
    commit("04-15", "fix(beta): once more", ["src/beta.py"], body)

    # P3 git:fix:bin/gamma  (3 before, none after; mixed spellings)
    commit("01-15", "Fix gamma exit code", ["bin/gamma"], body)
    commit("02-10", "hotfix: gamma path", ["bin/gamma"], body)
    commit("03-01", "fix!: gamma flag", ["bin/gamma"], body)

    # P4 git:fix:lib/delta.sh  (5 before, 1 after; plus heavy feature churn)
    for day in ("01-06", "01-13", "01-27", "02-03", "02-17", "02-24", "03-03",
                "03-17", "04-07", "04-21"):
        commit(day, "feat(delta): more options", ["lib/delta.sh"])
    for day in ("01-08", "01-25", "02-14", "03-05", "03-20", "04-20"):
        commit(day, "fix(delta): quoting", ["lib/delta.sh", log], body)

    # P5 git:revert:src/epsilon.py  (3 before, none after)
    commit("02-02", 'Revert "feat: epsilon cache"', ["src/epsilon.py"],
           "This reverts commit 0123456789abcdef0123456789abcdef01234567.")
    commit("02-22", 'Revert "feat: epsilon retry"', ["src/epsilon.py"],
           "This reverts commit 1123456789abcdef0123456789abcdef01234567.")
    commit("03-15", "chore: back out epsilon batching", ["src/epsilon.py"],
           "This reverts commit 2123456789abcdef0123456789abcdef01234567.")

    # P6 git:fix:docs/guide.md  (3 before, 1 after; each fix also touches a
    # different one-off file, which must not cluster)
    commit("01-18", "fix(docs): guide command", ["docs/guide.md", "src/once_a.py"], body)
    commit("02-08", "fix(docs): guide link", ["docs/guide.md", "src/once_b.py"], body)
    commit("03-12", "fix(docs): guide flag", ["docs/guide.md", "src/once_c.py"], body)
    commit("05-02", "fix(docs): guide typo", ["docs/guide.md", "src/once_d.py"], body)

    # D1, D2: exactly two fixes each.
    commit("01-21", "fix: two_a first", ["src/two_a.py"])
    commit("02-21", "fix: two_a second", ["src/two_a.py"])
    commit("01-22", "fix: two_b first", ["src/two_b.py"])
    commit("03-22", "fix: two_b second", ["src/two_b.py"])

    # D3: high churn, never fixed.
    for day in ("01-07", "01-14", "01-28", "02-04", "02-11", "02-18", "02-25",
                "03-04", "03-11", "03-18", "03-25", "04-08"):
        commit(day, "feat(churn): iterate", ["src/churn.py"])

    # D4: one fix, five days after its feature.
    commit("02-06", "feat(late): add late", ["src/late.py"])
    commit("02-11", "fix(late): repair late", ["src/late.py"])

    # D5: three fixes on one day (count 3, spread 1).
    commit("03-09", "fix: sameday one", ["src/sameday.py"])
    commit("03-09", "fix: sameday two", ["src/sameday.py"])
    commit("03-09", "fix: sameday three", ["src/sameday.py"])

    # D7: sweep commits, 35 paths each, three different days.
    sweep = [f"sweep/f{i:02d}.txt" for i in range(35)]
    commit("01-30", "fix: repo-wide rename", sweep)
    commit("02-27", "fix: repo-wide reformat", sweep)
    commit("03-27", "fix: repo-wide headers", sweep)

    # D13: the word "fix" inside a subject that is not a fix commit.
    commit("01-16", "chore: prefix cleanup", ["src/notfix.py"])
    commit("02-16", "docs: fixture notes", ["src/notfix.py"])
    commit("03-16", "refactor: suffix handling, no fix needed", ["src/notfix.py"])

    # Queue and ledger live in the repository, as they do in the harness.
    knowledge = repo / "knowledge"
    knowledge.mkdir()
    queue_rows = [
        # P11 queue:flaw:bin/gamma  (3 before, 1 after)
        ("lq-000001", "2026-01-20T10:00:00Z", "contract red @ bin/gamma: exit code", "resolved"),
        ("lq-000002", "2026-02-15T10:00:00Z", "bin/gamma: flag parsing wrong again.", "resolved"),
        ("lq-000003", "2026-03-03T10:00:00Z", "regression in (bin/gamma) under load", "open"),
        ("lq-000004", "2026-04-12T10:00:00Z", "bin/gamma, yet again", "open"),
        # D11: two rows for one path, one row with no path.
        ("lq-000005", "2026-01-25T10:00:00Z", "src/two_a.py returns None", "resolved"),
        ("lq-000006", "2026-02-25T10:00:00Z", "src/two_a.py returns None again", "resolved"),
        ("lq-000007", "2026-03-05T10:00:00Z", "the operator found the wording unclear", "open"),
    ]
    with (knowledge / "loop-queue.jsonl").open("w", encoding="utf-8") as fh:
        for i, (rid, ts, flaw, status) in enumerate(queue_rows):
            row = {"id": rid, "ts": ts, "layer": "V", "source": "manual",
                   "flaw": flaw, "status": status, "round": None}
            if i == 4:
                row["recurred"] = True  # mutable field the miner must ignore
            fh.write(json.dumps(row) + "\n")
    ledger_rows = [
        # P12 ledger:fail:o:bounded-code  (3 before, none after)
        ("dl-000001", "2026-01-09T10:00:00Z", "o", "bounded-code", "fail"),
        ("dl-000002", "2026-02-09T10:00:00Z", "o", "bounded-code", "fail"),
        ("dl-000003", "2026-03-09T10:00:00Z", "o", "bounded-code", "fail"),
        # D12: passes, and a failing pair below the threshold.
        ("dl-000004", "2026-01-10T10:00:00Z", "oll", "summarize", "pass"),
        ("dl-000005", "2026-01-11T10:00:00Z", "oll", "summarize", "pass"),
        ("dl-000006", "2026-01-12T10:00:00Z", "oll", "summarize", "pass"),
        ("dl-000007", "2026-01-13T10:00:00Z", "oll", "summarize", "pass"),
        ("dl-000008", "2026-01-14T10:00:00Z", "oll", "summarize", "pass"),
        ("dl-000009", "2026-02-13T10:00:00Z", "oll", "draft", "fail"),
        ("dl-000010", "2026-03-13T10:00:00Z", "oll", "draft", "infra"),
    ]
    with (knowledge / "delegation-ledger.jsonl").open("w", encoding="utf-8") as fh:
        for rid, ts, lane, task_class, verdict in ledger_rows:
            fh.write(json.dumps({"id": rid, "ts": ts, "lane": lane,
                                 "task_class": task_class, "verdict": verdict,
                                 "note": f"note {GIT_SENTINEL}"}) + "\n")
        fh.write('{"id": "dl-broken", "ts": "2026-03-14T10:00:00Z", "lane": \n')  # torn row
    # commit() with no paths stages what was just written, byte for byte.
    commit("03-28", "chore: queue and ledger snapshot", [])

    write_transcripts(dest / "transcripts", repo)

    planted = [
        "git:fix:src/alpha.py",
        "git:fix:src/beta.py",
        "git:fix:bin/gamma",
        "git:fix:lib/delta.sh",
        "git:revert:src/epsilon.py",
        "git:fix:docs/guide.md",
        "tx:tool-error:Bash:git:exit-128:not-git-repo",
        "tx:tool-error:Edit:string-not-found",
        "tx:rework:src/alpha.py",
        "tx:reopened:src/beta.py",
        "queue:flaw:bin/gamma",
        "ledger:fail:o:bounded-code",
    ]
    decoys = [
        "git:fix:src/two_a.py",
        "git:fix:src/two_b.py",
        "git:fix:src/churn.py",
        "git:fix:src/late.py",
        "git:fix:src/sameday.py",
        "git:fix:docs/changelog.md",
        "git:fix:sweep/f00.txt",
        "git:fix:src/notfix.py",
        "git:fix:src/once_a.py",
        "tx:tool-error:Bash:python3:exit-1:python-traceback",
        "tx:tool-error:Bash:ls:exit-2:no-such-file",
        "tx:tool-error:Read:file-missing",
        "tx:rework:src/churn.py",
        "tx:reopened:src/churn.py",
        "queue:flaw:src/two_a.py",
        "ledger:fail:oll:draft",
        "ledger:infra:oll:draft",
    ]
    expected = {
        "planted": planted,
        "decoys": decoys,
        "thresholds": {"recall": 0.90, "precision": 0.90},
        "sentinels": [GIT_SENTINEL, TX_SENTINEL, "secret-project", "someone"],
        "annotations": {
            "git:fix:src/beta.py": {"count": 5, "quick_fix_48h_min": 1},
            "git:fix:lib/delta.sh": {"count": 6, "touches": 17},
            "git:fix:src/alpha.py": {"count": 4, "touches": 5},
        },
        "until": {"date": "2026-04-01", "git:fix:src/alpha.py": 3},
        "holdout": {
            "cutoff": "2026-04-01",
            "git_only": {"k": 6, "recurred": 4},
            "all_sources": {"k": 8, "recurred": 5},
        },
    }
    (dest / "expected.json").write_text(json.dumps(expected, indent=2) + "\n", encoding="utf-8")
    return 0


def write_transcripts(root: pathlib.Path, repo: pathlib.Path) -> None:
    root.mkdir(parents=True)

    class Session:
        def __init__(self, name, day):
            self.name = name
            self.day = day
            self.rows = []
            self.n = 0

        def _ts(self):
            self.n += 1
            return f"2026-{self.day}T12:{self.n % 60:02d}:00.000Z"

        def human(self, text):
            self.rows.append({"type": "user", "sessionId": self.name, "timestamp": self._ts(),
                              "message": {"role": "user", "content": f"{text} {TX_SENTINEL}"}})

        def call(self, tool, tool_input, error=None, ok="done"):
            self.n += 1
            tid = f"toolu_{self.name}_{self.n}"
            self.rows.append({"type": "assistant", "sessionId": self.name, "timestamp": self._ts(),
                              "message": {"role": "assistant", "content": [
                                  {"type": "text", "text": f"working {TX_SENTINEL}"},
                                  {"type": "tool_use", "id": tid, "name": tool, "input": tool_input}]}})
            block = {"type": "tool_result", "tool_use_id": tid,
                     "content": error if error is not None else f"{ok} {TX_SENTINEL}"}
            if error is not None:
                block["is_error"] = True
            self.rows.append({"type": "user", "sessionId": self.name, "timestamp": self._ts(),
                              "message": {"role": "user", "content": [block]}})

        def edit(self, rel, error=None):
            path = rel if rel.startswith("/") else str(repo / rel)
            self.call("Edit", {"file_path": path, "old_string": f"a {TX_SENTINEL}",
                               "new_string": "b"}, error=error)

        def write(self, extra_lines=()):
            with (root / f"{self.name}.jsonl").open("w", encoding="utf-8") as fh:
                for row in self.rows:
                    fh.write(json.dumps(row) + "\n")
                for line in extra_lines:
                    fh.write(line + "\n")

    not_git = f"Exit code 128\nfatal: not a git repository (or any parent): .git {TX_SENTINEL}"
    no_string = f"<tool_use_error>String to replace not found in file.\nString: x {TX_SENTINEL}</tool_use_error>"
    traceback = f"Exit code 1\nTraceback (most recent call last):\n  File \"x.py\" {TX_SENTINEL}"
    no_file = f"Exit code 2\nls: cannot access 'x': No such file or directory {TX_SENTINEL}"
    plain_one = f"Exit code 1\nassertion failed {TX_SENTINEL}"

    # Session one.
    s1 = Session("sess-0001", "05-04")
    s1.human("please fix the parser")
    s1.call("Bash", {"command": f"cd /tmp && git status # {TX_SENTINEL}"}, error=not_git)   # P7 (1)
    s1.edit("src/alpha.py")                                                                # rework arm
    s1.call("Bash", {"command": "python3 x.py"}, error=traceback)                           # decoy error
    s1.edit("src/alpha.py")                                                                # P9 (1)
    s1.edit("src/alpha.py", error=no_string)                                               # P8 (1)
    s1.edit("src/alpha.py")                                                                # P9 (2)
    s1.edit("src/beta.py")
    s1.human("that is not done, look again")
    s1.edit("src/beta.py")                                                                 # P10 (1)
    s1.edit(OUTSIDE_PATH)
    s1.human("and the outside file")
    s1.edit(OUTSIDE_PATH)                                                                  # reopened, outside repo: hashed
    s1.write(extra_lines=["{not json at all", ""])

    # Session two.
    s2 = Session("sess-0002", "05-05")
    s2.human("continue")
    s2.call("Bash", {"command": "GIT_PAGER=cat git log -1"}, error=not_git)                # P7 (2)
    s2.edit("src/alpha.py")
    s2.call("Bash", {"command": "ls x"}, error=no_file)                                    # decoy error
    s2.edit("src/alpha.py")                                                                # P9 (3)
    s2.edit("src/alpha.py", error=no_string)                                               # P8 (2)
    s2.edit("src/gone.py", error=no_string)                                                # P8 (3)
    s2.edit("src/beta.py")
    s2.human("still wrong")
    s2.edit("src/beta.py")                                                                 # P10 (2)
    # D10: three edits of one path in one human segment, no failure between.
    s2.edit("src/churn.py")
    s2.edit("src/churn.py")
    s2.edit("src/churn.py")
    s2.write()

    # Session three.
    s3 = Session("sess-0003", "05-06")
    s3.human("one more time")
    s3.call("Bash", {"command": "git diff"}, error=not_git)                                # P7 (3)
    s3.call("Read", {"file_path": str(repo / "src/missing.py")},
            error=f"File does not exist. {TX_SENTINEL}")                                   # D8: single class
    s3.call("Bash", {"command": "pytest -q"}, error=plain_one)
    s3.edit("src/beta.py")
    s3.human("reopen this")
    s3.edit("src/beta.py")                                                                 # P10 (3)
    s3.write()

    # A subagent transcript sits one level down, as Claude Code stores them.
    sub = root / "sess-0003" / "subagents"
    sub.mkdir(parents=True)
    (sub / "agent-aaaa.jsonl").write_text(json.dumps({
        "type": "user", "sessionId": "sess-0003", "timestamp": "2026-05-06T13:00:00.000Z",
        "message": {"role": "user", "content": f"subagent brief {TX_SENTINEL}"}}) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
