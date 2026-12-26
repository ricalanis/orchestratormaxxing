# ugly-inputs

A regression suite that hands the harness garbage and checks that every tool
refuses it cleanly: a documented exit code, no traceback, parseable `--json`
output, a store that is unchanged or updated atomically, and an answer inside
a time budget.

    tests/ugly-inputs/run.sh            # the contract: U1-U4, about 45 s, no network
    python3 tests/ugly-inputs/runner.py --only loop-queue --verbose
    python3 tests/ugly-inputs/gen.py    # rewrite cases/ from the seed

## What is in here

| File | Role |
|---|---|
| `ugly.py` | Seeded mutators and value pools, standard library only. `KINDS` is the list of kinds of ugliness. |
| `surfaces.py` | One entry per input surface: its category, its documented exit codes and where they are documented, and the environment that pins its store inside the sandbox. |
| `gen.py` | Builds `cases/` from one `random.Random(seed)`. `--check` proves the build is deterministic and matches what is committed. |
| `cases/` | The generated corpus, one JSON file per case. Never edited by hand. |
| `cases-received/` | Cases handed over by another thread or taken from an incident. Never generated. |
| `runner.py` | Runs each case in a private sandbox and applies the five oracle checks. |
| `drivers/` | Stand-ins the sandbox needs: a second writer for the append-while-read cases, fake `hermes`/`oll`/`codex`/`omp` binaries, and the in-process HTTP driver. |
| `shape.py` | Check U2: surfaces, categories, kinds, case format. |
| `selftest.py` | Check U4: the oracle run against a tool that misbehaves on purpose. |
| `open-defects.json` | Cases known to fail, each with the handoff that owns the fix. |

## Surfaces

Eighteen tools in eight categories: hook payload parsers (`agent-guard`,
`agent-done-notify`, `session-log`), JSONL stores (`loop-queue`, `intent-queue`,
`delegate-ledger`, `win-log`), frontmatter (`memoryctl`, `mem-audit`),
transcript readers (`token-ledger`, `tool-use-eval`), provider JSON
(`capacity`, `model-priors`), config mergers (`zed-setup`, `warp-model-pin`,
`omp-setup`), the orchestrator's MCP arguments and its HTTP API.

## The case format

    {"surface": "bin/loop-queue", "argv": ["list"], "stdin": "",
     "files": {"knowledge/loop-queue.jsonl": "<content or base64:...>"},
     "expect": {"exit": [0, 1], "no_traceback": true, "stdout_json": false,
                "store_unchanged_or_atomic": true, "max_seconds": 5},
     "origin": "synthetic | dataflow-sweep | incident:<ref>"}

Content is plain text, `base64:<bytes>` for anything that is not valid UTF-8,
or `expand:[...]` for payloads too big to commit: a JSON list whose items are
literal strings or `[unit, times]` runs, joined at run time (a line over 1 MB,
100,000 nested brackets). An `argv` item may be an `expand:` directive too. `{SANDBOX}`, `{REPO}`, `{PORT}` and
`{TASK}` are replaced when the case runs. A file path may hold `{CWD_SLUG}`: the
case's working directory with `/` as `-`, which is how a host names its
per-project folder under the home directory.

Optional fields the runner understands:

- `id`, `kinds`, `note`: bookkeeping. `kinds` lists the kinds of ugliness.
- `env`, `dirs`, `symlinks`, `setup: ["git-init"]`, `files_after_commit`:
  sandbox setup. Symlinks are how the loop cases are built.
- `cwd`: a subdirectory of the sandbox the tool runs in. `git-init` then makes
  that subdirectory the repository, so a store that has to live outside Git
  (`session-log`, `memoryctl`) sits beside the repository, not inside it.
- `concurrent: {file, torn, rest}`: a second process appends `torn`, stops
  mid-line, and the tool runs against the torn file for real; then the append
  completes and the tool runs again. The file must end as the original plus
  the appended bytes.
- `serve: {path: content}`: a loopback HTTP fixture for tools that read a
  provider over HTTP. Anything else is answered 404.
- `expect.store`: `unchanged` (a read-only verb), `atomic` (the default: no
  stray temporary file, no torn tail, no record that parsed before missing, no
  new unparseable line) or `any`.
- `expect.adds_records`: an exit 0 must leave that many more readable records.
- `expect.stdout_format: "jsonl"`: one JSON document per line.
- `expect.file_has: {path: [text, ...]}`: each text must be in that file after
  the run, as UTF-8 bytes. It pins what a rewrite must keep.
- `expect.stderr_has: [text, ...]`: each text must appear on stderr. A clean
  refusal says why.
- `expect.stdout_has: [text, ...]`: each text must appear on stdout. It stops
  a guard from passing by dropping everything: the good records next to an
  ugly line must still be served.

## The five checks

| Check | A case fails it when |
|---|---|
| `traceback` | stdout or stderr holds a Python traceback |
| `exit` | the exit code is outside the tool's documented set, or stderr lacks a text the case names |
| `json` | `--json` output is not strict JSON (`NaN` and `Infinity` are rejected), or stdout lacks a text the case names |
| `store` | the store is torn, lost a record, gained an unparseable line or a stray temp file, or a read-only verb changed it |
| `time` | the run went over the case's budget (it is killed at twice the budget); a case that fails only this check is run once more alone before it counts |

A case "crashes" when any check fails. The suite's number is the count of
crashing cases.

## The sandbox

Each case gets a private directory under `TMPDIR` with its own `HOME`, and a
`PATH` holding only `python3`, `git`, `curl`, a shell and a few coreutils. No
`tmux`, `ssh`, `tailscale`, `hermes`, `codex` or `claude` can be reached, and
every store is pinned by the tool's own environment override, so a case cannot
touch a live session, another machine or the real `knowledge/` directory.

The orchestrator cases need FastAPI. The runner uses `$UGLY_ORCH_PYTHON`, then
`orchestrator/.venv/bin/python`; with neither, those cases are reported as NOT
MEASURED and never as a pass. They run against a private copy of the kanban
database (`$UGLY_ORCH_DB_SOURCE`, default `~/.hermes/kanban.db`), which is only
ever read; `{TASK}` stands for a task that exists in the copy, so no real id
is written to a case file. HTTP handlers that shell out to tmux, ssh, the
`hermes` CLI or a third-party API are left out: a 500 there would be the
sandbox's doing.

## Thinning and pins

The generator builds about 1,700 cases and keeps an evenly spread sample of
three per (tool, verb, kind) group, which is what keeps the contract under a
minute. `PINNED` in `gen.py` lists the cases that are kept regardless, because
each reproduced a distinct crash that the sample would have dropped.
`gen.py --keep 0 --out DIR` writes the full corpus for a deeper run.

## When a case fails

1. Reproduce it alone: `runner.py --only <id> --verbose`.
2. If a guard at the parse boundary fixes it (reject the input, exit with a
   documented code), write the guard as an explicit check, not a broad
   `except`, so `bin/mut` can mutate it. One guard per commit, naming the case.
3. If the fix changes what the tool does with valid input, it is not a guard.
   Hand it to the owner and list the case in `open-defects.json` with the
   handoff. A case listed there is reported as OPEN and does not fail the
   contract; `UGLY_STRICT=1` ignores the list.

## Adding a case

Add it to the matching builder in `gen.py`, run `gen.py`, commit the result. A
reproducing input from another thread goes into `cases-received/` as written,
with its `origin`.
