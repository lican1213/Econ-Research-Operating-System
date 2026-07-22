# Section drafting route

Draft or revise only the requested section. Read its `paper-spine.toml` entry,
linked claims, empirical result IDs, citations, and the writing style profile.

Use evidence-calibrated confidence:

- supported evidence: direct declarative wording;
- suggestive evidence: one qualifier at most;
- unsupported claim: omit it or keep it explicitly outside the manuscript;
- null result: state that statistical support was not found.

Do not distribute generic caveats through every paragraph. Keep real scope
boundaries concise and place general limitations in the designated section.
Do not import reviewer speculation into the manuscript unless it changes a
claim, method, or documented limitation.

Each subsection may use at most three sentence-initial enumerative markers.
Every empirical finding sentence, including null findings and sentences without
a lead phrase such as “本文发现”, must match a `claims.jsonl` record. Authorial
findings require a linked formal result rather than citation support alone.
Run `econos lint-writing` before marking the section complete.
