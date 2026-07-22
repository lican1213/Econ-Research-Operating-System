# Ordinary empirical route

Use this route for cleaning, construction, descriptive statistics, baseline
estimation, design-specific robustness, mechanism evidence, heterogeneity, and
table production.

## Inputs

Read the current do-files and existing results before proposing changes. Read
`research-frame.md`, `data-readiness.toml`, and `identification-card.toml`.
Use only the xianzhu preflight: confirm the question and variable definitions
are externally grounded, separate formal/exploratory files, and preserve
provenance.

## Method

Start from the estimand and identification assumptions. Treat FE/RE, IV, DID,
RDD, PSM, Heckman, placebo tests, and mediation procedures as conditional tools,
not a checklist. Every robustness test must name the threat it diagnoses.

Do not enter specification search because a coefficient is insignificant. If a
task materially changes a proxy, transformation, sample, or estimator to seek a
more stable result, stop and route to `spec-search.md`.

## Outputs

Write estimates to `artifacts/empirical/results.csv`. Preserve source do-file,
log path, data fingerprint, sample, estimator, fixed effects, variance estimator,
coefficient, confidence interval, statistical precision, economic magnitude,
unit of interpretation, and status. A formal result must be reachable from
`dofiles/00_master.do`, live under the numbered formal stages, and not depend on
exploratory state.
