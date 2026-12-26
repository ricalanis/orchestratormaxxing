---
description: Keep pinned model ids current — free `model-priors check` first, edits only for the rows it prints
---
Task: $ARGUMENTS

1. Run `model-priors check` (offline, no LLM). A line starting `model-priors: current` → report and stop.
2. Exit 2 / `unmeasured`: `model-priors refresh --if-stale`, then `oll-sync`, then re-check.
2b. Newer families: `model-priors show` (NEW first, vendor strengths, cost/window/img tags; `--all`, `--pinned`, `--wide`). Adoption into a role needs the eval.
3. For each printed row (`retired` = fix now, `superseded` = move), edit `file:line` to the id after `->`. Same family only; a new family is a routing decision, not an auto-swap. Keep `bin/oll` usage ceilings. Deliberate history ends with `priors-ignore`.
4. Verify: `model-priors check` exits 0 and `tests/model-priors/run.sh` passes.
