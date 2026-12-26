"""Surface registry: where external bytes enter, and how to sandbox each tool.

One entry per surface (the `surface` field of a case). `{SANDBOX}` is replaced
by the case's private directory. Every entry pins the tool's store with an
explicit environment override, so a tool can never resolve the real `knowledge/`
directory through `git rev-parse`, whatever the caller's TMPDIR is.

`exits` is the documented exit set. `exit_source` says where it is documented:
"docstring" when the tool states its codes, "code" when the tool documents none
and the set is the codes its source returns on purpose. An uncaught exception
also exits 1, which is why the traceback check is separate from this one.
"""

TS = "2026-12-24T12:00:00Z"

SURFACES = {
    # ── hook payload parsers ────────────────────────────────────────────────
    "bin/agent-guard": {
        "category": "hook-payload",
        "exits": [0, 2],
        "exit_source": "docstring: pre/check 0 allow, 2 block; post always 0",
        "env": {},
    },
    "bin/agent-done-notify": {
        "category": "hook-payload",
        "exits": [0],
        "exit_source": "docstring: fail-open, always 0",
        "env": {
            "ORCHESTRATORMAXXING_FLEET_ENV": "{SANDBOX}/fleet.env",
        },
        "stubs": {"hermes": "fake-hermes"},
    },
    "bin/session-log": {
        "category": "hook-payload",
        "exits": [0, 2],
        "exit_source": "code: check/tail always 0 (hook-safe); 2 on a bad changelog/wip argument",
        "env": {"SESSION_LOG_DIR": "{SANDBOX}/docs", "SESSION_LOG_TS": "2026-12-24 12:00"},
    },
    # ── JSONL stores ────────────────────────────────────────────────────────
    "bin/loop-queue": {
        "category": "jsonl-store",
        "exits": [0, 1, 2],
        "exit_source": "code: 0 ok, 1 not found/idle gate/lock timeout, 2 usage or refused; docstring states the gate only",
        "env": {"LOOP_QUEUE_DIR": "{SANDBOX}/knowledge", "LOOP_QUEUE_TS": TS,
                "LOOP_QUEUE_HOST": "ugly-host", "LOOP_QUEUE_CLAIMANT": "ugly@test",
                "LOOP_QUEUE_LOCK_TIMEOUT": "3"},
    },
    "bin/intent-queue": {
        "category": "jsonl-store",
        "exits": [0, 1, 2],
        "exit_source": "code: 0 ok, 1 not found/idle gate/lock timeout, 2 usage; docstring states the gate only",
        "env": {"INTENT_QUEUE_DIR": "{SANDBOX}/knowledge", "INTENT_QUEUE_TS": TS,
                "INTENT_QUEUE_LOCK_TIMEOUT": "3"},
    },
    "bin/delegate-ledger": {
        "category": "jsonl-store",
        "exits": [0, 1, 2, 3],
        "exit_source": "docstring: 0 ok, 1 unexpected error, 2 usage/validation, 3 integrity refusal",
        "env": {"DELEGATE_LEDGER_DIR": "{SANDBOX}/knowledge", "DELEGATE_LEDGER_NOW": TS},
    },
    "bin/win-log": {
        "category": "jsonl-store",
        "exits": [0, 1, 2, 3],
        "exit_source": "code: 0 ok, 1 not found, 2 usage, 3 refused (not a win); no docstring table",
        "env": {"WIN_LOG_DIR": "{SANDBOX}/knowledge", "WIN_LOG_TS": TS,
                "HERMES_KANBAN_DB": "{SANDBOX}/no-such-kanban.db"},
    },
    # ── frontmatter and index files ─────────────────────────────────────────
    "bin/memoryctl": {
        "category": "frontmatter",
        "exits": [0, 1, 2],
        "exit_source": "code: 0 ok, 1 refused or failed with a message, 2 argparse usage",
        "env": {"HARNESS_MEMORY_DIR": "{SANDBOX}/memory", "HARNESS_MEMORY_KEY": "ugly-project"},
    },
    "bin/mem-audit": {
        "category": "frontmatter",
        "exits": [0, 1, 2],
        "exit_source": "docstring: 0 clean, 1 issues found; 2 argparse usage",
        "env": {"HARNESS_MEMORY_DIR": "{SANDBOX}/memory", "HARNESS_MEMORY_KEY": "ugly-project"},
    },
    # ── transcript readers ──────────────────────────────────────────────────
    "bin/token-ledger": {
        "category": "transcript",
        "exits": [0, 1, 2, 4],
        "exit_source": "code: 0 ok, 1 error, 2 usage, 4 snapshot refused; no docstring table",
        "env": {"TOKEN_LEDGER_HOME": "{SANDBOX}/home", "TOKEN_LEDGER_REPO": "{SANDBOX}/repo",
                "TOKEN_LEDGER_NOW": TS},
    },
    "bin/tool-use-eval": {
        "category": "transcript",
        "exits": [0, 1, 2],
        "exit_source": "docstring: 0 all pass, 1 failure/regression, 2 invalid input/unavailable transport",
        "env": {"TOOL_USE_EVAL_OLL": "{SANDBOX}/bin/fake-oll",
                "UGLY_MODEL_OUTPUT": "{SANDBOX}/model-output.txt"},
        "stubs": {"fake-oll": "fake-oll"},
    },
    # ── provider and catalog JSON ───────────────────────────────────────────
    "bin/capacity": {
        "category": "provider-json",
        "exits": [0, 1, 2],
        "exit_source": "code: 0 printed (a dead provider renders as unavailable), 1 no provider readable, 2 usage",
        "env": {"CAPACITY_REMOTE": "never", "CAPACITY_TIMEOUT": "1",
                "CAPACITY_CODEX_BIN": "{SANDBOX}/bin/fake-codex",
                "ORCHESTRATORMAXXING_FLEET_ENV": "{SANDBOX}/fleet.env",
                "T3CODE_HOME": "{SANDBOX}/home/.t3"},
        "stubs": {"fake-codex": "fake-codex"},
    },
    "bin/model-priors": {
        "category": "provider-json",
        "exits": [0, 1, 2],
        "exit_source": "docstring: 0 current, 1 drift found, 2 cannot measure",
        "env": {"MODEL_PRIORS_FILE": "{SANDBOX}/knowledge/model-priors.json",
                "OLL_MODEL_CATALOG": "{SANDBOX}/knowledge/model-catalog.json"},
    },
    # ── config mergers ──────────────────────────────────────────────────────
    "bin/zed-setup": {
        "category": "config-merge",
        "exits": [0, 1, 2],
        "exit_source": "docstring + code: 0 ok/absent, 1 drift under --check, 2 refuse with the file untouched",
        "env": {},
    },
    "bin/warp-model-pin": {
        "category": "config-merge",
        "exits": [0, 1, 2, 3],
        "exit_source": "docstring: 0 ok/pinned, 1 drift (--check), 2 refusal, 3 Warp is running",
        "env": {"WARP_MODEL_PIN_LAYOUT": "linux",
                "WARP_MODEL_PIN_PREFS": "{SANDBOX}/warp/user_preferences.json",
                "WARP_MODEL_PIN_SETTINGS": "{SANDBOX}/warp/settings.toml",
                "WARP_MODEL_PIN_DB": "{SANDBOX}/warp/warp.sqlite",
                "WARP_MODEL_PIN_FAKE_RUNNING": "0"},
    },
    "bin/omp-setup": {
        "category": "config-merge",
        "exits": [0, 1, 2, 3],
        "exit_source": "docstring: 0 ok, 1 drift/error, 2 unparseable or unauthenticated, 3 refused by policy",
        "env": {"OMP_AGENT_DIR": "{SANDBOX}/home/.omp/agent",
                "OMP_SETUP_AUTH_JSON": "{SANDBOX}/auth.json",
                "OMP_BIN": "{SANDBOX}/bin/fake-omp"},
        "stubs": {"fake-omp": "fake-omp"},
    },
    # ── the orchestrator ────────────────────────────────────────────────────
    "orchestrator/mcp_server.py": {
        "category": "mcp-arguments",
        "exits": [0],
        "exit_source": "docstring: a stdio server; it answers every request and ends at EOF with 0",
        "needs": "orchestrator",
        "env": {"HERMES_KANBAN_DB": "{SANDBOX}/kanban.db",
                "DASHBOARD_INTERNAL_URL": "http://127.0.0.1:9",
                "DASHBOARD_URL": "http://127.0.0.1:9",
                "HERMES_DASHBOARD_TOKEN": "", "TESTING": "1"},
    },
    "orchestrator/dashboard/api.py": {
        "category": "http-api",
        "exits": [0],
        "exit_source": "driver: 0 when the handler answers below 500; a 5xx is exit 1",
        "needs": "orchestrator",
        "driver": "http_api.py",
        "env": {"HERMES_KANBAN_DB": "{SANDBOX}/kanban.db",
                "DASHBOARD_INTERNAL_URL": "http://127.0.0.1:9",
                "DASHBOARD_URL": "http://127.0.0.1:9",
                "HERMES_DASHBOARD_TOKEN": "", "TESTING": "1",
                "UGLY_API_LOG_DIR": "{SANDBOX}/tmp/api-logs"},
    },
}

CATEGORIES = sorted({s["category"] for s in SURFACES.values()})
