from __future__ import annotations

import re


DOFILE_COMMAND = re.compile(
    r"^\s*(?:(?:capture|cap|quietly|qui|noisily|noi)(?:\s*:\s*|[ \t]+))*"
    r"(?:do|ru(?:n)?|inc(?:l(?:u(?:d(?:e)?)?)?)?)\s+"
    r"(?P<path>\"[^\"]+\"|'[^']+'|[^\s,]+)(?:\s|,|$)",
    re.IGNORECASE,
)
DOFILE_MACRO_ASSIGNMENT = re.compile(
    r"^\s*(?:local|global)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s+(?P<value>.+)$",
    re.IGNORECASE,
)
FOREACH_LOCAL_LIST = re.compile(
    r"^\s*foreach\s+(?P<item>[A-Za-z_][A-Za-z0-9_]*)\s+of\s+local\s+"
    r"(?P<source>[A-Za-z_][A-Za-z0-9_]*)\b",
    re.IGNORECASE,
)
PURE_MACRO_REFERENCE = re.compile(
    r"^(?:`(?P<local>[A-Za-z_][A-Za-z0-9_]*)'|\$(?:\{(?P<braced>[A-Za-z_][A-Za-z0-9_]*)\}|"
    r"(?P<global>[A-Za-z_][A-Za-z0-9_]*)))$"
)
QUOTED_DOFILE_LITERAL = re.compile(r"(?:\"(?P<double>[^\"]+\.do)\"|'(?P<single>[^']+\.do)')", re.IGNORECASE)


def _without_block_comments(text: str) -> str:
    output: list[str] = []
    index = 0
    in_block = False
    in_quote = False
    while index < len(text):
        pair = text[index : index + 2]
        character = text[index]
        if in_block:
            if pair == "*/":
                output.extend("  ")
                index += 2
                in_block = False
            else:
                output.append("\n" if character == "\n" else " ")
                index += 1
            continue
        if character == '"':
            in_quote = not in_quote
            output.append(character)
            index += 1
            continue
        if not in_quote and pair == "/*":
            output.extend("  ")
            index += 2
            in_block = True
            continue
        output.append(character)
        index += 1
    return "".join(output)


def _line_comment(line: str) -> tuple[str, bool]:
    in_quote = False
    index = 0
    while index < len(line):
        character = line[index]
        if character == '"':
            in_quote = not in_quote
            index += 1
            continue
        if not in_quote and line.startswith("///", index):
            return line[:index], True
        if not in_quote and line.startswith("//", index):
            return line[:index], False
        index += 1
    return line, False


def logical_lines(text: str) -> list[tuple[int, str]]:
    """Return executable Stata logical lines with their first physical line number."""

    physical_lines = _without_block_comments(text).splitlines()
    logical: list[tuple[int, str]] = []
    buffer = ""
    start_line = 1
    for line_number, physical in enumerate(physical_lines, 1):
        if not buffer and physical.lstrip().startswith("*"):
            continue
        content, continued = _line_comment(physical)
        if not buffer:
            start_line = line_number
        buffer = f"{buffer} {content.strip()}".strip()
        if continued:
            continue
        if buffer:
            logical.append((start_line, buffer))
        buffer = ""
    if buffer:
        logical.append((start_line, buffer))
    return logical


def referenced_dofiles(text: str) -> list[str]:
    lines = logical_lines(text)
    static_macros: dict[str, list[str]] = {}
    for _line_number, line in lines:
        assignment = DOFILE_MACRO_ASSIGNMENT.match(line)
        if not assignment:
            continue
        values = [
            match.group("double") or match.group("single")
            for match in QUOTED_DOFILE_LITERAL.finditer(assignment.group("value"))
        ]
        if values:
            static_macros.setdefault(assignment.group("name"), []).extend(values)

    loop_macros: dict[str, list[str]] = {}
    for _line_number, line in lines:
        loop = FOREACH_LOCAL_LIST.match(line)
        if loop and loop.group("source") in static_macros:
            loop_macros[loop.group("item")] = static_macros[loop.group("source")]

    references: list[str] = []
    for _line_number, line in lines:
        match = DOFILE_COMMAND.match(line)
        if match:
            path = match.group("path")
            if len(path) >= 2 and path[0] == path[-1] and path[0] in {"\"", "'"}:
                path = path[1:-1]
            macro = PURE_MACRO_REFERENCE.fullmatch(path)
            macro_name = next((value for value in macro.groups() if value), None) if macro else None
            if macro_name in loop_macros:
                references.extend(loop_macros[macro_name])
                continue
            if macro_name in static_macros:
                references.extend(static_macros[macro_name])
                continue
            if "`" not in path and "'" not in path and not path.lower().endswith(".do"):
                path = f"{path}.do"
            references.append(path)
            continue
        assignment = DOFILE_MACRO_ASSIGNMENT.match(line)
        if assignment:
            references.extend(
                value
                for value in (
                    match.group("double") or match.group("single")
                    for match in QUOTED_DOFILE_LITERAL.finditer(assignment.group("value"))
                )
                if value.replace("\\", "/").startswith("dofiles/")
            )
    return list(dict.fromkeys(references))
