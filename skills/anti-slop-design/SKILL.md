---
name: anti-slop-design
description: "Automatically route every new or restyled UI through the anti-slop design stack before delivery. Use whenever generating, styling, redesigning, or materially editing a frontend, landing page, dashboard, app screen, component, deck-like web artifact, or design system, even when the user does not mention AI slop."
metadata:
  version: "1.1.0"
  author: Ricardo Alanis
license: MIT
---

# Anti-slop design router

Apply this workflow automatically to UI work. The user does not need to ask for an
anti-slop pass. This router chooses the smallest relevant frontier from `hallmark`,
`unslop-ui`, and `avoid-ai-design`; it does not blindly run three overlapping rewrites.

## Route before generating

1. **New UI or page:** load `hallmark` and use its build flow. Before writing code,
   also load `unslop-ui` and establish its concrete reference, color, type, and layout
   decisions. A vague "modern and clean" brief is not enough.
2. **Existing UI, visual cleanup:** load `avoid-ai-design` in rewrite mode. Preserve
   behavior, accessibility, routes, data flow, copy meaning, and existing brand tokens.
3. **Structural redesign:** use `unslop-ui` and the existing design system. Use
   `hallmark redesign` only when the user names Hallmark. Record the original
   routes, controls and handlers so you can check them after the change.
4. **Audit-only request:** start with the `unslop-ui` scanner and use
   `avoid-ai-design` in detect mode. Use `hallmark audit` only on explicit request.
   Keep the project read-only, including logs and snapshots.

Use the host's native skill mechanism to load each named skill. If the host has no skill
loader, read that installed skill's complete `SKILL.md` and only the references it routes
to. Map host-specific tool names to the closest native equivalent; preserve every safety
and approval gate.

## Required generation gate

Before delivering any generated or materially restyled UI:

1. Render at narrow and wide widths on the project's authorized browser surface.
   Label unrendered visual judgments as inferred.
2. Run the installed `unslop-ui` scanner for supported code. For Hallmark builds
   run its `scripts/sloplint.mjs`. Use its render option only where that browser
   is allowed. Keep optional hooks and paid image generation opt-in.
3. With Node 18+, run `node <avoid-ai-design-dir>/scripts/detect.mjs --json <files>`.
   Exit 2 means P0/P1 findings. Exit 1 means the scan failed. Review findings
   against the brief and actual brand tokens. Without Node, use the catalog manually.
4. Check keyboard focus, reduced motion, overflow, primary actions and applicable
   empty, loading and error states. Recheck the original interactions after redesigns.
5. Fix regressions and rerun affected checks. Report the chosen direction, checks
   run and any remaining limits or intentional exceptions.

## Boundaries

- Existing brand and design-system constraints outrank aesthetic novelty.
- Never replace one default with another recurring house style.
- Never invent metrics, testimonials, logos, or product claims to fill a layout.
- Do not install dependencies, publish, post, or delete files without the authorization
  required by the active host and project.
