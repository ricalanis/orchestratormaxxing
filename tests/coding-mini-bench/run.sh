#!/usr/bin/env bash
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
output=$("$repo/bin/coding-mini-bench" selftest)
printf '%s\n' "$output"
rg -qx 'malformed-diff: ok' <<< "$output"
rg -qx 'context-starts-with-index: ok' <<< "$output"
rg -qx 'no-prose-smuggling: ok' <<< "$output"
rg -qx 'crlf-normalized: ok' <<< "$output"
