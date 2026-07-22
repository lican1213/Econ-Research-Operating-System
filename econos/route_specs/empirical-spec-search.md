# Explicit specification-search route

Use this route only when the user explicitly asks to compare transformations, proxies,
samples, specifications, or compatible estimators under a fixed research question.
Read the installed xianzhu skill and only the references needed for the declared
candidate set.

Before execution, record the target, theoretical support, fixed baseline, candidate
transformations, methods, samples, ordering, and stopping condition in
`spec-search-plan.toml`. Freeze the plan before a confirmation run. Do not add
candidates in response to interim p-values.

Change one dimension at a time unless the plan explains why a joint comparison is
identified. Prefer defensible transformations of the current measure before asking
for a new indicator. New indicators require literature, a data dictionary, or an
approved project definition.

Append every attempted candidate to `spec-search.csv`, including failures and errors.
Rank recommendations by meaning, identification fit, direction and stability, and
precision. Statistical significance is never the sole promotion criterion.

Promote a selected result only by rebuilding it in a numbered formal do-file and
rerunning `00_master.do`. Keep the complete search under `explorations/`.
