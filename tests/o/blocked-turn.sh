# The fake stays blocked for the lifetime of this test, even after a broken
# worker close. If the harness kills the test itself, the fake can exit too.
export O_FIXTURE_OWNER_PID="$$"

blocked_turn_pid() {
  local file="$OPENCODE_ARGS_LOG.blocked" pid i
  for ((i=0; i<50; i++)); do
    if [[ -s "$file" ]]; then
      pid="$(cat "$file")"
      if [[ "$pid" =~ ^[1-9][0-9]*$ ]] && kill -0 "$pid" 2>/dev/null; then
        printf '%s\n' "$pid"
        return 0
      fi
    fi
    sleep 0.1
  done
  return 1
}

assert_turn_stopped() {
  local pid="$1" i
  for ((i=0; i<20; i++)); do
    kill -0 "$pid" 2>/dev/null || return 0
    sleep 0.1
  done
  fail "close left the blocked turn running (pid $pid)"
}
