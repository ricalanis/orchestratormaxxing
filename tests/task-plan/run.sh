#!/usr/bin/env bash
# Tier 1c: real tmux transport with fake long-lived agent CLIs.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
. "$ROOT/tests/lib/precondition.sh"
harness_need_cmd tmux "task-plan: tmux"
SCRATCH="$(mktemp -d "${TMPDIR:-/tmp}/task-plan.XXXXXX")"
TARGET_BIN="${TASK_PLAN_BIN_UNDER_TEST:-$ROOT/bin/task-plan}"
export TMUX_TMPDIR="$SCRATCH/tmux"
unset TMUX

cleanup() {
  while IFS= read -r session; do
    [[ -n "$session" ]] && tmux kill-session -t "=$session" 2>/dev/null || true
  done < <(tmux list-sessions -F '#{session_name}' 2>/dev/null || true)
  rm -rf "$SCRATCH"
}
trap cleanup EXIT
fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
mkdir -p "$TMUX_TMPDIR" "$SCRATCH/bin" "$SCRATCH/home/dev/fallback-project" \
  "$SCRATCH/repo-project" "$SCRATCH/astra-project" "$SCRATCH/home"

export HOME="$SCRATCH/home"
export HERMES_KANBAN_DB="$SCRATCH/kanban.db"
export TASK_PLAN_AGENT_LOG="$SCRATCH/agents.jsonl"
export TASK_PLAN_SIDE_EFFECT_LOG="$SCRATCH/side-effects.log"
export HERMES_DASHBOARD_TOKEN="test-token"
export ORCH_DASHBOARD_URL="http://127.0.0.1:9"
export PATH="$SCRATCH/bin:$PATH"

cat > "$SCRATCH/bin/claude" <<'PY'
#!/usr/bin/env python3
import json, os, sys, time
with open(os.environ["TASK_PLAN_AGENT_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"agent": os.path.basename(__file__), "cwd": os.getcwd(), "argv": sys.argv[1:]}) + "\n")
time.sleep(300)
PY
cp "$SCRATCH/bin/claude" "$SCRATCH/bin/codex"

cat > "$SCRATCH/bin/curl" <<'SH'
#!/usr/bin/env bash
printf 'curl %s\n' "$*" >> "$TASK_PLAN_SIDE_EFFECT_LOG"
SH

cat > "$SCRATCH/bin/hermes" <<'SH'
#!/usr/bin/env bash
printf 'hermes %s\n' "$*" >> "$TASK_PLAN_SIDE_EFFECT_LOG"
SH
chmod +x "$TARGET_BIN" "$SCRATCH/bin/claude" "$SCRATCH/bin/codex" \
  "$SCRATCH/bin/curl" "$SCRATCH/bin/hermes"

python3 - "$HERMES_KANBAN_DB" "$SCRATCH/repo-project" "$SCRATCH/astra-project" <<'PY'
import sqlite3, sys
db, repo, astra = sys.argv[1:]
c = sqlite3.connect(db)
c.executescript("""
CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT, slug TEXT, repo_path TEXT);
CREATE TABLE deals (id TEXT PRIMARY KEY, title TEXT, project_id TEXT);
CREATE TABLE tasks (id TEXT PRIMARY KEY, title TEXT, body TEXT, project_id TEXT, deal_id TEXT);
""")
c.executemany("INSERT INTO projects VALUES (?,?,?,?)", [
    ("p_repo", "Repo Project", "repo-project", repo),
    ("p_astra", "Astra Project", "astra-project", astra),
    ("p_fallback", "Fallback Project", "fallback-project", None),
    ("p_missing", "Missing Project", "missing-project", None),
])
c.execute("INSERT INTO deals VALUES (?,?,?)", ("d1", "Signed deal", "p_repo"))
body = "Context line\n\n## Acceptance\n- exact task id in brief\n- detached session lives"
c.executemany("INSERT INTO tasks VALUES (?,?,?,?,?)", [
    ("t_repo", "Plan repo task", body, "p_repo", "d1"),
    ("t_astra", "Plan with Astra", body, "p_astra", None),
    ("t_fallback", "Plan fallback task", body, "p_fallback", None),
    ("t_missing", "Refuse missing task", body, "p_missing", None),
])
c.commit()
PY

if [ "${TASK_PLAN_REFUSAL_CANARY:-0}" = 1 ]; then
  mkdir -p "$HOME/dev/missing-project"
fi
set +e
missing_out="$($TARGET_BIN t_missing --planner fable --json 2>&1)"
missing_rc=$?
set -e
[ "$missing_rc" -ne 0 ] || fail "missing folder was accepted (red canary reached this assertion)"
case "$missing_out" in
  *"Populate projects.repo_path"*) ;;
  *) fail "missing-folder error is not actionable: $missing_out" ;;
esac

repo_json="$($TARGET_BIN t_repo --planner fable --json)"
fallback_json="$($TARGET_BIN t_fallback --planner opus1m --json)"
sol_json="$($TARGET_BIN t_repo --planner sol --json)"
astra_json="$($TARGET_BIN t_astra --planner astra --json)"

for planner in oplan kimiplan; do
  if "$TARGET_BIN" t_repo --planner "$planner" --json 2>/dev/null; then
    fail "launched retired planner $planner"
  fi
done

python3 - "$repo_json" "$fallback_json" "$sol_json" "$astra_json" "$SCRATCH/repo-project" "$HOME/dev/fallback-project" "$SCRATCH/astra-project" <<'PY'
import json, os, sys
repo, fallback, sol, astra = map(json.loads, sys.argv[1:5])
repo_dir, fallback_dir, astra_dir = map(os.path.realpath, sys.argv[5:8])
assert repo == {"session": "claude-repo-project-planning", "attach_hint": "cs 1",
                "folder": repo_dir, "planner": "fable"}, repo
assert fallback["session"] == "claude-fallback-project-planning", fallback
assert fallback["folder"] == fallback_dir, fallback
assert fallback["planner"] == "opus1m", fallback
assert sol["session"] == "codex-repo-project-planning", sol
# m29 requires the same wire ID in the reply. The actual skill is verified below.
assert sol["planner"] == "sol", sol
assert sol["attach_hint"] == "g ls 1", sol
assert astra["session"] == "codex-astra-project-planning", astra
assert astra["folder"] == astra_dir, astra
assert astra["planner"] == "astra", astra
assert astra["attach_hint"] == "g ls 1", astra
PY

for session in claude-repo-project-planning claude-fallback-project-planning codex-repo-project-planning codex-astra-project-planning; do
  tmux has-session -t "=$session" 2>/dev/null || fail "$session is not alive"
  attached="$(tmux display-message -p -t "=$session:" '#{session_attached}')"
  [ "$attached" = 0 ] || fail "$session is attached"
done

repo_cwd="$(tmux display-message -p -t '=claude-repo-project-planning:' '#{pane_current_path}')"
fallback_cwd="$(tmux display-message -p -t '=claude-fallback-project-planning:' '#{pane_current_path}')"
astra_cwd="$(tmux display-message -p -t '=codex-astra-project-planning:' '#{pane_current_path}')"
repo_expected="$(cd "$SCRATCH/repo-project" && pwd -P)"
fallback_expected="$(cd "$HOME/dev/fallback-project" && pwd -P)"
astra_expected="$(cd "$SCRATCH/astra-project" && pwd -P)"
[ "$repo_cwd" = "$repo_expected" ] || fail "repo_path cwd mismatch: $repo_cwd"
[ "$fallback_cwd" = "$fallback_expected" ] || fail "fallback cwd mismatch: $fallback_cwd"
[ "$astra_cwd" = "$astra_expected" ] || fail "astra repo_path cwd mismatch: $astra_cwd"

for _ in 1 2 3 4 5 6 7 8 9 10; do
  [ "$(wc -l < "$TASK_PLAN_AGENT_LOG" 2>/dev/null || true)" -ge 4 ] && break
  sleep 0.1
done
python3 - "$TASK_PLAN_AGENT_LOG" "$SCRATCH/repo-project" "$HOME/dev/fallback-project" <<'PY'
import json, os, sys
rows = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8")]
assert len(rows) == 4, rows
by = {(r["agent"], os.path.basename(r["cwd"])): r for r in rows}
fable = by[("claude", "repo-project")]
assert any("/fableplan" in a and "Task ID: t_repo" in a for a in fable["argv"]), fable
opus = by[("claude", "fallback-project")]
assert "--model" in opus["argv"] and "opus[1m]" in opus["argv"], opus
assert "--permission-mode" in opus["argv"] and "plan" in opus["argv"], opus
assert any("Task ID: t_fallback" in a for a in opus["argv"]), opus
sol = by[("codex", "repo-project")]
assert any(a.startswith("$orchestratormaxxing:astraplan") and "Task ID: t_repo" in a for a in sol["argv"]), sol
astra = by[("codex", "astra-project")]
assert any(a.startswith("$orchestratormaxxing:astraplan") and "Task ID: t_astra" in a for a in astra["argv"]), astra
PY

grep -q 'hermes kanban comment t_repo' "$TASK_PLAN_SIDE_EFFECT_LOG" \
  || fail "kanban comment was not emitted"
grep -q '/api/tasks/t_repo/session' "$TASK_PLAN_SIDE_EFFECT_LOG" \
  || fail "task/session hard link was not requested"
grep -q 'hermes kanban comment t_astra' "$TASK_PLAN_SIDE_EFFECT_LOG" \
  || fail "astra kanban comment was not emitted"
grep -q '/api/tasks/t_astra/session' "$TASK_PLAN_SIDE_EFFECT_LOG" \
  || fail "astra task/session hard link was not requested"

printf 'task-plan: real tmux + folder resolution + planners verified\n'
