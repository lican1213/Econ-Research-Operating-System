# Project templates

The canonical installable template is packaged under
`econos/templates/project/`. Use `econos init <target>` rather than copying
files manually so empty ledgers and required directories are created correctly.
Route instructions are packaged under `econos/route_specs/` and are materialized
one at a time into the initialized project with `econos route`.

The installable template includes pre-existing no-op files for every numbered
Stata stage. Replace their contents in place; a formal run rejects missing or
runtime-generated stages.
