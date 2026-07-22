# Ordinary empirical route

Use this route for cleaning, construction, descriptive statistics, baseline
estimation, design-specific robustness, mechanism evidence, heterogeneity, and table
production.

Read the existing do-files and results before proposing changes. Start from the
estimand and identification assumptions. Apply only the xianzhu preflight: verify that
the research question and variable definitions are externally grounded, preserve
provenance, and separate formal from exploratory work.

Treat FE/RE, IV, DID, RDD, PSM, Heckman, placebo tests, and mediation procedures as
conditional tools rather than a checklist. Every robustness test must name the threat
it diagnoses. Do not enter specification search because a coefficient is
insignificant; route material changes in proxies, transformations, samples, or
estimators to `empirical-spec-search`.

Write every estimate to `artifacts/empirical/results.csv`. Formal rows must be
reachable from `dofiles/00_master.do`, live under the numbered formal stages, and
include their source do-file, fresh log, data fingerprint, uncertainty, economic
magnitude, and interpretation unit.

Three-line tables are views of the sealed ledger. Stars, sample size, fixed effects,
and notes come from numeric fields and `table-profile.toml`; never type them manually.
