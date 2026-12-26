---
name: ketchup
description: Catch the user up. Use when they ask where things stand ("where are we now", "how are we now", "catch me up") or ask for status after being away. Read-only.
---

# ketchup

The turn is read-only: no edits, no jobs started, nothing posted.

Cover what changed since the user's last message. Assume they remember nothing after it. Re-check the current state of each PR, CI run, agent or thread before stating it; a remembered state is not a fact. Write `unknown` for a fact you could not check.

1. Open with one sentence: what waits on the user, or that nothing does.
2. What happened, under 100 words, plain words, outcomes instead of mechanism. No hashes, paths, commands or counts unless the user needs one to act. Mark each item done, running, failed or not checked.
3. Then every decision only the user can make (a product choice, an approval, an irreversible action, access you lack): the call, your pick, what it changes, the evidence, the risk. About 30 words each.

Never cut an item to save length. Never invent a call. Work you can still do yourself is not a decision: name it in one line.

Credit: condensed from the ketchup skill in cursor/plugins pstack (MIT).
