# Explicit specification-search route

Use only when the user explicitly asks to compare transformations, proxies,
samples, specifications, or compatible estimators under a fixed research
question. Read the installed xianzhu skill and only the references required for
the declared candidate set.

## Search contract

Before execution, record the search target, theoretical support, fixed baseline,
candidate transformations, candidate methods, candidate samples, ordering, and
stopping condition in `spec-search-plan.toml`. Do not add candidates in response
to interim p-values.

Change one dimension at a time unless the plan explains why a joint comparison
is identified. Try defensible transformations of the current measure before
requesting an alternative measure. New indicators require literature, a data
dictionary, or an approved project definition.

## Audit trail

Append every attempted candidate to `spec-search.csv`, including failures and
errors. Rank recommendations by meaning, identification fit, direction/stability,
and precision. Statistical significance is never the sole promotion criterion.

Promote a selected result by rebuilding it in a numbered formal-stage do-file
and wiring it into `00_master.do`. Keep the complete search under
`explorations/` and outside the formal chain.
