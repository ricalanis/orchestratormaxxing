#!/usr/bin/env python3
"""Run a single-file CLI tool with ONE forced interleaving point.

    forced.py <tool> <function> <me> <peer> <wait_seconds> -- <tool args...>

Loads the tool as a module, wraps <function> (its write step) so that the first
call announces "I have read and am about to write" and then waits, bounded, for
the peer process to reach the same point. Then the tool's own main() runs with
the given arguments, unmodified.

This is how a lost update is made deterministic instead of launched-and-hoped:
  * a tool with no lock: both processes read, both reach the write, both write
    -> the second write erases the first, every time;
  * a tool that locks before it reads: the peer never reaches the write while
    the first holds the lock, the wait times out, and the two writes serialize.
The wait is bounded, so a correct tool costs <wait_seconds> once, never a hang.
"""
import importlib.machinery
import importlib.util
import os
import sys
import time

tool, func, me, peer, wait = sys.argv[1:6]
argv = sys.argv[7:]
box = os.environ["DFI_SBX"]

loader = importlib.machinery.SourceFileLoader("dfi_forced_tool", tool)
spec = importlib.util.spec_from_loader("dfi_forced_tool", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)

real = getattr(mod, func)
state = {"first": True}


def at_barrier(*a, **kw):
    if state["first"]:
        state["first"] = False
        open(os.path.join(box, f"at.{me}"), "w").close()
        deadline = time.monotonic() + float(wait)
        other = os.path.join(box, f"at.{peer}")
        while not os.path.exists(other) and time.monotonic() < deadline:
            time.sleep(0.01)
    return real(*a, **kw)


setattr(mod, func, at_barrier)
sys.argv = [tool] + argv
mod.main()
