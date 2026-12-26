#!/usr/bin/env python3
"""appender.py — the second process in a "store appended to while it is read" case.

Appends `torn` (the first part of a record, no newline), forces it to disk,
raises `torn.flag`, and waits for `go.flag` before writing `rest`. The runner
runs the tool between the two flags, so the tool reads a store that another
live process is in the middle of appending to. The interleaving is fixed by the
handshake, not by timing, so the case gives the same verdict on every run.

Usage: appender.py <store-file> <flag-dir>      (spec as JSON on stdin)
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import ugly  # noqa: E402


def main():
    target, flags = sys.argv[1], sys.argv[2]
    spec = json.load(sys.stdin)
    torn, rest = ugly.dec(spec["torn"]), ugly.dec(spec["rest"])
    with open(target, "ab", buffering=0) as store:
        store.write(torn)
        os.fsync(store.fileno())
        open(os.path.join(flags, "torn.flag"), "w").close()
        deadline = time.monotonic() + 60
        while not os.path.exists(os.path.join(flags, "go.flag")):
            if time.monotonic() > deadline:
                return 1
            time.sleep(0.005)
        store.write(rest)
        os.fsync(store.fileno())
    return 0


if __name__ == "__main__":
    sys.exit(main())
