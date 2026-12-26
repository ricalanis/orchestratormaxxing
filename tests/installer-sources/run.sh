#!/usr/bin/env bash
# Contract: every repository file an installer reads is in the tree that
# installer ships in (tests/installer-sources/check.py).
#
# First the check is shown to discriminate on small fixture repositories (cases
# where it must fire and cases where it must stay silent; fixtures use the git
# index only, nothing is committed). Then it runs on this repository.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
CORE_EXPORT="${CORE_EXPORT:-$ROOT/bin/core-export}"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
fail() { echo "installer-sources contract: FAIL: $*" >&2; exit 1; }
repo() {
  rm -rf "$TMP/r"; mkdir -p "$TMP/r/deploy" "$TMP/r/bin" "$TMP/r/tests/installer-sources"
  GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null git -C "$TMP/r" init -q
}
judge() {
  set +e
  OUT="$(python3 "$HERE/check.py" --repo "$TMP/r" --core-export "$CORE_EXPORT" 2>&1)"; RC=$?
  set -e
}
stage() { git -C "$TMP/r" add "$@" 2>/dev/null || true; }
# The verifier reports the last line of stderr, so the two streams are also read apart.
streams() {
  set +e
  STDOUT="$(python3 "$HERE/check.py" --repo "$TMP/r" --core-export "$CORE_EXPORT" 2>/dev/null)"
  LAST_ERR="$(python3 "$HERE/check.py" --repo "$TMP/r" --core-export "$CORE_EXPORT" 2>&1 >/dev/null | tail -1)"
  set -e
}

# C1 fires: the source is on disk and an ignore rule keeps it out of the tree.
repo; echo '*.lock' > "$TMP/r/.gitignore"; echo pin > "$TMP/r/deploy/a.lock"
echo 'cp "$REPO_DIR/deploy/a.lock" "$CFG_DIR/a.lock"' > "$TMP/r/install.sh"
stage .gitignore install.sh deploy/a.lock; judge
[ "$RC" = 1 ] || fail "C1 an ignored source on disk must be red (rc $RC): $OUT"
case "$OUT" in *'install.sh:1 reads deploy/a.lock'*'.gitignore:1:*.lock ignores it'*) ;; *) fail "C1 message: $OUT" ;; esac
streams
case "$STDOUT" in *'install.sh:1 reads deploy/a.lock'*'installer-sources: 1 finding(s)'*) ;; *) fail "C1 stdout: $STDOUT" ;; esac
case "$LAST_ERR" in 'install.sh:1 reads deploy/a.lock'*) ;; *) fail "C1 the last stderr line must be the finding: $LAST_ERR" ;; esac
# C2 silent: the same tree with the rule fixed.
printf '*.lock\n!deploy/**/*.lock\n' > "$TMP/r/.gitignore"; stage .gitignore deploy/a.lock; judge
[ "$RC" = 0 ] || fail "C2 the same tree with the rule fixed must be clean: $OUT"
case "$OUT" in *'installer-sources: ok'*) ;; *) fail "C2 a clean tree must say ok: $OUT" ;; esac

# C3 silent: a comment, a tested source, a redirect target, a variable, a glob, a variable inside a file name.
repo; echo x > "$TMP/r/bin/t"; echo u > "$TMP/r/deploy/unit-linux.plist"
cat > "$TMP/r/install.sh" <<'SH'
# cp "$REPO_DIR/bin/only-in-a-comment" x
[ -f "$REPO_DIR/deploy/optional.plist" ] && cp "$REPO_DIR/deploy/optional.plist" x
printf 'K=%s\n' "$K" > "$REPO_DIR/.env"
for t in $TOOLS; do cp "$REPO_DIR/bin/$t" x; done
cp "$REPO_DIR"/bin/* x
cp "$REPO_DIR/bin/t" x
cp "$REPO_DIR/deploy/unit-$OS.plist" x
SH
stage install.sh bin/t deploy/unit-linux.plist; judge
[ "$RC" = 0 ] || fail "C3 comment, tested source, redirect target, variable and glob must stay silent: $OUT"

# C4 silent: an edit that is not staged. C5 fires: the installer staged without its new file.
echo 'cp "$REPO_DIR/bin/new" x' >> "$TMP/r/install.sh"; echo y > "$TMP/r/bin/new"; judge
[ "$RC" = 0 ] || fail "C4 an edit that is not staged must stay silent: $OUT"
stage install.sh; judge
[ "$RC" = 1 ] || fail "C5 staging the installer without the new file must be red: $OUT"
case "$OUT" in *'ignores it'*) fail "C5 a file no rule ignores is described as ignored: $OUT" ;; esac
# C5b fires: a variable name under a directory the tree lacks. Two findings: stdout has both, stderr the first.
echo 'cp "$REPO_DIR/nodir/$t" x' >> "$TMP/r/install.sh"; stage install.sh; judge; streams
[ "$RC" = 1 ] || fail "C5b a variable under a missing directory must be red: $OUT"
case "$STDOUT" in *'reads bin/new, which is not committed'*'reads nodir, which is not committed'*'installer-sources: 2 finding(s)'*) ;;
  *) fail "C5b stdout: $STDOUT" ;; esac
case "$LAST_ERR" in 'installer-sources: 2 findings, the first: install.sh:8 reads bin/new'*) ;;
  *) fail "C5b the last stderr line must give the count and the first finding: $LAST_ERR" ;; esac

# C6 silent: the private installer may read a private file.
repo; printf 'include install.sh\ninclude bin\nexclude bin/private\n' > "$TMP/r/deploy/graduation.manifest"
echo x > "$TMP/r/bin/private"; echo 'cp "$REPO_DIR/bin/private" x' > "$TMP/r/install-fleet.sh"
echo 'cp "$REPO_DIR/bin/core" x' > "$TMP/r/install.sh"; echo x > "$TMP/r/bin/core"
stage -A; judge
[ "$RC" = 0 ] || fail "C6 the private installer may read a private file: $OUT"
# C7 fires: the public installer reads a file the public tree excludes.
cat "$TMP/r/install-fleet.sh" >> "$TMP/r/install.sh"; stage -A; judge
[ "$RC" = 1 ] || fail "C7 the public installer reading an excluded file must be red: $OUT"
case "$OUT" in *'install.sh:2 reads bin/private, which the public tree does not ship'*) ;; *) fail "C7 message: $OUT" ;; esac

# C8 silent: the same gap listed as known, with a reason. It is printed, not failed.
echo 'install.sh:bin/private waiting for the manifest owner' > "$TMP/r/tests/installer-sources/known-gaps.txt"
stage -A; judge
[ "$RC" = 0 ] || fail "C8 a known gap with a reason must not fail: $OUT"
case "$OUT" in *'1 known gap(s), not failing: install.sh:bin/private'*) ;; *) fail "C8 message: $OUT" ;; esac
# C9 fires: a known-gap line with no reason, and a line that no longer matches a gap.
echo 'install.sh:bin/private' > "$TMP/r/tests/installer-sources/known-gaps.txt"; judge
[ "$RC" = 1 ] || fail "C9 a known gap without a reason must be red: $OUT"
case "$OUT" in *'known-gaps.txt:1: want `<installer>:<path> <reason>`'*) ;; *) fail "C9 message for a line with no reason: $OUT" ;; esac
printf 'install.sh:bin/private waiting\ninstall.sh:bin/gone waiting\n' > "$TMP/r/tests/installer-sources/known-gaps.txt"; judge
[ "$RC" = 1 ] || fail "C9 a stale known-gap line must be red: $OUT"
case "$OUT" in *'known-gaps.txt:2: install.sh no longer reads a missing bin/gone. Delete the line.'*) ;; *) fail "C9 message: $OUT" ;; esac
rm "$TMP/r/tests/installer-sources/known-gaps.txt"

# C10: could not measure is not a pass.
CORE_EXPORT=/dev/null judge
[ "$RC" = 2 ] || fail "C10 a core-export without its manifest API must be 'could not measure' (rc $RC)"
case "$OUT" in *'could not measure'*) ;; *) fail "C10 message: $OUT" ;; esac
rm -rf "$TMP/r"; mkdir "$TMP/r"; GIT_CEILING_DIRECTORIES="$TMP" judge
[ "$RC" = 2 ] || fail "C10 outside a repository the answer is 'could not measure' (rc $RC)"
case "$OUT" in *'could not measure'*'git rev-parse'*) ;; *) fail "C10 message outside a repository: $OUT" ;; esac
echo "installer-sources contract: fixture cases ok (6 fire, 5 silent, 2 could-not-measure)"

# Last command: its exit code and its last line of stderr are what the verifier reports.
python3 "$HERE/check.py" --repo "$ROOT"
