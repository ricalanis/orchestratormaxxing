# Tool interface eval and context tax

The supplied study brief attributes to T3 Code's `evals/README.md` and
`evals/mcp-tool-use` a worst-case reduction from 40.6k to 13.7k context tokens
and roughly 4x fewer tool errors. These are T3's reported results, supplied by
the brief, not measurements reproduced here. Upstream was not fetched or
independently verified during this offline task. Reference:
https://github.com/pingdotgg/t3code/tree/main/evals

The useful method is sourced cases describing real bad experiences, importing
live text instead of copying it, repeated samples with a case-level threshold,
a same-model baseline, and a deterministic grader selftest in CI. Reliability
comes first; a second pass may trim context only while this eval stays green.
Twelve cases and repeated decodes are a regression set, not a model ranking.

The public export keeps eleven cases. It omits the control that requires
the fleet-only design evaluator. The three cases marked `reported` cover
verifier output, queue intake and mutation testing. Their source IDs remain
in the private queue. Compare runs only within the same case set.

We already had exact-match routing in `bin/design-eval`, plus pre-registration
and a golden-answer gate in `bin/model-eval`. Decision: EXTEND these conventions
with two stdlib single-file tools; add no service, dependency, or transport.

`bin/context-tax` counts what reaches a prompt. Every token count is an
**estimate (chars/4)** rounded up per layer. It does not measure actual
per-turn injection order, tokenizer output, cache savings, runtime MCP schemas,
or the full installed skill catalog. A symlink alias is counted once
(`AGENTS.md -> CLAUDE.md` is one file, noted in `notes`); slash commands and
subagents under `.claude/{commands,agents}` contribute their indexed
name/description, never their body — the body loads only when the command runs.
Raw name/description frontmatter (including continuation lines) and the skill
body are separate rows. Totals sum rows, including their independently rounded
estimates; file totals are surface counts.
Tool inventory entries are names plus first Python module-docstring lines;
shell tools without a module docstring contribute their names only. Budgets
in `harness/context-budget.json` start at measured values plus 15%, rounded up.
Exceeding any layer or total budget is exit 1; budgets are limits, not targets.

Measured 2026-10-26 on this checkout (estimate, chars/4):

| layer | files | chars | est_tokens |
| --- | ---: | ---: | ---: |
| doctrine | 1 | 92,364 | 23,091 |
| adapters_indexed | 18 | 5,527 | 1,382 |
| adapters_body | 0 | 0 | 0 |
| skills_index | 8 | 3,632 | 908 |
| skills_body | 8 | 37,170 | 9,293 |
| tools | 77 | 5,420 | 1,355 |
| knowledge | 1 | 658 | 165 |
| **TOTAL** | **113** | **144,771** | **36,194** |

Doctrine is 64% of the total and 86% of the always-loaded part: that single
file is the first thing to trim, exactly as T3 cut their instructions ~60%.
`skills_body` (9,293) is charged only when a skill loads, so the honest
per-turn figure is about 26.7k, not the 36.2k total.

```bash
bin/context-tax
bin/context-tax --json --write
bin/context-tax --check
bin/tool-use-eval --selftest
bin/tool-use-eval --out .results/tool-use/baseline --model glm-5.3 --n 3
bin/tool-use-eval --out .results/tool-use/candidate --model glm-5.3 --n 3 --baseline .results/tool-use/baseline
```

Normal tool-use runs use `bin/oll --model MODEL PROMPT` with stdin closed,
and require network access; none were run during this offline implementation.
Inventory is generated from current `bin/*` text at each run and saved with its
hash for attribution. Cases contain no copied inventory. The result header is
written before the first call, with sha256(cases bytes + model + decimal n),
the selected IDs and the live inventory hash. Fresh output directories prevent
accidental overwrites. Baselines must have the same model, n, cases bytes and
selected IDs; live inventory may change. Reported token counters are a cost
proxy, not dollars; missing counters remain unmeasured at sample level.

The grader requires exact tool names, all required argument keys, and no
forbidden keys. Keys use CLI spellings: subcommands such as `list` are keys
with value true; positional inputs use their argparse name such as `flaw`.
Unknown tools, malformed JSON, and non-object args fail. The first decodable
JSON object is extracted from prose/fences. A case passes with at least
ceil(n/2) passing samples, as specified (including half at even n).
Argument values and unlisted extra keys are NOT graded; no proposed command
is executed. This does not measure task completion or production tool errors.

The inventory carries the CLI surface, not just names: `[flags: ...]` comes from
each tool's `add_argument` literals and `{subcommands: ...}` from `add_parser`
names, both read statically with `ast`, never by importing or running a tool.
This was not cosmetic. The first baseline run (`deepseek-v4.1-flash:cloud`,
n=1, three cases) scored 0/3: the model picked the right tool every time but
wrote `{"json": true}` and omitted the `list` subcommand. After adding flags and
subcommands to the inventory plus one worked example in the system prompt, the
same three cases went 0/3 -> 2/3, and after adding `add_parser` extraction,
3/3. The cases were never loosened. That is the hill-climb T3 describes, with
the interface as the variable.

Round two, full 12-case set at n=3 (majority rule), same model. Baseline 10/12.
The two failures were both interface defects, not model defects:

- `preregister-defensible-eval` 0/3: `model-eval` builds its subparsers with
  `for name in [...]: sub.add_parser(name)`, so a literal-only AST walk reported
  `{golden, run, report}` and hid `preregister`. Added loop-variable resolution
  (`loop_strings`) -> 3/3.
- `token-surface-audit` 1/3: the model wavered between `token-ledger` and
  `context-tax`, two tools whose first docstring lines both read like "audit".
  Sharpened both first lines to state the split — runtime usage vs static
  surface, each pointing at the other — -> 3/3.

Twelve cases, 36 samples, ~123k prompt tokens of cost proxy. Two rounds of
description edits took the set from 10/12 to a full pass without touching a
single case.

Exit 1 means a scored failure or a baseline regression; transport failures are
recorded as failed samples and exit 2 so unavailability is visible separately.
`--only` selects fixed IDs recorded in the header. `--repo` resolves installed
copies; `--cases` and `TOOL_USE_EVAL_OLL` support offline fixture injection.
The six inline selftest fixtures never spawn a subprocess. Contracts use a
local transport stub only, covering unknown tools, the pre-call hash, parsing,
thresholds, usage counters and a failing baseline regression.

`harness-verify` uses an explicit registry, not tests/* auto-discovery. Its only
change is two entries for `tests/context-tax/run.sh` and
`tests/tool-use-eval/run.sh`. The two tools are copied and made executable by
`install.sh`. No installer was run. Both contracts are offline; the existing
full verifier also has contracts involving process signals and local sockets,
which must respect the executing session's separate constraints.

Offline verification on 2026-10-27: py_compile, byte-identical reports, the
budget check, all six selftest fixtures and both contracts passed. A seeded
constant-pass grader was rejected by the selftest (proof of red). The full
verifier was executed through a session-local safety adapter that blocks
IPv4/IPv6 sockets and nonzero process signals in the kernel, and visibly skips
dependent checks before launching them. That constrained run took 53.7 seconds,
exited 1, and skipped 94 checks. Its two errors also appear with the original
HEAD verifier under identical restrictions; there are zero new error messages.
Both versions inspected the current working tree, so this comparison covers
the registration change, not a pristine whole-tree baseline. This is partial
verification, not an unrestricted harness pass. The adapter, raw reports and
comparison are local evidence in `.results/tool-interface-eval/`; no guard
policy was changed in the shipped verifier, and no network/model run occurred.

## Phase 2 — where the 23.1k doctrine actually sits

Section-level split of `CLAUDE.md` (92,364 chars, 23,091 est_tokens) on 2026-10-26:

| section | chars | est_tokens | share |
| --- | ---: | ---: | ---: |
| Tools in this repo | 53,151 | 13,287 | 58% |
| Verifying worker output (two-tier policy) | 12,530 | 3,132 | 14% |
| Memory governance | 4,061 | 1,015 | 4% |
| Graduation / public projection | 3,832 | 958 | 4% |
| Orchestrator pattern | 3,669 | 917 | 4% |
| Codex adapter | 3,427 | 856 | 4% |
| Three ways to use the Ollama Cloud workers | 3,267 | 816 | 4% |
| Harness self-improvement | 2,259 | 564 | 2% |
| Session persistence | 2,168 | 542 | 2% |
| El operador (etapa 2026-09) | 2,080 | 520 | 2% |
| everything else | 5,920 | 1,470 | 6% |

The single largest block is a hand-written prose catalogue of the 77 `bin/` tools — the
same data `bin/context-tax` (tools layer) and `knowledge/tool-inventory.md` generate from
source, at 1.4k tokens instead of 13.3k. It also rots: every new tool must be added by hand
or the doctrine silently lies.

Proposed cut, not executed: replace that section with a pointer to the generated inventory.
Doctrine 23,091 -> ~9,800; per-turn tax 26.7k -> ~13.4k (-50%, T3's ratio). Kept as-is on
purpose: "Verifying worker output" (behavioural doctrine, not a catalogue) and every string
`harness-verify` REQUIRED_DOCTRINE enforces. The 12-case eval is the safety net: it must stay
12/12 across the trim, and `context-tax --check` gets a re-seeded budget afterwards.
