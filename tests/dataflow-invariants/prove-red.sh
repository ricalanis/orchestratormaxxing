#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# Proof that every check in this contract can fail.
#
# A check that has never been seen red proves nothing. Each check here landed
# in the same commit as the fix for the defect it catches, so the commit just
# before it is a tree that still has the defect. For every check this script:
#
#   1. finds the commit that added the check file,
#   2. exports that commit's PARENT, the whole tree, into a throwaway
#      directory (the orchestrator imports packages from the repository root),
#   3. runs today's check against that export through run.sh (DFI_ROOT),
#   4. requires a failure with exit 1 and a "BROKEN" line. A check that passes,
#      times out or crashes there is reported as NOT PROVEN.
#
# Exit 0 only if every check was proven red. Exit 3 if this is not a git
# checkout with history (the proof cannot be measured, which is not a failure
# of the checks). No network, no model call; nothing outside $TMPDIR is written.
#
#   prove-red.sh             every check
#   prove-red.sh I03 I08     only these
# ─────────────────────────────────────────────────────────────────────────────
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(git -C "$HERE" rev-parse --show-toplevel 2>/dev/null)" || {
  printf 'prove-red: not a git checkout — cannot find the pre-fix trees\n' >&2; exit 3; }

WORK="$(mktemp -d "${TMPDIR:-/tmp}/dfi-red.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

want=" $(printf '%s ' "$@" | tr A-Z a-z)"
proven=0; unproven=0; missing=""
for f in "$HERE"/checks/i[0-9]*.py; do
  name="$(basename "$f" .py)"; id="${name%%_*}"
  [ "$#" -gt 0 ] && case "$want" in *" $id "*) ;; *) continue ;; esac
  rel="tests/dataflow-invariants/checks/$name.py"
  added="$(git -C "$REPO" log --diff-filter=A --format=%H -- "$rel" | tail -1)"
  if [ -z "$added" ] || ! parent="$(git -C "$REPO" rev-parse --verify -q "$added^")"; then
    printf 'prove-red: no history for %s — cannot measure\n' "$rel" >&2; exit 3
  fi
  tree="$WORK/$id"
  mkdir -p "$tree"
  git -C "$REPO" archive "$parent" | tar -x -C "$tree"
  out="$(DFI_ROOT="$tree" "$HERE/run.sh" --only "$id" 2>&1)"; rc=$?
  upper="$(printf '%s' "$id" | tr a-z A-Z)"
  printf '── %s against %s (the commit before %s)\n' "$upper" "$(git -C "$REPO" rev-parse --short "$parent")" \
    "$(git -C "$REPO" log -1 --format='%h %s' "$added")"
  printf '%s\n' "$out" | sed -e "s#$tree#<pre-fix tree>#g" -e 's/^/   /'
  # here-string, not a pipe: `producer | grep -q` under pipefail can report a match as a failure
  if [ "$rc" -eq 1 ] && grep -q "$upper BROKEN" <<<"$out"; then
    proven=$((proven+1)); printf '   => RED as required (exit 1)\n\n'
  else
    unproven=$((unproven+1)); missing="$missing $upper"
    printf '   => NOT PROVEN (exit %s): the check did not report the defect on the pre-fix tree\n\n' "$rc"
  fi
  rm -rf "$tree"
done

total=$((proven+unproven))
[ "$total" -eq 0 ] && { printf 'prove-red: no check matched\n' >&2; exit 2; }
if [ "$unproven" -eq 0 ]; then
  printf 'prove-red: %s/%s checks fail on the tree that still has their defect\n' "$proven" "$total"
  exit 0
fi
printf 'prove-red: %s of %s checks NOT proven red:%s\n' "$unproven" "$total" "$missing" >&2
exit 1
