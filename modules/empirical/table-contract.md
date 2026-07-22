# Three-line table contract

Tables are views of `results.csv`; they are not independent numerical sources.
`table-profile.toml` selects table/column IDs, row order, labels, precision,
stars, statistics, and notes.

The renderer computes significance stars from numeric p-values. It must not
accept manually starred coefficients. DOCX uses only a top rule, header-bottom
rule, and final bottom rule; no vertical rules. LaTeX uses `booktabs` commands.

Before delivery, validate result IDs, column order, fixed-effect labels,
observations, notes, and source provenance. Render the DOCX to PDF when
LibreOffice is available and inspect pagination and width.

The result ledger must also preserve confidence intervals and an explicit
economic-magnitude interpretation with units. These fields feed prose and the
Opus handoff even when they are not printed as separate table rows.

Treat DOCX, LaTeX, and the manifest as deterministic outputs. PDF is a visual
preview because LibreOffice may embed conversion-time metadata; inspect its
layout, but do not use the PDF hash as numerical provenance.
