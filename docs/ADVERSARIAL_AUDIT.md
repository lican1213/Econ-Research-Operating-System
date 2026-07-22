# Adversarial Release Audit

Audit date: 2026-07-22

## Scope

This audit covers the publishable Econ Research OS v1.3.1 adapter, its project
templates, CLI, tests, evaluation fixtures, and the pinned ARS source snapshot.
Local workspaces, raw data, generated artifacts, caches, credentials, and the
unlicensed `codex-stata-for-economists` checkout are excluded from release.

## Resolved Findings

| Boundary | Attack | Resolution |
|---|---|---|
| Migration | A symlink in a legacy project could expose a file outside the source tree. | Migration rejects symbolic links and special files, then rechecks every source before copying. |
| Evaluation | Model IDs or fixture paths could traverse outside the evaluation tree. | IDs use safe single-component names; fixtures must resolve below the manifest directory. |
| Tables | `output_basename` could write outside the requested output directory. | Output basenames must be a single file-name component; outputs use atomic replacement. |
| Stata | A formal do-file could invoke a shell or another runtime without an explicit trust decision. | External runtimes are blocked by default and require `--allow-external-commands`. |
| Stata | Timeout or launch failure previously skipped the post-run data snapshot. | Protected data is rechecked after every attempted execution path. |
| Stata | A nanosecond wall-clock cutoff could miss a newly written log on filesystems with different timestamp behavior. | Fresh logs and outputs are detected by pre/post file-state differences rather than wall-clock ordering. |
| Provenance | Formal result paths could point outside the project. | Master do-file, source do-file, source log, and formal manuscript paths are scope checked. |
| Results | `NaN`, infinity, fractional sample size, or non-formal rows could enter outputs. | Validation and direct render/package paths reject invalid numbers; tables use only `formal` rows. |
| Writing | A short generic claim could falsely map a longer empirical assertion. | Claim matching requires meaningful length and substantial sentence overlap. |
| Writing | Whitespace-only paraphrasing could map a claim while skipping the linked result-precision check. | Every mapped empirical sentence is checked against the status and precision of its linked formal results. |
| DOCX | A compressed document or XML entity declaration could exhaust parser resources. | Entry count, expanded size, part size, DTD, and entity limits are enforced. |
| Structured input | Ragged CSV rows or wrong TOML value types could terminate a command with a traceback. | CSV shape and configuration types are validated and returned as structured errors. |
| Theory handoff | A row labelled `formal` could enter the Opus package with missing estimates or invalid provenance. | Every packaged formal row requires finite estimates, confidence bounds, sample size, economic magnitude, in-project do/log files, and a do-file reachable from the master. |
| PDF preview | A LibreOffice timeout could remove the last valid preview. | Conversion runs in an isolated directory and atomically replaces the preview only after success. |
| Publication | Local paths, caches, smoke workspaces, and browser/NSS residue could enter Git. | Release ignores these paths and scans the staged tree before publication. |
| Routing | Instruction-only routing could silently load multiple capabilities or the entire vendored suite. | `econos route` now selects from a code allowlist, materializes one hashed route, records allowed context and vendor exceptions, and supports integrity checks. Every manifest states that hard filesystem/model-context isolation is not provided. |
| Results | A structurally valid ledger could be manually edited and still pass v1.2 validation. | A successful formal pipeline must freshly rewrite the ledger and source logs before sealing their hashes with reachable do-files, the Stata binary fingerprint, normalized command, result IDs, data fingerprints, and protected-data outcome. Strict downstream consumers reject mismatches. |
| Theory return | The outbound Opus package had no structured return or approval transition. | The handoff now includes a return contract. Import binds assumptions, derivations, predictions, and mappings to current evidence and result-run hashes; a separate explicit review decision is required for approval. |
| Research modes | The exploratory directory existed, but its permission boundary was implicit. | `empirical-discovery` permits open diagnostics outside formal claims; `empirical-spec-search` retains a frozen confirmation contract. No topic-generation agent or mandatory state machine was added. |
| Review | Reviewer attacks had no durable disposition ledger. | Review findings now remain in a sidecar with severity and disposition; unresolved blocking findings prevent formal completion without being automatically inserted into prose. |
| Stata | A literal stage absent during preflight could be generated during execution and run without static audit. | Every referenced stage must exist before execution. Initialized projects contain explicit no-op stage files that users replace in place. |
| Provenance | A formal do-file could rewrite itself or a research contract during execution, after which the wrapper would seal the post-run version. | The complete formal-code tree plus research, data-readiness, and identification contracts are snapshotted before and after execution; any change blocks sealing. |
| Stata | Abbreviated writers, continued commands, dot-relative raw paths, embedded parent traversal, UNC paths, `#delimit ;`, directory changes, or non-script Python commands could bypass narrow line matching. | The logical-line parser strips comments, joins continuations, rejects unsupported delimiters and dynamic stages, covers `saveold`, `outfile`, `saving()`, and relevant command abbreviations, and blocks unsafe write paths and external runtimes unless explicitly allowed. |
| Contracts | Coordinated edits to the result ledger and handoff hashes could preserve superficial consistency. | The result manifest seals semantic research contracts; Opus evidence is reconstructed from the current sealed run and compared field by field before packaging, import, and approval. |
| Specification search | A frozen variable menu did not prevent later changes to controls, fixed effects, variance estimator, or exact combinations. | Confirmation plans enumerate exact candidate rows including controls, fixed effects, and variance estimator; every completed candidate must appear once in the exploration ledger. |
| Writing | Configuration edits or paraphrases could weaken the three-marker, hedge, causal, direction, precision, or null-result gates. | Required style terms and the exact limit are immutable, paragraph claims are matched after punctuation normalization, and linked formal results constrain stance, direction, precision, null, and causal wording. |
| Output scope | CLI output-directory arguments could write rendered tables or handoff files outside the paper project. | Table artifacts are restricted to `output/`; Opus artifacts are restricted to `handoff/`; resolved symlink escapes are rejected. |

## Verification

The release gate runs:

```bash
python3 -m unittest discover -s tests -v
python3 -m pytest -q
python3 -m compileall -q econos tests
python3 -m mypy econos tests
git diff --check
python3 -m econos run-pipeline workspaces/smoke-synthetic \
  --stata-bin /Applications/Stata/StataMP.app/Contents/MacOS/stata-mp --timeout 120
python3 -m econos validate workspaces/smoke-synthetic --strict
python3 -m econos route-check workspaces/smoke-synthetic
python3 -m econos lint-writing workspaces/smoke-synthetic/manuscript/draft.md \
  --project workspaces/smoke-synthetic
python3 -m econos render-tables workspaces/smoke-synthetic
python3 -m econos package-theory workspaces/smoke-synthetic
python3 -m pip wheel . --no-deps --no-build-isolation --wheel-dir dist
```

The current suite contains 150 passing tests, including dedicated adversarial
cases for every resolved finding above. The fixed-seed Stata MP smoke pipeline
also executes all four pre-audited stages, completes with zero errors, preserves
protected data, formal code, and research contracts, and seals the fresh ledger.
Its no-data workspace is a local release fixture excluded from Git; reproducing
that runtime check requires a licensed Stata installation and an equivalent
fixed-seed project. The wheel was separately installed into an empty virtual
environment, where its CLI, route registry, and four stage templates were checked.

## Upstream Integrity

- ARS is pinned to commit `36cc610fca8e3935904c6c175e3a0a05c7d9b8c6`
  and retained under CC BY-NC 4.0. A fresh `git archive` comparison confirmed
  that all 2,119 snapshot files match that revision.
- `codex-stata-for-economists` is pinned to commit
  `89559254db74eaabb4e7b224c338c31454c2f027` but excluded from distribution
  because that revision has no license file.
- The local xianzhu bundle is referenced by SHA-256 and is not vendored.

## Residual Risks

- A Stata do-file is executable code. The wrapper audits known dangerous
  boundaries and detects changes to declared protected roots, but it is not an
  operating-system sandbox and cannot reverse a write. Use read-only filesystem
  permissions or disposable data copies for irreplaceable inputs.
- Dynamic or missing stage references are rejected, but Stata remains a rich
  executable language. Data paths, installed ado-package side effects, and any
  explicitly allowed external runtime still require human review. Every raw
  input location must be declared in `research.toml` for runtime monitoring.
- Route selection is code-allowlisted and tamper-checked, but an agent with
  filesystem access can still ignore the route. Hard context isolation requires
  an external orchestrator.
- The result-run manifest detects edits after a successful run. It is unsigned:
  it does not authenticate the analyst, prove that Stata generated each number,
  or establish that the econometric design is correct.
- Opus import validates structure, evidence freshness, and mappings. Explicit
  approval records a review decision but does not authenticate the reviewer or
  certify the theory.
- The writing linter enforces explicit patterns and evidence links; it does not
  replace substantive economist or journal review.
- The A/B harness freezes 32 cases but does not call models or establish that
  the new workflow outperforms the old one until paired outputs are scored.
- The vendored ARS snapshot contains inactive upstream scripts. EconOS does not
  execute them by default; reviewers should treat `vendor/` as source material.
