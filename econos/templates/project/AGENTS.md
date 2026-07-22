# Paper Project Instructions

Before a research task, run `econos route . <route-id>` and read only
`artifacts/system/active-route.md` plus its allowed context. Run
`econos route-check .` before reusing it. The route manifest is auditable
selection, not a filesystem sandbox. Raw data is read-only.

For ordinary Stata work, apply only the xianzhu preflight. Use full xianzhu
specification search only after an explicit user request and a frozen
`spec-search-plan.toml`.

The numbered do-file stages are formal; `explorations/` is exploratory. Every
stage referenced by the master must exist before execution. Do not generate or
rewrite formal do-files or research contracts during a run. Every reported
number must map to `artifacts/empirical/results.csv`, an intact
`results.manifest.json`, and source files.
Every cited claim must map to `references.bib` and a citation-verification
record before formal completion.

Write with evidence-calibrated confidence. Do not stack hedges. Each subsection
may contain at most three sentence-initial enumerative markers. Theory remains
external until an Opus return is imported, and remains unreviewed until explicit
approval is recorded.

Use exemplar material only through `writing-exemplar-style`, and run
`writing-reviewer` plus `writing-submission-check` before calling a manuscript
ready. Record review dispositions in `review-findings.jsonl`; unresolved
blocking findings prevent formal completion.

Keep rendered tables under `output/` and Opus handoff files under `handoff/`.
