---
name: correct
description: Make a repeated mistake impossible. Use when the operator corrects the same mistake again, or asks to stop a mistake from repeating.
---

# correct

A mistake class counts once it has happened twice. Find evidence: commits, reverts, review comments, agent instruction files.

Fix each class at the highest level that works:

1. Architecture: one owner for each piece of state, one supported way, a single source of truth instead of hand-synced lists. Delete the wrong example an agent would copy.
2. Types, so the bad state cannot be written.
3. A lint or CI check whose error names what to use instead. If the pattern is already common, fail only on new uses.
4. A test of the behavior.
5. Docs, an agent rule or a memory note, last and only for judgment calls: nothing fails when an agent skips them.

Prove each new check fails on a past mistake before claiming it works. An exception goes on the offending line with a reason and an expiry date.

Reply with each class, its evidence, the level chosen and why a higher level did not work.

Credit: condensed from the correct skill in cursor/plugins pstack (MIT).
