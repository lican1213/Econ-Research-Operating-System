# Response to the independent 5.6 Pro audit

Audit baseline: `63e7c3659c4431ae4de58e6c32d5d00899ff08c9`.

Version 1.3.1 adds a second local adversarial pass after that audit. It rejects
missing or runtime-generated Stata stages, detects formal code or research
contracts changed during execution, binds the result run to semantic research
contracts, reconstructs Opus evidence before accepting a return, freezes exact
specifications including controls/fixed effects/variance estimators, strengthens
evidence-calibrated writing checks, and scopes table and handoff output paths to
the paper project. These controls close provenance and write-boundary gaps; they
do not change the performance-claim limitation below.

This document records which recommendations were accepted, technically corrected, or rejected because they conflict with the project's stated scope.

## Minimal routing

The audit correctly found that v1.2 used instruction-only routing. Version 1.3 adds a code allowlist, explicit route IDs, single-route materialization, hashes, an active manifest, and route history. Non-selected instructions are no longer the route source used by the CLI. `route-check` reconstructs the expected prompt from the packaged allowlist and cross-checks the active manifest with its history record, so coordinated edits to the prompt and its recorded hash are rejected. Repeated activations retain distinct history records.

The stronger claim that a repository can prevent an agent with filesystem access from reading other files is not implementable here. Every route manifest therefore records `filesystem_isolation=false` and `model_context_isolation=false`. Hard isolation belongs to an external orchestrator that consumes `allowed_context`.

## Formal result provenance

The audit correctly found that v1.2 accepted a structurally valid manually edited ledger. Version 1.3 requires `run-pipeline` to resolve and execute the master do-file configured in `research.toml`, observe a freshly rewritten ledger and fresh source logs, then seal the ledger, reachable do-files, source logs, Stata binary fingerprint, normalized command, result IDs, data fingerprints, and protected-data outcome. A single stage cannot seal formal results.

Strict validation, writing lint, tables, and theory packaging reject missing or mismatched seals. Tests cover edits to numbers and logs plus attempts to seal a stale ledger.

The term `producer authentication` was not adopted. An unsigned hash manifest cannot authenticate a person or prove that the do-file estimated the correct model. The implementation calls this tamper-evident run provenance and exposes `producer_authenticated=false`.

## Opus return

The audit correctly found that v1.2 implemented only the outbound handoff. Version 1.3 adds a return contract, evidence and result-run hash binding, assumptions, derivations, predictions, tested/untested mappings, import status, and explicit approval status. Import does not certify economic correctness.

## Discovery and confirmation

Version 1.2 already separated `explorations/` from the formal chain, so the audit's statement that discovery was absent was too broad. Version 1.3 makes the distinction explicit with `empirical-discovery` and `empirical-spec-search`. Discovery remains non-claimable; confirmation freezes candidates before execution. No mandatory research state machine was added.

## Writing and reviewer loop

The recommendation to weaken the three-marker and stacked-hedge checks was rejected because both are explicit user requirements. The linter already checks claim-result-citation alignment in addition to surface style.

The reviewer-loop recommendation was accepted. Findings now live in a separate sidecar with severity and disposition. Formal completion rejects unresolved blocking findings without automatically inserting speculative criticism into the manuscript.

## Research strategist

No research-strategist or topic-generation agent was added. The original scope states that topic checks are an entry boundary and that the system must not invent the research question. Research positioning remains part of the paper spine and reviewer routes.

## Performance claim

No code change converts the existing A/B harness into evidence that EconOS improves model reasoning. It still makes no external calls. Real paired Sol/Terra outputs, blind human scoring, and reported uncertainty remain required before making that claim.
