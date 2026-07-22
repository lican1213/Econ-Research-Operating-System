# Final submission completeness route

Run only after the requested manuscript is substantively complete. This route
audits; it does not silently rewrite the paper.

Run strict project validation and writing lint, then verify that every printed
number maps to a formal result, every empirical finding maps to `claims.jsonl`,
every citation key exists and has the required verification status, the theory
section is no longer `external_pending`, and the rendered tables match their
manifests. Inspect the final DOCX/PDF rather than trusting source files alone.

Report blocking defects separately from bounded production fixes and optional
polish. Do not mark the submission complete while any provenance, citation,
causal-language, theory-pending, structure-marker, table-render, or formatting
gate fails.
