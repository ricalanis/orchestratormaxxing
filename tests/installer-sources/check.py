#!/usr/bin/env python3
"""Every repository file an installer reads must be in the tree that installer ships in.

    check.py                 the git index (what the next commit would contain)
    check.py --rev <commit>  a commit

The installers (install.sh, install-fleet.sh, bootstrap.sh) copy files out of
"$REPO_DIR". install.sh runs without `set -e`: a copy whose source is missing
prints one `cannot stat` line and the install still ends in DONE, exit 0. On
the author's machine the file is on disk, so nothing shows there either.

Two ways a source can be missing:
  - it is not committed (an ignore rule hides it, or it was never added);
  - the installer ships in the public projection (deploy/graduation.manifest
    selects it) and the file it reads does not.

A source the script tests for first ([ -f "$REPO_DIR/x" ]) is optional and is
not reported. Gaps that are known and waiting for their owner are listed in
tests/installer-sources/known-gaps.txt, one per line:

    <installer>:<path> <reason>

A known gap is printed and does not fail. A line that no longer matches a gap
fails, so the list cannot rot.

Why this exists (mined from this repository's history, 2026-12-24): nine times
an installer read a file its own tree lacked, among them a2dc45f, 7d4cdba,
3c6b761, dc9baf8, dfca45d and 46b8c2f, and nothing looked in this direction.

Exit 0 clean, 1 a source is missing, 2 could not measure.
"""
import argparse
import os
import re
import runpy
import subprocess
import sys

INSTALLERS = ("install.sh", "install-fleet.sh", "bootstrap.sh")
MANIFEST = "deploy/graduation.manifest"
KNOWN = "tests/installer-sources/known-gaps.txt"
# not a source when it is the target of a redirect: printf ... > "$REPO_DIR/.env"
SOURCE = re.compile(r"(?<!>)(?<!> )(?<!>\")(?<!> \")\$\{?REPO_DIR\}?/([\w.][\w./+-]*)([$*{]?)")
TESTED = re.compile(r"-[defrsx]\s+\"?\$\{?REPO_DIR\}?/([\w.][\w./+-]*)")


class CannotMeasure(Exception):
    pass


def git(repo, *args):
    out = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if out.returncode != 0:
        raise CannotMeasure(f"git {args[0]}: {out.stderr.strip()}")
    return out.stdout


def sources(text):
    """{path: first line} the script reads without testing for it anywhere."""
    lines = [(n, l) for n, l in enumerate(text.splitlines(), 1) if not l.lstrip().startswith("#")]
    optional = {m.rstrip("/.") for _, l in lines for m in TESTED.findall(l)}
    found = {}
    for number, line in lines:
        for path, tail in SOURCE.findall(line):
            if tail:                                  # the name goes on with a variable or a glob:
                path = path.rpartition("/")[0]        # only its directory is known
            path = path.rstrip("/.")
            if path and path not in optional:
                found.setdefault(path, number)
    return found


def shipped(files):
    dirs = {f.rsplit("/", i)[0] for f in files for i in range(1, f.count("/") + 1)}
    return files | dirs


def ignored(repo, path):
    out = subprocess.run(["git", "-C", repo, "check-ignore", "-v", "--no-index", path],
                         capture_output=True, text=True).stdout.split("\t")[0]
    return f" ({out} ignores it)" if out and not out.rpartition(":")[2].startswith("!") else ""


def problems(repo, rev, core_export):
    """Yields (installer, path, message)."""
    spec = (lambda p: f"{rev}:{p}") if rev else (lambda p: f":{p}")
    listing = git(repo, "ls-tree", "-r", "--name-only", rev) if rev else git(repo, "ls-files")
    files = set(listing.splitlines())
    present = [i for i in INSTALLERS if i in files]
    if not present:
        raise CannotMeasure("no installer in this tree")
    tree = shipped(files)
    public = None
    if MANIFEST in files:
        api = runpy.run_path(core_export)
        manifest = api["Manifest"].parse(git(repo, "show", spec(MANIFEST)), MANIFEST)
        public = shipped({f for f in files if api["selected"](f, manifest)})
    for name in present:
        for path, line in sorted(sources(git(repo, "show", spec(name))).items(), key=lambda x: x[1]):
            if path not in tree:
                yield (name, path,
                       f"{name}:{line} reads {path}, which is not committed" + ignored(repo, path)
                       + ". Commit the file; if an ignore rule hides it, change the rule. Delete the line if the "
                       f"file is gone, or test for it first ([ -f \"$REPO_DIR/{path}\" ]) if it is optional. The "
                       "installer does not stop on a failed copy: other machines install without it and still "
                       "print DONE.")
            elif public is not None and name in public and path not in public:
                yield (name, path,
                       f"{name}:{line} reads {path}, which the public tree does not ship. Add `include {path}` to "
                       f"{MANIFEST} (and drop any `exclude` that matches it), or move the line to install-fleet.sh.")


def known_gaps(path):
    """{(installer, path): line number}, plus findings for lines without a reason."""
    known, bad = {}, []
    if not path or not os.path.isfile(path):
        return known, bad
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, _, reason = line.partition(" ")
            installer, _, source = key.partition(":")
            if not source or not reason.strip():
                bad.append(f"{KNOWN}:{number}: want `<installer>:<path> <reason>`.")
                continue
            known[(installer, source)] = number
    return known, bad


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=".")
    parser.add_argument("--rev", default="")
    parser.add_argument("--core-export", default="")
    parser.add_argument("--known-gaps", default=None, help=f"default: <repo>/{KNOWN}; pass an empty file to ignore")
    args = parser.parse_args()
    try:
        repo = git(args.repo, "rev-parse", "--show-toplevel").strip()
        tool = args.core_export or os.path.join(repo, "bin", "core-export")
        found = list(problems(repo, args.rev, tool))
    except Exception as error:                        # a changed core-export must not read as "a source is missing"
        print(f"installer-sources: could not measure: {type(error).__name__}: {error}", file=sys.stderr)
        return 2
    known, failures = known_gaps(args.known_gaps if args.known_gaps is not None else os.path.join(repo, KNOWN))
    waiting = []
    for installer, path, message in found:
        if (installer, path) in known:
            waiting.append(f"{installer}:{path}")
        else:
            failures.append(message)
    live = {(installer, path) for installer, path, _ in found}
    for (installer, path), number in sorted(known.items(), key=lambda item: item[1]):
        if (installer, path) not in live:
            failures.append(f"{KNOWN}:{number}: {installer} no longer reads a missing {path}. Delete the line.")
    for message in failures:
        print(message)
    if waiting:
        print(f"installer-sources: {len(waiting)} known gap(s), not failing: {', '.join(waiting)}")
    if failures:
        print(f"installer-sources: {len(failures)} finding(s)")
        print(failures[0] if len(failures) == 1 else
              f"installer-sources: {len(failures)} findings, the first: {failures[0]}", file=sys.stderr)
        return 1
    print("installer-sources: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
