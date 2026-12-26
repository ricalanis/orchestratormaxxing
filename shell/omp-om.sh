# orchestratormaxxing — `om` oh-my-pi (omp) tmux session helper (SOURCE this file, don't run it).
# Source of truth: <repo>/shell/omp-om.sh; `./install.sh` deploys a copy to
# ~/.config/orchestratormaxxing/omp-om.sh and sources it from bash/zsh startup files.
#
# `om` is the omp sibling of `c` (Claude), `g` (Codex) and `o` (OpenCode):
#   om [name]                         new interactive omp TUI in tmux (session omp-<name>)
#   om [name] -A|--attach             attach/switch to exact omp-<name> (create if missing)
#   om [name] --detach                create it and print its name without attaching
#   om [name] --headless --prompt P   detached `omp -p --mode json`, output in /tmp
#   om --prompt P                     one-shot `omp -p`, no tmux
#   om ls [number|name]               list or attach to omp-* sessions
#   om [name] -R role -F task         register role/feature with the dashboard (when configured)
#   om [name] -W shared|worktree|container  (-wt · -c this machine · -hc the GPU box)
#   om-ubuntu … / ompi-ubuntu …       the same launcher on the GPU box over Tailscale SSH
#
# Unknown flags go to omp unchanged, so routing uses omp's own roles, which
# `omp-setup` derives from the harness matrix: `om --model @reasoning`,
# `@bounded-code`, `@long-horizon`, `@long-context`, `@volume`.
# omp's `--profile` is ITS isolated-config profile and is passed through.
# `-c` is the harness container alias (as in c/g/o); omp's continue is `--continue`/`-r`.
# Sessions run with `--approval-mode yolo` (the `c --dangerously-skip-permissions` /
# `o --auto` equivalent) unless you pass your own --approval-mode/--auto-approve/--yolo.

_om_tmux_target() {
  # Leading '=' prevents tmux prefix matching (`omp-app` must not match `omp-app-2`).
  printf '=%s' "$1"
}

_om_slug() {
  local slug
  slug="$(printf '%s' "$1" | tr -cs '[:alnum:]_-' '-' | sed -E 's/-+/-/g; s/^-//; s/-$//')"
  printf '%s\n' "${slug:-session}"
}

_om_has_session() {
  tmux has-session -t "$(_om_tmux_target "$1")" 2>/dev/null
}

_om_list_sessions() {
  local target="${1:-}"
  local sessions=()
  local _s
  while IFS= read -r _s; do
    [[ -n "$_s" ]] && sessions+=("$_s")
  done < <(tmux list-sessions -F '#{session_name}' 2>/dev/null | grep '^omp-' | sort)

  if [[ ${#sessions[@]} -eq 0 ]]; then
    echo "No active omp-* tmux sessions."
    return 1
  fi

  if [[ -n "$target" ]]; then
    local sess=""
    if [[ "$target" =~ ^[0-9]+$ ]]; then
      local _i=1
      for _s in "${sessions[@]}"; do
        [[ "$_i" == "$target" ]] && { sess="$_s"; break; }
        _i=$((_i + 1))
      done
      if [[ -z "$sess" ]]; then
        echo "No session #$target (valid: 1-${#sessions[@]}). Run 'om ls'."
        return 1
      fi
    else
      local want="$target"
      [[ "$want" != omp-* ]] && want="omp-$want"
      if _om_has_session "$want"; then
        sess="$want"
      else
        echo "No session named '$target' (tried '$want'). Run 'om ls'."
        return 1
      fi
    fi

    if [[ -n "${TMUX:-}" ]]; then
      echo "→ Switching to $sess"
      tmux switch-client -t "$(_om_tmux_target "$sess")"
    else
      echo "→ Attaching to $sess"
      tmux attach-session -t "$(_om_tmux_target "$sess")"
    fi
    return $?
  fi

  echo "Active omp sessions:"
  local i=1 att cwd st
  for _s in "${sessions[@]}"; do
    # ':' is load-bearing: display-message wants a *pane* target; a bare '=session'
    # resolves to nothing and tmux still exits 0 (every row would read detached).
    att="$(tmux display-message -p -t "$(_om_tmux_target "$_s"):" '#{session_attached}' 2>/dev/null)"
    cwd="$(tmux display-message -p -t "$(_om_tmux_target "$_s"):" '#{pane_current_path}' 2>/dev/null)"
    if [[ -z "$att" || "$att" == "0" ]]; then st="detached"; else st="attached"; fi
    printf '  %2d) %-28s [%s]  %s\n' "$i" "$_s" "$st" "${cwd:-?}"
    i=$((i + 1))
  done
  echo
  echo "Attach: om ls <number|name>"
}

_om_next_session() {
  if ! _om_has_session "$1"; then printf '%s\n' "$1"; return; fi
  local n=2
  while _om_has_session "${1}-${n}"; do n=$((n + 1)); done
  printf '%s-%s\n' "$1" "$n"
}

# Fleet identity reader — identical copy in claude-c.sh / codex-g.sh / opencode-o.sh /
# omp-om.sh so each installed file stays self-contained. Prints one ORCHESTRATORMAXXING_*
# value from fleet.env WITHOUT sourcing it (no expansion; last assignment wins;
# missing file/key prints nothing == not configured). Always returns 0.
_orchestratormaxxing_fleet_env() {
  local key="$1" file="${ORCHESTRATORMAXXING_FLEET_ENV:-$HOME/.config/orchestratormaxxing/fleet.env}"
  local line value="" re='^ORCHESTRATORMAXXING_[A-Z_]+='
  [[ -f "$file" && -r "$file" ]] || return 0
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line#export }"
    [[ "$line" =~ $re ]] || continue
    [[ "${line%%=*}" == "$key" ]] || continue
    value="${line#*=}"
    if [[ "$value" == \"*\" && ${#value} -ge 2 ]]; then
      value="${value#\"}"; value="${value%\"}"
    fi
  done < "$file"
  printf '%s' "$value"
}

_om_register_role() {
  local session="$1" role="$2" feature="$3"
  [[ -z "$role" && -z "$feature" ]] && return 0
  local url="${ORCH_DASHBOARD_URL:-${ORCHESTRATORMAXXING_DASHBOARD_URL:-$(_orchestratormaxxing_fleet_env ORCHESTRATORMAXXING_DASHBOARD_URL)}}"
  [[ -n "$url" ]] || return 0
  local token="" payload link_payload
  if [[ -n "${HERMES_DASHBOARD_TOKEN+x}" ]]; then
    token="$HERMES_DASHBOARD_TOKEN"
  elif [[ -f "$HOME/.config/orchestratormaxxing/dashboard-token" ]]; then
    token="$(<"$HOME/.config/orchestratormaxxing/dashboard-token")"
  fi
  payload="$(python3 - "$session" "$role" "$feature" <<'PY'
import json, sys
print(json.dumps({"session_key": sys.argv[1], "role": sys.argv[2], "feature": sys.argv[3]}))
PY
)"
  local curl_args=(-fsS -m 2 -X POST "$url/api/session-meta" -H 'Content-Type: application/json')
  [[ -z "$token" ]] || curl_args+=(-H "Authorization: Bearer $token")
  curl "${curl_args[@]}" --data-binary "$payload" >/dev/null 2>&1 || true
  if [[ -n "$feature" ]]; then
    link_payload="$(python3 - "$session" <<'PY'
import json, sys
print(json.dumps({"session_id": sys.argv[1]}))
PY
)"
    curl_args=(-fsS -m 2 -X PATCH "$url/api/tasks/$feature/session" -H 'Content-Type: application/json')
    [[ -z "$token" ]] || curl_args+=(-H "Authorization: Bearer $token")
    curl "${curl_args[@]}" --data-binary "$link_payload" >/dev/null 2>&1 || true
  fi
}

# zsh expands an existing alias while parsing `om()`, which turns the function
# declaration into a syntax error. The harness intentionally owns this command.
unalias om 2>/dev/null || true

om() {
  case "${1:-}" in
    ls|list|-l|--list)
      shift
      _om_list_sessions "$@"
      return $?
      ;;
  esac

  local name=""
  if [[ -n "${1:-}" && "${1:-}" != -* ]]; then
    name="$1"
    shift
  fi

  local headless=0 attach=0 detach=0 prompt_text="" role="" feature="" workspace="shared" container_host="local"
  local has_approval=0
  # Warp otherwise replaces OSC titles with its cwd/process-derived title.
  export WARP_DISABLE_AUTO_TITLE=true
  local omp_args=()
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --headless) headless=1; shift ;;
      --prompt)
        [[ $# -ge 2 ]] || { echo "om: --prompt requires text" >&2; return 2; }
        prompt_text="$2"; shift 2 ;;
      -A|--attach) attach=1; shift ;;
      -N|--new) attach=0; shift ;;
      --detach) detach=1; shift ;;
      -R|--role)
        [[ $# -ge 2 ]] || { echo "om: --role requires a value" >&2; return 2; }
        role="$2"; shift 2 ;;
      -F|--feature)
        [[ $# -ge 2 ]] || { echo "om: --feature requires a value" >&2; return 2; }
        feature="$2"; shift 2 ;;
      -W|--workspace)
        [[ $# -ge 2 ]] || { echo "om: --workspace requires shared|worktree|container" >&2; return 2; }
        workspace="$2"; shift 2 ;;
      -wt|--wt|--worktree) workspace="worktree"; shift ;;
      -c|--container)      workspace="container"; container_host="local"; shift ;;
      -hc|--hosted-container) workspace="container"; container_host="hosted"; shift ;;
      --approval-mode|--approval-mode=*|--auto-approve|--yolo)
        has_approval=1; omp_args+=("$1"); shift ;;
      --)
        shift
        while [[ $# -gt 0 ]]; do omp_args+=("$1"); shift; done
        ;;
      *) omp_args+=("$1"); shift ;;
    esac
  done
  if [[ "$attach" == "1" && "$detach" == "1" ]]; then
    echo "om: --attach and --detach are mutually exclusive" >&2
    return 2
  fi
  case "$workspace" in
    shared|worktree|container) ;;
    *) echo "om: --workspace must be shared|worktree|container (got '$workspace')" >&2; return 2 ;;
  esac
  [[ "$has_approval" == "1" ]] || omp_args=(--approval-mode yolo ${omp_args[@]+"${omp_args[@]}"})

  [[ -n "$name" ]] || name="$(basename "$(pwd)")"
  name="$(_om_slug "$name")"
  local base="omp-$name"
  [[ -n "$role" ]] && base="omp-$name-$role"

  # Workspace mode (-W): shared = $PWD; worktree = an isolated worktree from
  # bin/task-workspace; container = the launch wrapped in `coder-ws ssh -t <slug> --`
  # so omp runs inside the Coder workspace at the same absolute path. Resolved
  # before any tmux session exists.
  local launch_dir="$PWD" container_slug="" container_path=""
  if [[ "$workspace" != "shared" ]]; then
    if [[ "$headless" == "1" || -n "$prompt_text" ]]; then
      echo "om: -W $workspace applies to interactive sessions only" >&2
      return 2
    fi
    if [[ "$workspace" == "worktree" ]]; then
      launch_dir="$(command task-workspace resolve --mode worktree --project "$PWD" \
        --branch "task/${feature:-$name}")" || {
        echo "om: task-workspace could not resolve a worktree for $PWD" >&2
        return 1
      }
      base="$base-wt"
    else
      command -v coder-ws >/dev/null 2>&1 || {
        echo "om: coder-ws is not installed (run install-fleet.sh); -W container needs it" >&2
        return 2
      }
      container_slug="$(basename "$PWD")"
      local ws_host="ubuntu" ensure_args=()
      [[ "$container_host" == "local" && "$(uname -s 2>/dev/null)" == "Darwin" ]] && ws_host="mac"
      if [[ "$ws_host" == "mac" ]]; then
        container_slug="$container_slug-mac"
        ensure_args=(--host mac --project "$PWD")
        [[ -f "$HOME/.config/orchestratormaxxing/coder/mac-params.yaml" ]] \
          && ensure_args+=(--parameter-file "$HOME/.config/orchestratormaxxing/coder/mac-params.yaml")
      elif [[ "$(uname -s 2>/dev/null)" == "Darwin" ]]; then
        ensure_args=(--project-dev-relative "$(basename "$PWD")")
      else
        ensure_args=(--project "$PWD")
      fi
      container_path="$(command coder-ws ensure "$container_slug" "${ensure_args[@]}")" || {
        echo "om: Coder workspace '$container_slug' is not ready — run: coder-ws status" >&2
        return 2
      }
      [[ -n "$container_path" ]] || container_path="$PWD"
      base="$base-ws"
    fi
  fi
  # printf '%q ' with ZERO args prints '' — an empty positional for the inner CLI.
  _om_quote_args() { (( $# )) && printf '%q ' "$@"; true; }

  local env_args=(env "PATH=$PATH")
  [[ -z "${WARP_TERMINAL_SESSION_UUID:-}" ]] || env_args+=("WARP_TERMINAL_SESSION_UUID=$WARP_TERMINAL_SESSION_UUID")
  [[ -z "${WARP_IS_LOCAL_SHELL_SESSION:-}" ]] || env_args+=("WARP_IS_LOCAL_SHELL_SESSION=$WARP_IS_LOCAL_SHELL_SESSION")
  [[ -z "${WARP_CLIENT_VERSION:-}" ]] || env_args+=("WARP_CLIENT_VERSION=$WARP_CLIENT_VERSION")
  env_args+=("WARP_DISABLE_AUTO_TITLE=$WARP_DISABLE_AUTO_TITLE")
  local omp_bin
  omp_bin="$(command -v omp 2>/dev/null)" || {
    echo "om: omp is not installed or not on PATH (run: omp-setup install --confirm)" >&2
    return 127
  }

  if [[ -n "$prompt_text" && "$headless" == "0" ]]; then
    command "$omp_bin" -p "${omp_args[@]}" "$prompt_text"
    return $?
  fi

  if [[ "$headless" == "1" ]]; then
    if [[ -z "$prompt_text" ]]; then
      echo "om: --headless requires --prompt <text>" >&2
      return 2
    fi
    local sess outfile
    if [[ "$attach" == "1" ]] && _om_has_session "$base"; then
      echo "→ Session $base already exists. Use 'om ls $base' to view."
      return 0
    fi
    sess="$(_om_next_session "$base")"
    outfile="/tmp/${sess}-output.jsonl"
    echo "→ Creating headless omp session: $sess (output → $outfile)"
    tmux new-session -d -s "$sess" -c "$PWD" \
      sh -c 'out="$1"; shift; exec "$@" >"$out" 2>&1' sh "$outfile" \
      "${env_args[@]}" "$omp_bin" -p --mode json "${omp_args[@]}" "$prompt_text"
    _om_register_role "$sess" "$role" "$feature"
    return 0
  fi

  if [[ -n "${TMUX:-}" && "$detach" == "0" ]]; then
    if [[ -n "$container_slug" ]]; then
      command coder-ws ssh -t "$container_slug" -- bash -lc \
        "cd $(printf '%q' "$container_path") && exec omp $(_om_quote_args ${omp_args[@]+"${omp_args[@]}"})"
      return $?
    fi
    ( cd "$launch_dir" && command "$omp_bin" "${omp_args[@]}" )
    return $?
  fi

  local sess
  if [[ "$attach" == "1" ]] && _om_has_session "$base"; then
    echo "→ Attaching to existing session: $base"
    tmux attach-session -t "$(_om_tmux_target "$base")"
    return $?
  fi

  sess="$(_om_next_session "$base")"
  if [[ "$detach" == "1" ]]; then
    echo "→ Creating new omp session: $sess" >&2
  else
    echo "→ Creating new omp session: $sess"
  fi
  local launch_cmd=("$omp_bin" "${omp_args[@]}")
  if [[ -n "$container_slug" ]]; then
    launch_cmd=(coder-ws ssh -t "$container_slug" -- bash -lc \
      "cd $(printf '%q' "$container_path") && exec omp $(_om_quote_args ${omp_args[@]+"${omp_args[@]}"})")
  fi
  if ! tmux new-session -d -s "$sess" -c "$launch_dir" \
    "${env_args[@]}" "${launch_cmd[@]}"; then
    echo "om: failed to create tmux session '$sess'" >&2
    return 1
  fi
  local pane
  pane="$(tmux display-message -p -t "$(_om_tmux_target "$sess"):" '#{pane_id}' 2>/dev/null)"
  command agent-tab-status idle "$pane" 2>/dev/null || true
  _om_register_role "$sess" "$role" "$feature"
  if [[ "$detach" == "1" ]]; then
    printf '%s\n' "$sess"
    return 0
  fi
  tmux attach-session -t "$(_om_tmux_target "$sess")"
}

# Run the same launcher on Ubuntu, mapping the current directory below local
# ~/Dev to the closest corresponding directory below Ubuntu's ~/dev.
# `ompi-ubuntu` is the operator's requested name; `om-ubuntu` keeps the
# c-ubuntu/g-ubuntu/o-ubuntu convention. Both are the same function.
unalias om-ubuntu 2>/dev/null || true
unalias ompi-ubuntu 2>/dev/null || true
om-ubuntu() {
  command -v gpu-agent >/dev/null 2>&1 || { echo "fleet not configured (gpu-agent missing)" >&2; return 1; }
  command gpu-agent --map-dev-cwd om "$@"
}
ompi-ubuntu() { om-ubuntu "$@"; }
