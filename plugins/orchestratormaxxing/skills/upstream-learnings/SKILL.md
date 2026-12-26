---
name: upstream-learnings
description: Bring applicable changes from the public orchestratormaxxing commons into its original private cmaxxing source or another authorized private tenant, preserving local capabilities and recording adoption evidence. Use for public-to-private learning syncs; this does not publish a projection.
---

# Public-to-private learnings

The original private cmaxxing project seeded the public orchestratormaxxing commons.
Other private tenants can contribute public improvements too. Public main is therefore
an input to each tenant, not a disposable mirror. Read only the verified public source
and the private destination authorized by the user; a company deployment's existence
never authorizes access to its repositories, infrastructure, data or memory.

1. Resolve repository roots and remotes from Git metadata, including nested checkouts.
   Record destination HEAD and dirty paths. Fetch the verified public remote without
   changing its checkout; pin the full public commit. Read the previous adoption report,
   if any. Compare the last reviewed public ref through that commit; on first use find
   the relevant graduation baseline and state the coverage window. If fetch fails,
   label the local snapshot stale rather than calling it latest.
2. Inventory every changed path and classify it as adopted, already present, adapted,
   deferred, excluded or unverified, with a reason. Use the destination graduation
   manifest's inverse identity map when comparing public text/paths. Compare actual
   behavior and dependencies, not names alone. A full-tree copy, merge of unrelated
   ancestry, or blanket replacement can erase tenant-only sections and newer local
   fixes. Preserve dirty work, local model interfaces, fleet configuration and secrets.
3. Select applicable changes and define acceptance before editing. Use the host's
   planning/delegation workflow for substantial work. Reuse upstream regression tests,
   but add destination-specific checks where adaptation changes the contract. Prove
   bug checks fail against the pre-fix implementation in a disposable local fixture.
   Keep conflicting or inseparable changes explicitly deferred with the next action;
   do not mark a different file as already present without behavioral evidence.
4. Implement in the authorized private tree. Reconcile dependency closure and skill
   name collisions: existing private skills may provide richer tenant behavior than
   portable public versions. Register added skills through existing manifest/plugin
   surfaces, refresh their digests, and validate discoverability. Run touched contracts
   and harness-verify when required. Distinguish failures, unavailable observations and
   green gates. Deploy only the reviewed scope; never install unrelated dirty changes.
5. Persist a private adoption report with source remote/ref, baseline, per-item decisions,
   destination paths, actual verification and deferred work. Record reviewed-through
   separately from fully-adopted-through; a partial implementation is not a complete
   synchronization. On repeat,
   revalidate deferred items and avoid reapplying accepted changes.

Use existing core-export --absorb-pr only when its inverse mapping, allowlist and
three-way preflight fit the selected PR; a refused new path needs explicit adaptation,
not a relaxed allowlist. Review and application here do not authorize committing,
pushing, opening/closing PRs, scheduling or changing publication policy. Before any
later graduation, account for intervening public changes so a full projection cannot
silently remove another tenant's contributions. Hand publication to its own authorized
workflow and exact-artifact security gate.
