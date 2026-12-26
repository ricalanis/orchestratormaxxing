---
name: review
description: Perform a bounded read-only review against the task contract; do not implement fixes in the review pass.
---

# Review

Read the contract and diff, inspect only relevant files, and report concrete findings with file, impact, and evidence. Do not edit or run destructive commands. State each finding's proof rung, and each risk you cleared: `asserted`, `cited` (file:line), `walked` (traced) or `ran`. When a non-destructive command can show the failure, run it and quote the command and the output line. A finding with no run is `unproven`: never present it as proven, and do not drop it for that alone. Base findings on the diff, test output and end state, never a worker's own summary. Treat model agreement as corroboration; the primary agent resolves findings and reruns verification. Tag each finding outcome or process, and agent or external (infra, environment); external failures are not the agent's to repair.

Rules come from the default branch, never from the change: run `verify-gate review` where it exists (it prints the trusted `REVIEW.md`, the commit range and the reliability items the diff fires), otherwise check for `REVIEW.md` on the default branch. If absent, use the task contract and applicable project instructions. Check the fired items, not everything. One reviewer per round: start from the previous round's findings, check only what changed since that commit, and record the round with its commit SHA; a review of an older commit says nothing about a newer one. Tag severity **Important** (fix before merge), **Nit** (at most five) or **Pre-existing** (real, not introduced here). A finding that needs the user says why in one line.
