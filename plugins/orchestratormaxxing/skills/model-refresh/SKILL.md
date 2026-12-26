---
name: model-refresh
description: Review and update models in skills, references, agents and tools. Use for new model releases, stale pins or a requested refresh.
---

1. Run `model-priors check` and `model-priors show --pinned --all`. A clean check covers known families. Inspect newer releases with changed suffixes, including Pro and Flash, and review the panel separately.
2. On a refresh request run `model-catalog refresh` and preview `oll-sync --dry-run`. For missing or stale evidence refresh the provider catalog and report any unavailable sources. Verify Codex against the local model list and Claude aliases against the [official table](https://platform.claude.com/docs/en/models/overview).
3. Check the provider for each route. A model available on OpenCode Go can be absent from Ollama. Use `oll --check-available-model <id> --json` and test a bounded synthetic task through the actual route with a prewritten contract. Preserve usage ceilings, model-specific effort policy and user overrides. Compare new families with the paired model evaluation before changing a role.
4. Update the canonical `bin/oll` matrix, agent configuration, active skills and their references together. Keep historical evidence intact. Recompute local payload hashes in the affected skill manifests, then verify the installed copies.
5. Run `model-priors check` and the contracts for model-priors, model-routing-consistency, cheap-delegate, oll-roster-liveness and skill-manifest-hash. Report changes, evidence and remaining unverified routes in chat.
