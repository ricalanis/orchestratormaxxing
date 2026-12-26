#!/usr/bin/env bash
# tests/ugly-inputs/run.sh — the ugly-input contract.
#
# Deterministic: no model call, no network (loopback fixtures only), seeded.
# Exit 0 when every check passes, 1 otherwise.
#
#   U1  the generator is deterministic: two runs with one seed are byte-identical,
#       equal to the committed corpus, and a different seed differs
#   U2  the corpus has the shape the contract asks for (surfaces, cases, kinds,
#       shared format, an appended-while-read case per store-writing tool)
#   U3  every case passes all five oracle checks against this checkout, apart
#       from the cases listed in open-defects.json, each of which names a handoff
#   U4  the oracle itself can fail: a tool that raises, exits out of range,
#       prints NaN, tears its store or hangs is caught, one check each
#
# UGLY_REPO=<checkout> runs U3 against another checkout (how the baseline at
# `main` was measured). UGLY_STRICT=1 ignores open-defects.json.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="${UGLY_REPO:-$(cd "$HERE/../.." && pwd)}"
fail=0
ok()  { printf 'ok   %s\n' "$1"; }
bad() { printf 'FAIL %s\n' "$1"; fail=1; }

if python3 "$HERE/gen.py" --check; then ok "U1 generator is deterministic and matches the committed corpus"
else bad "U1 generator is deterministic and matches the committed corpus"; fi

if python3 "$HERE/shape.py"; then ok "U2 corpus shape"
else bad "U2 corpus shape"; fi

# Bash 3.2 treats an empty array as unset under nounset.
set -- --repo "$REPO"
[ "${UGLY_STRICT:-0}" = 1 ] && set -- "$@" --strict
[ -n "${UGLY_JSON:-}" ] && set -- "$@" --json "$UGLY_JSON"
if python3 "$HERE/runner.py" "$@"; then
  ok "U3 every case passes the five oracle checks"
else bad "U3 every case passes the five oracle checks"; fi

if python3 "$HERE/selftest.py"; then ok "U4 the oracle catches each kind of failure"
else bad "U4 the oracle catches each kind of failure"; fi

[ "$fail" = 0 ] && echo "ugly-inputs: PASS" || echo "ugly-inputs: FAIL"
exit "$fail"
