from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import TypeVar

from .common import Report, load_toml, sha256_file
from .provenance import (
    CONTRACT_RELATIVES,
    RESULTS_RELATIVE,
    configured_master_dofile,
    seal_results_manifest,
)
from .stata_syntax import logical_lines, referenced_dofiles


STATA_CANDIDATES = (
    "/Applications/Stata/StataMP.app/Contents/MacOS/stata-mp",
    "/Applications/StataNow/StataMP.app/Contents/MacOS/stata-mp",
    "/Applications/Stata/StataSE.app/Contents/MacOS/stata-se",
    "/Applications/Stata/StataBE.app/Contents/MacOS/stata-be",
    "stata-mp",
    "stata-se",
    "stata",
    "StataMP-64",
    "StataSE-64",
    "Stata-64",
)

LOG_ERROR_PATTERNS = (
    re.compile(r"^r\([1-9][0-9]*\);\s*$", re.MULTILINE),
    re.compile(r"(?:invalid syntax|conformability error|no observations)", re.IGNORECASE),
    re.compile(r"(?:command .+ is unrecognized|file .+ not found)", re.IGNORECASE),
)

RAW_PATH = re.compile(
    r"(?:^|[\"'\s(,=])(?:\.[\\/]+)*data[\\/]+(?:\.[\\/]+)*raw"
    r"(?:[\\/]+|[\"'\s),]|$)",
    re.IGNORECASE,
)
STATA_PREFIX = r"(?:(?:capture|cap|quietly|qui|noisily|noi)(?:\s*:\s*|[ \t]+))*"
RAW_WRITE_COMMAND = re.compile(
    rf"^\s*{STATA_PREFIX}(?:sa(?:v(?:e(?:o(?:l(?:d)?)?)?)?)?\b|exp(?:ort)?\b|"
    r"outf(?:i(?:l(?:e)?)?)?\b|outs(?:heet)?\b|"
    r"putexcel\s+set\b|putdocx\s+save\b|putpdf\s+save\b|"
    r"er(?:a(?:s(?:e)?)?)?\b|rm\b|file\s+open\b|cop(?:y)?\b|"
    r"postf(?:i(?:l(?:e)?)?)?\b|est(?:imates)?\s+sa(?:v(?:e)?)?\b|"
    r"gr(?:aph)?\s+(?:sa(?:v(?:e)?)?|exp(?:ort)?)\b|"
    r"collect\s+(?:sa(?:v(?:e)?)?|exp(?:ort)?)\b|frames\s+save\b|"
    r"xmlsave\b|translate\b|log\s+using\b)",
    re.IGNORECASE,
)
SAVING_OPTION = re.compile(r"\bsav(?:i(?:n(?:g)?)?)?\s*\(", re.IGNORECASE)
EXTERNAL_COMMAND = re.compile(
    rf"^\s*{STATA_PREFIX}(?:!|sh(?:e(?:l(?:l)?)?)?\b|un(?:i(?:x)?)?\b|win(?:e(?:x(?:e(?:c)?)?)?)?\b|"
    r"py(?:t(?:h(?:o(?:n)?)?)?)?\b|jav(?:a)?\b)",
    re.IGNORECASE,
)
SEMICOLON_DELIMITER = re.compile(r"^\s*#delimit\s+;\s*$", re.IGNORECASE)
WORKING_DIRECTORY_COMMAND = re.compile(
    rf"^\s*{STATA_PREFIX}(?:cd|chd(?:i(?:r)?)?)\b",
    re.IGNORECASE,
)
ABSOLUTE_PATH = re.compile(
    r"(?:^|[\"'\s(,=])(?:[A-Za-z]:[\\/]|~[\\/]|/(?![/*\s])|\\\\)",
    re.IGNORECASE,
)
PARENT_PATH = re.compile(
    r"(?:^|[\\/\"'\s(,=])\.\.(?:[\\/]|[\"'\s),]|$)",
    re.IGNORECASE,
)


def find_stata(explicit: str | None = None) -> str | None:
    candidates = [explicit, os.environ.get("ECONOS_STATA_BIN"), *STATA_CANDIDATES]
    for candidate in candidates:
        if not candidate:
            continue
        expanded = Path(candidate).expanduser()
        if expanded.is_file() and os.access(expanded, os.X_OK):
            return str(expanded)
        located = shutil.which(candidate)
        if located:
            return located
    return None


FileState = tuple[int, int, int, int]
ContentState = tuple[int, str]
SnapshotState = TypeVar("SnapshotState")


def _file_state(path: Path) -> FileState:
    stat = path.stat()
    return (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino)


def _content_state(path: Path) -> ContentState:
    return (path.stat().st_size, sha256_file(path))


def _path_snapshot(root: Path) -> dict[str, FileState]:
    snapshot: dict[str, FileState] = {}
    if not root.exists():
        return snapshot
    if root.is_file():
        return {root.name: _file_state(root)}
    for path in root.rglob("*"):
        if path.is_file():
            snapshot[str(path.relative_to(root))] = _file_state(path)
    return snapshot


def _raw_snapshot(project: Path) -> dict[str, FileState]:
    return _path_snapshot(project / "data/raw")


def _formal_code_snapshot(
    project: Path,
    entry_dofile: Path,
    audited_dofiles: list[Path],
) -> dict[str, ContentState]:
    project = project.resolve()
    dofiles_root = (project / "dofiles").resolve()
    snapshot = {
        f"dofiles/{path.relative_to(dofiles_root).as_posix()}": _content_state(path)
        for path in dofiles_root.rglob("*")
        if path.is_file()
    }
    for path in (entry_dofile, *audited_dofiles):
        resolved = path.resolve()
        relative = resolved.relative_to(project).as_posix()
        snapshot[relative] = _content_state(resolved)
    return snapshot


def _research_contract_snapshot(project: Path) -> dict[str, ContentState]:
    project = project.resolve()
    snapshot: dict[str, ContentState] = {}
    for relative in CONTRACT_RELATIVES:
        path = project / relative
        if path.is_file():
            snapshot[relative.as_posix()] = _content_state(path)
    return snapshot


def _configured_external_roots(project: Path, report: Report) -> list[Path]:
    config_path = project / "research.toml"
    if not config_path.is_file():
        return []
    try:
        config = load_toml(config_path)
    except (OSError, ValueError) as exc:
        report.add("error", "external_data_config", f"Cannot read external data roots: {exc}", config_path)
        return []

    configured: list[str] = []
    locations = (
        ("data.external_roots", config.get("data", {}).get("external_roots", [])),
        (
            "migration.external_data_roots",
            config.get("migration", {}).get("external_data_roots", []),
        ),
    )
    for location, values in locations:
        if not isinstance(values, list) or any(
            not isinstance(value, str) or not value.strip() for value in values
        ):
            report.add(
                "error",
                "external_data_config",
                f"{location} must be an array of non-empty paths.",
                config_path,
            )
            continue
        configured.extend(values)

    candidates: set[Path] = set()
    for value in configured:
        candidate = Path(value).expanduser()
        if not candidate.is_absolute():
            candidate = project / candidate
        candidates.add(candidate.resolve())

    roots: list[Path] = []
    for candidate in sorted(candidates, key=lambda path: (len(path.parts), str(path))):
        if any(candidate == root or candidate.is_relative_to(root) for root in roots):
            continue
        roots.append(candidate)

    for root in roots:
        if root == Path(root.anchor):
            report.add(
                "error",
                "external_data_root_scope",
                "The filesystem root cannot be declared as an external data root.",
                config_path,
            )
        elif root == project or project.is_relative_to(root):
            report.add(
                "error",
                "external_data_root_scope",
                "An external data root cannot contain the EconOS project directory.",
                root,
            )
        elif not root.exists():
            report.add(
                "error",
                "external_data_root_missing",
                "Declared external data root does not exist.",
                root,
            )
    report.metadata["external_data_roots"] = [str(root) for root in roots]
    return roots


def _external_snapshots(roots: list[Path]) -> dict[str, dict[str, FileState]]:
    return {str(root): _path_snapshot(root) for root in roots}


def _snapshot_changes(
    before: dict[str, SnapshotState],
    after: dict[str, SnapshotState],
) -> list[str]:
    changed = set(before) ^ set(after)
    changed.update(key for key in set(before) & set(after) if before[key] != after[key])
    return sorted(changed)


def _external_snapshot_changes(
    before: dict[str, dict[str, FileState]],
    after: dict[str, dict[str, FileState]],
) -> dict[str, list[str]]:
    changes: dict[str, list[str]] = {}
    for root in sorted(set(before) | set(after)):
        changed = _snapshot_changes(before.get(root, {}), after.get(root, {}))
        if changed:
            changes[root] = changed
    return changes


def _static_audit(
    dofile: Path,
    report: Report,
    *,
    allow_external_commands: bool = False,
) -> None:
    text = dofile.read_text(encoding="utf-8-sig", errors="replace")
    executable_lines = logical_lines(text)
    executable_text = "\n".join(line for _line_number, line in executable_lines)
    checks = {
        "version": re.compile(r"^\s*version\s+\d+", re.MULTILINE | re.IGNORECASE),
        "set_more_off": re.compile(r"^\s*set\s+more\s+off", re.MULTILINE | re.IGNORECASE),
        "set_varabbrev_off": re.compile(r"^\s*set\s+varabbrev\s+off", re.MULTILINE | re.IGNORECASE),
        "log_using": re.compile(r"\blog\s+using\b", re.IGNORECASE),
    }
    for code, pattern in checks.items():
        if not pattern.search(executable_text):
            report.add("error", f"stata_{code}", f"Do-file lacks required {code.replace('_', ' ')}.", dofile)
    for line_number, line in executable_lines:
        write_intent = RAW_WRITE_COMMAND.search(line) or SAVING_OPTION.search(line)
        if SEMICOLON_DELIMITER.match(line):
            report.add(
                "error",
                "stata_delimiter",
                "#delimit ; is not supported by the static auditor; use one command per line.",
                dofile,
                line_number,
            )
        if WORKING_DIRECTORY_COMMAND.search(line):
            report.add(
                "error",
                "stata_working_directory",
                "Formal do-files must keep the project root as the working directory.",
                dofile,
                line_number,
            )
        if EXTERNAL_COMMAND.search(line) and not allow_external_commands:
            report.add(
                "error",
                "stata_external_command",
                "Do-file invokes an external runtime; review it and opt in explicitly before execution.",
                dofile,
                line_number,
            )
        if write_intent and RAW_PATH.search(line):
            report.add(
                "error",
                "raw_data_write",
                "Do-file contains a command that may write into data/raw.",
                dofile,
                line_number,
            )
        if write_intent and (ABSOLUTE_PATH.search(line) or PARENT_PATH.search(line)):
            report.add(
                "error",
                "external_write_path",
                "Write commands must use project-relative paths that do not traverse to a parent directory.",
                dofile,
                line_number,
            )
    if ABSOLUTE_PATH.search(executable_text):
        report.add("warning", "absolute_path", "Do-file contains a machine-specific absolute path.", dofile)


def _audit_referenced_dofiles(
    project: Path,
    root: Path,
    report: Report,
    *,
    allow_external_commands: bool = False,
) -> list[Path]:
    audited: list[Path] = []
    pending = [root]
    seen = {root.resolve()}
    while pending:
        current = pending.pop()
        text = current.read_text(encoding="utf-8-sig", errors="replace")
        for reference_text in referenced_dofiles(text):
            reference = Path(reference_text)
            candidate = reference if reference.is_absolute() else project / reference
            candidate = candidate.resolve()
            try:
                candidate.relative_to(project)
            except ValueError:
                report.add(
                    "error",
                    "external_stage_dofile",
                    f"Referenced do-file is outside the project: {reference}",
                    current,
                )
                continue
            if candidate in seen:
                continue
            if not candidate.is_file():
                if any(marker in reference_text for marker in ("`", "'", "$")):
                    report.add(
                        "error",
                        "dynamic_stage_dofile",
                        f"Dynamic do-file reference cannot be resolved for audit: {reference}",
                        current,
                    )
                else:
                    report.add(
                        "error",
                        "missing_stage_dofile",
                        f"Referenced do-file must exist before the formal audit: {reference}",
                        current,
                    )
                continue
            seen.add(candidate)
            _static_audit(
                candidate,
                report,
                allow_external_commands=allow_external_commands,
            )
            audited.append(candidate)
            pending.append(candidate)
    return audited


def _changed_files(
    root: Path,
    before: dict[str, FileState],
    after: dict[str, FileState],
) -> list[Path]:
    return [
        root / relative
        for relative in _snapshot_changes(before, after)
        if (root / relative).is_file()
    ]


def _audit_logs(log_paths: list[Path], report: Report) -> None:
    if not log_paths:
        report.add("error", "stata_log_missing", "Stata run produced no fresh text log.")
        return
    for log_path in log_paths:
        text = log_path.read_text(encoding="utf-8-sig", errors="replace")
        for pattern in LOG_ERROR_PATTERNS:
            match = pattern.search(text)
            if match:
                line = text[: match.start()].count("\n") + 1
                report.add(
                    "error",
                    "stata_log_error",
                    f"Stata log contains an error marker: {match.group(0).strip()}",
                    log_path,
                    line,
                )


def run_stata(
    project: Path,
    dofile: Path,
    *,
    binary: str | None = None,
    timeout: int = 1800,
    allow_external_commands: bool = False,
    seal_results: bool = False,
) -> Report:
    project = project.resolve()
    dofile = dofile if dofile.is_absolute() else project / dofile
    dofile = dofile.resolve()
    report = Report(metadata={"project": str(project), "dofile": str(dofile)})
    if not project.is_dir():
        report.add("error", "missing_project", "Project directory does not exist.", project)
        return report
    if not dofile.is_file():
        report.add("error", "missing_dofile", "Stata do-file does not exist.", dofile)
        return report
    try:
        dofile.relative_to(project)
    except ValueError:
        report.add("error", "external_dofile", "Do-file must be inside the project.", dofile)
        return report

    _static_audit(
        dofile,
        report,
        allow_external_commands=allow_external_commands,
    )
    audited_stages = _audit_referenced_dofiles(
        project,
        dofile,
        report,
        allow_external_commands=allow_external_commands,
    )
    report.metadata["audited_stage_dofiles"] = [str(path) for path in audited_stages]
    external_roots = _configured_external_roots(project, report)
    if report.errors:
        return report
    stata = find_stata(binary)
    if not stata:
        report.add(
            "error",
            "stata_not_found",
            "Stata was not found. Set ECONOS_STATA_BIN or pass --stata-bin.",
        )
        return report

    try:
        raw_before = _raw_snapshot(project)
        external_before = _external_snapshots(external_roots)
        formal_code_before = _formal_code_snapshot(project, dofile, audited_stages)
        contracts_before = _research_contract_snapshot(project)
        logs_before = _path_snapshot(project / "logs")
        outputs_before = _path_snapshot(project / "output")
        results_path = project / RESULTS_RELATIVE
        results_before = _file_state(results_path) if results_path.is_file() else None
        root_transcript = project / f"{dofile.stem}.log"
        transcript_before = _file_state(root_transcript) if root_transcript.is_file() else None
    except OSError as exc:
        report.add(
            "error",
            "external_data_snapshot",
            f"Cannot snapshot protected data before Stata execution: {exc}",
        )
        return report
    command = [stata, "-b", "do", str(dofile.relative_to(project))]
    completed: subprocess.CompletedProcess[str] | None = None
    try:
        completed = subprocess.run(
            command,
            cwd=project,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        report.add("error", "stata_timeout", str(exc), dofile)
    except OSError as exc:
        report.add("error", "stata_execution", str(exc), dofile)

    try:
        raw_after = _raw_snapshot(project)
        external_after = _external_snapshots(external_roots)
        formal_code_after = _formal_code_snapshot(project, dofile, audited_stages)
        contracts_after = _research_contract_snapshot(project)
        logs_after = _path_snapshot(project / "logs")
        outputs_after = _path_snapshot(project / "output")
        results_after = _file_state(results_path) if results_path.is_file() else None
        transcript_after = _file_state(root_transcript) if root_transcript.is_file() else None
    except OSError as exc:
        report.add(
            "error",
            "external_data_snapshot",
            f"Cannot snapshot protected data after Stata execution: {exc}",
        )
        raw_after = {}
        external_after = {}
        formal_code_after = formal_code_before
        contracts_after = contracts_before
        logs_after = logs_before
        outputs_after = outputs_before
        results_after = results_before
        transcript_after = transcript_before

    raw_changes = _snapshot_changes(raw_before, raw_after)
    if raw_changes:
        report.add(
            "error",
            "raw_data_changed",
            f"Raw data changed during the Stata run: {', '.join(raw_changes[:10])}",
            project / "data/raw",
        )

    external_changes = _external_snapshot_changes(external_before, external_after)
    for root, changed in external_changes.items():
        report.add(
            "error",
            "external_data_changed",
            f"External input changed during the Stata run: {', '.join(changed[:10])}",
            root,
        )

    formal_code_changes = _snapshot_changes(formal_code_before, formal_code_after)
    if formal_code_changes:
        report.add(
            "error",
            "formal_code_changed",
            "Formal do-files changed during execution and cannot be sealed: "
            + ", ".join(formal_code_changes[:10]),
            project / "dofiles",
        )

    contract_changes = _snapshot_changes(contracts_before, contracts_after)
    if contract_changes:
        report.add(
            "error",
            "research_contract_changed",
            "Research contracts changed during execution and cannot be sealed: "
            + ", ".join(contract_changes[:10]),
            project,
        )

    fresh_logs = _changed_files(project / "logs", logs_before, logs_after)
    if transcript_after is not None and transcript_after != transcript_before:
        fresh_logs.append(root_transcript)
    if fresh_logs or completed is not None:
        _audit_logs(sorted(set(fresh_logs)), report)
    if completed is not None and completed.returncode != 0:
        report.add(
            "error",
            "stata_exit",
            f"Stata exited with code {completed.returncode}.",
            dofile,
        )
    report.metadata.update(
        {
            "stata_binary": stata,
            "command": command,
            "exit_code": completed.returncode if completed is not None else None,
            "allow_external_commands": allow_external_commands,
            "logs": [str(path) for path in sorted(set(fresh_logs))],
            "outputs": [
                str(path)
                for path in _changed_files(project / "output", outputs_before, outputs_after)
            ],
            "stdout_tail": completed.stdout[-2000:] if completed is not None else "",
            "stderr_tail": completed.stderr[-2000:] if completed is not None else "",
            "raw_data_unchanged": not raw_changes,
            "external_data_unchanged": not external_changes,
            "external_data_changes": external_changes,
            "formal_code_unchanged": not formal_code_changes,
            "research_contracts_unchanged": not contract_changes,
            "seal_results_requested": seal_results,
            "result_ledger_rewritten": results_after is not None and results_after != results_before,
        }
    )
    if seal_results and not report.errors:
        try:
            manifest_path = seal_results_manifest(
                project,
                entry_dofile=dofile,
                audited_dofiles=audited_stages,
                fresh_logs=sorted(set(fresh_logs)),
                stata_binary=Path(stata).resolve(),
                command_arguments=["-b", "do", str(dofile.relative_to(project))],
                allow_external_commands=allow_external_commands,
                ledger_rewritten_during_run=(
                    results_after is not None and results_after != results_before
                ),
                raw_data_unchanged=not raw_changes,
                external_data_unchanged=not external_changes,
                formal_code_unchanged=not formal_code_changes,
                research_contracts_unchanged=not contract_changes,
            )
            report.metadata["results_manifest"] = str(manifest_path)
        except (OSError, UnicodeError, ValueError) as exc:
            report.add(
                "error",
                "results_manifest_seal",
                str(exc),
                project / RESULTS_RELATIVE,
            )
    return report


def run_pipeline(
    project: Path,
    *,
    binary: str | None = None,
    timeout: int = 1800,
    allow_external_commands: bool = False,
) -> Report:
    project = project.resolve()
    try:
        master = configured_master_dofile(project)
    except (OSError, ValueError) as exc:
        report = Report(metadata={"project": str(project)})
        report.add(
            "error",
            "pipeline_master",
            f"Cannot resolve the configured master do-file: {exc}",
            project / "research.toml",
        )
        return report
    return run_stata(
        project,
        master,
        binary=binary,
        timeout=timeout,
        allow_external_commands=allow_external_commands,
        seal_results=True,
    )
