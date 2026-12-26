---
name: model-check
description: Use when the order of steps between two or more actors can change shared state, including claims, leases, locks, retries, cleanup, and recovery.
---

Model when two or more actors share lasting state and step order matters. Skip single-actor logic that a test covers.

Write a small TLA+ spec in a scratch folder outside the repo. Make each agreed rule an INVARIANT. Make `Next` a disjunction of named actions. Use one action for each indivisible step in the code. Keep constants small. Give each variable one type: TLC cannot compare a string with a number, so use a number such as -1 or a separate flag for "none".

Run `tlc-check SPEC.tla`. Exit 0 means the rules hold; 1 means a rule broke, with a shortest path for invariants only; 2 means a spec or usage error or timeout; 3 means the checker cannot run here. A response-only worker must send the run to a host with a shell.

Count a rule only after seeing it fail on a broken variant. Replay every failing path against the real code as a test or live repro, one step per action. If it does not reproduce, suspect the model first.

Never weaken a rule or model to make it pass. Report a failing rule as a finding. State the model's bounds and what it leaves out. A pass covers only the model.

Credit: condensed from the statechart and formal-verification skills in cursor/plugins pstack (MIT).
