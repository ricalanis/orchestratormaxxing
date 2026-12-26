#!/usr/bin/env python3
"""Run the policy tool with one of its functions made to wait for a peer.

    forced.py <tool> <function> <me> <peer> <wait-seconds> -- <tool arguments>

Loads the single-file tool, wraps <function> and runs the tool's own main().
The first call of <function> waits twice, each time for at most
<wait-seconds>: before it runs, until the peer has arrived at the same call
(marker file <peer>), and after it returns, until the peer's call has returned
too (marker file <peer>.done).

Two processes started this way, each naming the other's marker, are forced to
both finish <function> before either goes on. With <function> the read of a
read-modify-write, that is the interleaving a lock exists to prevent: when the
lock holds, only one process can reach the read, both waits time out and the
two run one after the other. When the lock is missing both read the same
state, and the store shows it: a digest delivered twice, or a held event lost.

The shape is the one tests/dataflow-invariants uses for its exactly-once
checks: real processes, a real file, the interleaving forced instead of hoped
for, and the store graded instead of the return value.
"""
import importlib.machinery
import importlib.util
import sys
import time
from pathlib import Path


def main(argv):
    if "--" not in argv or argv.index("--") != 5:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    tool, function, me, peer, wait = argv[:5]
    arguments = argv[6:]
    loader = importlib.machinery.SourceFileLoader("tool_under_test", tool)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    original = getattr(module, function)
    state = {"first": True}

    def meet(mine, theirs):
        Path(mine).write_text("here\n", encoding="ascii")
        deadline = time.monotonic() + float(wait)
        while not Path(theirs).exists() and time.monotonic() < deadline:
            time.sleep(0.005)

    def waiting(*args, **kwargs):
        if not state["first"]:
            return original(*args, **kwargs)
        state["first"] = False
        meet(me, peer)
        result = original(*args, **kwargs)
        meet(me + ".done", peer + ".done")
        return result

    setattr(module, function, waiting)
    return module.main(arguments)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
