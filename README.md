# Econ Research OS

Econ Research OS is a lean project layer for two jobs:

1. reproducible Stata-based empirical research;
2. evidence-grounded academic writing with a trimmed, opt-in ARS workflow.

Theory construction is deliberately outside the runtime. After the empirical
table skeleton is stable, `econos package-theory` creates a bounded evidence
package for Opus 4.6. The project does not import pAI or generate equations.

## Why this exists

The project keeps methodological guardrails while removing default state
machines, repeated personas, and whole-suite prompt loading. Ordinary Stata
work uses only the xianzhu preflight. Specification search and `ars-full` are
explicit modes.

## Quick start

```bash
python3 -m econos init workspaces/my-paper
python3 -m econos validate workspaces/my-paper
python3 -m econos lint-writing workspaces/my-paper/manuscript/draft.md \
  --project workspaces/my-paper
python3 -m econos render-tables workspaces/my-paper
python3 -m econos package-theory workspaces/my-paper
python3 -m econos run-pipeline workspaces/my-paper
```

Run the test suite with:

```bash
python3 -m unittest discover -s tests -v
```

## Operating model

The evidence path is:

```text
research frame -> data readiness -> identification -> baseline results
-> robustness/mechanism -> empirical package -> Opus theory package -> writing
```

These are artifacts, not a mandatory conversational state machine. A task loads
only the playbook needed for its current output.

## Commands

- `init`: create a no-data paper workspace.
- `validate`: validate research contracts, result provenance, and claims.
- `lint-writing`: enforce confident, evidence-calibrated prose and the
  three-structure-marker limit per subsection.
- `render-tables`: deterministically render three-line `.docx` and `.tex`
  tables plus a provenance manifest, with an optional LibreOffice PDF preview.
- `package-theory`: produce the bounded Opus 4.6 handoff package.
- `run-stata` / `run-pipeline`: locate Stata on macOS/PATH, execute in batch
  mode, audit fresh logs, and verify that project raw data plus every declared
  `[data].external_roots` or migrated external data root remained unchanged.
  Shell, Python, and Java commands embedded in do-files are blocked unless the
  reviewed run explicitly passes `--allow-external-commands`.
- `migrate`: inventory or copy eligible files from a legacy project; dry-run is
  the default and source files are never modified.
- `eval`: validate an A/B evaluation bundle without calling external models.

The default writing routes are paper spine, section drafting/revision, exemplar
argument/style extraction, citation audit, reviewer simulation, and final
submission checking. `ars-full` remains explicit opt-in only.

## Upstreams

Upstream provenance and license constraints are recorded in
`vendor/upstream.lock.toml`. Vendored repositories are never part of the
default model context. See `vendor/README.md` before syncing or redistributing
upstream material.

## License boundary

The Econ Research OS adapter does not currently grant an open-source license.
The vendored ARS snapshot remains under CC BY-NC 4.0 and preserves its upstream
license and attribution files. The unlicensed `codex-stata-for-economists`
source is not redistributed.

## Verified implementation

- `codex-stata-for-economists` is pinned at
  `89559254db74eaabb4e7b224c338c31454c2f027`. The pinned revision has no
  license file, so it remains an ignored local checkout and is not
  redistributed.
- ARS v0.1.14 is pinned at
  `36cc610fca8e3935904c6c175e3a0a05c7d9b8c6` under CC BY-NC 4.0. Its full
  tracked source snapshot lives in `vendor/academic-research-skills-codex` but
  stays outside default context; `vendor/ars-selection.toml` records the
  retained single-capability routes.
- A no-data pilot migration from a local legacy economics project copied 68
  eligible files (658,932 bytes), excluded generated drafts and raw data, and
  verified source hashes after copying. Pilot workspaces remain ignored.
- A synthetic fixed-seed regression has been run with local Stata MP through
  `run-pipeline`. It produced a formal result ledger and fresh logs while the
  raw-data snapshot remained unchanged.
- The resulting DOCX, LaTeX, and one-page PDF table were generated from the
  ledger. The PDF was visually inspected for three-line borders, alignment,
  notes, clipping, overlap, and pagination.

These checks verify the local adapter and artifact chain. They are not evidence
that the new prompting workflow outperforms the old one. Populate the paired
outputs described in `evals/README.md` to make that model-performance claim.

The publication threat model, resolved findings, verification commands, and
residual risks are recorded in `docs/ADVERSARIAL_AUDIT.md`.

## Known limits

- `eval` freezes and validates the 32 paired Sol/Terra old/new cases; it does
  not call external models or assign human quality scores.
- Migration classifies legacy do-files heuristically and keeps their source
  paths under `legacy/`. Review and promote only approved files into the formal
  numbered chain.
- The table renderer covers deterministic coefficient/uncertainty rows and
  common statistics. Multi-panel, grouped-header, and decimal-tab-stop layouts
  require a later profile extension.
- LibreOffice PDF previews are layout checks, not deterministic ledger
  artifacts: LibreOffice embeds conversion-time metadata, so repeated previews
  may have different file hashes even when the rendered table is identical.
- Raw and external-data snapshots detect changes but cannot roll them back.
  Treat Stata do-files as trusted code and use filesystem-level read-only copies
  for irreplaceable data.
- The release tree is versioned as a Git repository. Upstream revisions remain
  pinned in `vendor/upstream.lock.toml`; the unlicensed Stata checkout is kept
  outside the distributed tree.
