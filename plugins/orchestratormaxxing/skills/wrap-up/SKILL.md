---
name: wrap-up
description: Summarize a completed session in chat using the actual diff, verification and next steps. Use on a handoff or wrap-up request.
---

1. Check `git status --short`, relevant diffs and commits. Separate this session's work from earlier changes.
2. Report the user-visible result and why it changed. Name the checks actually run, the boundary tested and any verification gaps.
3. Link the changed code or commit, explain how to undo risky changes and give one concrete next step if work remains.

Keep the handoff in chat. Do not create or update a project log. Only write an external handoff if explicitly requested, using a project-specific `SESSION_LOG_DIR` outside Git.
