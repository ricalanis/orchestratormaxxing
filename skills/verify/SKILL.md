---
name: verify
description: Run the change for real and the smallest checks that can falsify it, before claiming completion or committing.
---

# Verify

1. Run the change end to end the way its user would: drive the CLI, service, page or hook across its real boundary. Unit tests can pass while the feature is broken, and visual inspection alone is not enough.
2. Cheap checks first: the slice's `DONE` check and the standard test or lint for touched files, then the slower end-to-end run before commit or push.
3. If `verify-gate` is on PATH: run `verify-gate plan`, do the checks its fired items name, and run the contracts it lists. Run each check as `verify-gate run --id <name> -- <command>` so the commit gets a `Verified-by:` stamp tied to the exact tree you tested. An edit after the run makes it stale, so rerun.
4. Prove a regression test fails against the original bug or a controlled failing fixture. Isolate flaky checks and preserve the failure evidence. Do not remove assertions, add sleeps or retry until green.
5. On repeated failure, test a different assumption. Continue independent checks and ask for help only when a decision or access is missing.
6. If the change alters what other code reads past grep (API or JSON shape, DB column, wire, file format, flag or config key, a reader in another repo/language): name the one fact it is safe because of, check a consumer past where grep stops, and prove it by running the real consumer or parser (script or test, not a writeup). Proof rung: `asserted` (said so), `cited` (file:line), `walked` (traced the failure path, it cannot reach), `ran` (script, test or live app). Not proven: write `unproven`, no done claim.
7. Record the command, exit status and result in the project's existing evidence log or handoff. Report any check you could not run and why. A verification request alone never authorizes a commit.
