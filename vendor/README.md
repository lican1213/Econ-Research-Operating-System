# Upstream boundary

`vendor/` is a provenance boundary, not a prompt library. Normal empirical and
writing tasks must not read vendored repositories.

The lock file records upstream URLs, revisions, local availability, and license
status. Keep full upstream checkouts in the ignored directories named there.
Curated project playbooks are independently written adapters; do not silently
copy upstream prompts into them.

ARS is licensed CC BY-NC 4.0. Redistribution or commercial use must comply with
that license and preserve attribution. The codex-stata license must be recorded
before any of its source is redistributed. When license metadata is absent or
unclear, keep it as an external checkout and distribute only this adapter.

At pinned commit `89559254db74eaabb4e7b224c338c31454c2f027`, codex-stata has
no LICENSE file. Its local checkout is therefore inspectable and usable by its
owner, but this project does not redistribute or adapt its source.

`vendor/academic-research-skills-codex/` is a complete `git archive` snapshot of
the ARS pinned commit's tracked tree. It contains no `.git` history, caches, or
untracked manuscripts from the source checkout. Normal routes still must not
load this directory; `vendor/ars-selection.toml` is the default selection map.
