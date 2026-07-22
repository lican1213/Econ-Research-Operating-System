# Econ Research OS

Econ Research OS is a lean project layer for two jobs:

1. reproducible Stata-based empirical research;
2. evidence-grounded academic writing with trimmed, explicit ARS capabilities.

Theory construction stays outside the runtime. After the empirical table skeleton is
stable, EconOS packages bounded facts for Opus 4.6, validates the structured return,
and keeps it unapproved until an explicit review decision is recorded. The project
does not import pAI, generate equations, or infer theory from significant estimates.

## Design position

The project retains methodological and evidence boundaries while removing default
state machines, repeated personas, whole-suite prompt loading, and automatic agent
teams. It uses no model fine-tuning.

Version 1.3.1 makes these boundaries explicit:

- `econos route` selects from a code allowlist and materializes exactly one task route;
- `run-pipeline` seals formal results to the fresh do-files and logs from that run;
- `import-theory` binds an Opus return to the current evidence and result-run hashes;
- independent reviewer findings remain in a sidecar and unresolved blocking findings
  prevent formal completion;
- every referenced formal stage must exist before execution, and a run that changes
  formal code or its sealed research contracts cannot be sealed;
- rendered tables and Opus handoff files cannot escape their project-owned output
  directories.

These controls have deliberately limited claims. A route manifest is not a filesystem
sandbox. A result manifest detects post-run edits but does not authenticate the
analyst or prove that the econometric design is correct. Theory import validates
structure and mappings, not the economics. The A/B harness does not prove that the
new workflow outperforms the old one until real paired outputs are blindly scored.

## Install

```bash
git clone https://github.com/lican1213/Econ-Research-Operating-System.git
cd Econ-Research-Operating-System
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
econos init workspaces/my-paper
```

Python 3.11 or newer is required. The adapter has no runtime Python dependencies.

## Explicit routing

List available routes, materialize one, and verify it before an agentic task:

```bash
econos routes
econos route workspaces/my-paper empirical-ordinary
econos route-check workspaces/my-paper
```

The selected instructions and allowlisted context are written to
`artifacts/system/active-route.md` and `active-route.json`. The manifest records that
hard model-context isolation is false; an external orchestrator must enforce its
allowlist if hard isolation is required.

Ordinary Stata work uses only the xianzhu preflight. Open discovery uses
`empirical-discovery` and remains outside formal claims. A frozen comparison of
proxies, transformations, samples, or estimators uses `empirical-spec-search` only
after an explicit user request.

## Empirical workflow

Complete `research.toml` and the research artifacts, then keep formal and exploratory
code separate:

```text
dofiles/00_master.do -> dofiles/01_clean through dofiles/04_output
explorations/        -> diagnostics, discovery, and candidate searches
```

Run and seal the formal chain:

```bash
econos run-pipeline workspaces/my-paper
econos validate workspaces/my-paper --strict
econos render-tables workspaces/my-paper
econos package-theory workspaces/my-paper
```

`run-pipeline` requires every referenced stage to exist before execution. It then
requires a freshly rewritten `results.csv`, fresh source logs, unchanged protected
data, unchanged formal code and research contracts, and successful Stata execution
before writing `results.manifest.json`. The manifest binds the research question,
data-readiness definition, identification card, result ledger, do-files, and logs.
Strict validation, writing lint, tables, and theory packaging reject a missing or
mismatched manifest.

Tables are deterministic views of the sealed ledger. Coefficients, uncertainty,
stars, sample size, fixed effects, and notes are never manually supplied to rendered
DOCX or LaTeX output. PDF is a visual preview because LibreOffice may embed
conversion-time metadata. Table output stays under `output/`; the CLI rejects an
outside or symlink-escaped output directory.

## Opus round trip

`package-theory` creates:

- `opus_theory_brief.md`;
- `opus_evidence.json`;
- `opus_return_contract.json`;
- `opus_return_instructions.md`.

These files stay under the project `handoff/` directory.

Ask Opus 4.6 for a completed return JSON plus a Markdown theory section. Import and
review them with:

```bash
econos import-theory workspaces/my-paper \
  path/to/opus-return.json path/to/theory-and-hypotheses.md

econos approve-theory workspaces/my-paper \
  --reviewer "method reviewer" \
  --review-note "Checked assumptions, derivation, predictions, and empirical mappings."
```

Import rejects stale evidence, stale result runs, unknown result IDs, incomplete
assumptions or derivations, and inconsistent tested/untested prediction mappings.
Approval is a recorded decision, not identity authentication. The paper-spine theory
section must still be integrated and marked complete before formal validation passes.

## Writing workflow

Default routes are paper spine, one-section drafting, exemplar-function extraction,
citation audit, independent reviewer, and submission check. `writing-ars-full` remains
explicit opt-in.

Writing uses evidence-calibrated confidence:

- supported evidence receives direct wording;
- suggestive evidence receives at most one qualifier;
- unsupported claims stay out of the manuscript;
- null results state that statistical support was not found;
- causal wording requires identification permission and linked formal results.

Each subsection may contain at most three sentence-initial enumerative markers.
Stacked hedges are blocked. These explicit user requirements sit alongside, not in
place of, claim-result-citation checks.

Reviewer attacks are stored in `artifacts/writing/review-findings.jsonl`. They are not
automatically inserted into the manuscript. Final validation blocks unresolved
`blocking` findings while allowing reasoned rejection to remain visible in the
sidecar.

```bash
econos lint-writing workspaces/my-paper/manuscript/draft.md \
  --project workspaces/my-paper
econos validate workspaces/my-paper --strict
```

## Other commands

- `init`: create a no-data paper workspace.
- `run-stata`: run and audit one do-file without sealing the complete formal ledger.
- `migrate`: inventory or copy eligible legacy files; dry-run is the default.
- `eval`: freeze or validate paired old/new Sol/Terra evaluation bundles; it never
  calls a model or assigns human scores.

## Upstreams and license boundary

Upstream revisions are fixed in `vendor/upstream.lock.toml`. Vendored source is never
part of the default route context.

- `academic-research-skills-codex` is pinned at
  `36cc610fca8e3935904c6c175e3a0a05c7d9b8c6` under CC BY-NC 4.0.
- `codex-stata-for-economists` is pinned at
  `89559254db74eaabb4e7b224c338c31454c2f027`, but that revision has no license file,
  so its source is not redistributed.
- the local xianzhu bundle is referenced by version and SHA-256, not vendored.

The Econ Research OS adapter itself does not currently grant an open-source license.
Read `vendor/README.md` before redistributing upstream material.

## Verification and remaining evidence gap

Run the local engineering gate with:

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q econos tests
mypy econos tests
```

The release audit, resolved attacks, real Stata smoke test, packaging check, and
remaining trust boundaries are documented in `docs/ADVERSARIAL_AUDIT.md`. The response
to the independent 5.6 Pro review is in `docs/AUDIT_RESPONSE_5_6_PRO.md`.

Engineering validation establishes that the controls work as specified. It does not
establish `EconOS > old skill stack`. Populate and blindly score the paired outputs in
`evals/` before making that model-performance claim.
