from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable

from .common import (
    Report,
    load_csv,
    load_toml,
    sha256_file,
    sha256_json,
    write_json,
)


RESULTS_RELATIVE = Path("artifacts/empirical/results.csv")
MANIFEST_RELATIVE = Path("artifacts/empirical/results.manifest.json")
TRUST_BOUNDARY = (
    "This manifest makes post-run edits detectable. It does not authenticate the analyst, "
    "prove that the do-files estimate the intended model, or replace independent replication."
)


def configured_master_dofile(project: Path) -> Path:
    project = project.resolve()
    config = load_toml(project / "research.toml")
    paths = config.get("paths", {})
    if not isinstance(paths, dict):
        raise ValueError("research.toml [paths] must be a table")
    value = paths.get("master_dofile", "dofiles/00_master.do")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("research.toml paths.master_dofile must be a non-empty string")
    relative = Path(value)
    if relative.is_absolute():
        raise ValueError("research.toml paths.master_dofile must be project-relative")
    resolved = (project / relative).resolve()
    if not resolved.is_relative_to((project / "dofiles").resolve()):
        raise ValueError("research.toml paths.master_dofile must stay inside dofiles/")
    return resolved


def _project_relative(project: Path, path: Path) -> str:
    resolved = path.resolve()
    if not resolved.is_relative_to(project):
        raise ValueError(f"artifact is outside the project: {path}")
    return resolved.relative_to(project).as_posix()


def _artifact_entry(project: Path, path: Path) -> dict[str, Any]:
    resolved = path.resolve()
    relative = _project_relative(project, resolved)
    if not resolved.is_file():
        raise ValueError(f"provenance artifact does not exist: {relative}")
    return {
        "path": relative,
        "sha256": sha256_file(resolved),
        "size": resolved.stat().st_size,
    }


def _formal_rows(project: Path) -> list[dict[str, str]]:
    rows = load_csv(project / RESULTS_RELATIVE)
    return [row for row in rows if row.get("status") == "formal"]


def seal_results_manifest(
    project: Path,
    *,
    entry_dofile: Path,
    audited_dofiles: Iterable[Path],
    fresh_logs: Iterable[Path],
    stata_binary: Path,
    command_arguments: list[str],
    allow_external_commands: bool,
    ledger_rewritten_during_run: bool,
    raw_data_unchanged: bool,
    external_data_unchanged: bool,
) -> Path:
    project = project.resolve()
    results_path = project / RESULTS_RELATIVE
    if not results_path.is_file():
        raise ValueError("formal pipeline did not create artifacts/empirical/results.csv")
    if not ledger_rewritten_during_run:
        raise ValueError("formal pipeline did not freshly rewrite the result ledger")
    if not raw_data_unchanged or not external_data_unchanged:
        raise ValueError("protected data changed; the result ledger cannot be sealed")

    formal_rows = _formal_rows(project)
    if not formal_rows:
        raise ValueError("formal pipeline produced no rows with status='formal'")

    try:
        configured_master = configured_master_dofile(project)
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot resolve the configured master do-file: {exc}") from exc
    if entry_dofile.resolve() != configured_master:
        raise ValueError("only the configured master do-file can seal formal results")

    dofile_paths = {entry_dofile.resolve(), *(path.resolve() for path in audited_dofiles)}
    if any(not path.is_relative_to(project / "dofiles") for path in dofile_paths):
        raise ValueError("a formal run references a do-file outside dofiles/")
    logs_root = (project / "logs").resolve()
    log_paths = {
        path.resolve()
        for path in fresh_logs
        if path.resolve().is_relative_to(logs_root)
    }
    dofile_entries = [_artifact_entry(project, path) for path in sorted(dofile_paths)]
    log_entries = [_artifact_entry(project, path) for path in sorted(log_paths)]
    dofile_relatives = {str(entry["path"]) for entry in dofile_entries}
    log_relatives = {str(entry["path"]) for entry in log_entries}
    formal_roots = tuple(
        (project / f"dofiles/0{stage}_{name}").resolve()
        for stage, name in (
            (1, "clean"),
            (2, "construct"),
            (3, "analysis"),
            (4, "output"),
        )
    )

    for row in formal_rows:
        result_id = row.get("result_id", "")
        source_do = row.get("source_do", "").strip()
        source_log = row.get("source_log", "").strip()
        if source_do not in dofile_relatives:
            raise ValueError(
                f"formal result {result_id!r} does not reference a do-file audited in this run"
            )
        source_do_path = (project / source_do).resolve()
        if not any(
            source_do_path == root or source_do_path.is_relative_to(root)
            for root in formal_roots
        ):
            raise ValueError(
                f"formal result {result_id!r} source_do is outside the numbered formal stages"
            )
        if source_log not in log_relatives:
            raise ValueError(
                f"formal result {result_id!r} does not reference a log freshly written in this run"
            )

    binary_entry = {
        "name": stata_binary.name,
        "sha256": sha256_file(stata_binary),
        "size": stata_binary.stat().st_size,
    }
    normalized_command = {
        "binary": binary_entry,
        "arguments": command_arguments,
    }
    manifest = {
        "format_version": 1,
        "kind": "econos.stata.formal-results",
        "sealed_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "run": {
            "status": "success",
            "entry_dofile": _project_relative(project, entry_dofile),
            "dofiles": dofile_entries,
            "logs": log_entries,
            "command": normalized_command,
            "command_sha256": sha256_json(normalized_command),
            "allow_external_commands": allow_external_commands,
            "ledger_rewritten_during_run": True,
            "raw_data_unchanged": True,
            "external_data_unchanged": True,
        },
        "ledger": {
            **_artifact_entry(project, results_path),
            "formal_result_ids": sorted(row.get("result_id", "") for row in formal_rows),
            "data_fingerprints": sorted(
                {row.get("data_fingerprint", "") for row in formal_rows}
            ),
        },
        "trust_boundary": TRUST_BOUNDARY,
    }
    manifest_path = project / MANIFEST_RELATIVE
    write_json(manifest_path, manifest)
    return manifest_path


def _safe_artifact_path(
    project: Path,
    value: Any,
    *,
    allowed_root: Path | None = None,
) -> Path | None:
    if not isinstance(value, str) or not value.strip():
        return None
    relative = Path(value)
    if relative.is_absolute():
        return None
    resolved = (project / relative).resolve()
    if not resolved.is_relative_to(project):
        return None
    if allowed_root is not None and not resolved.is_relative_to(allowed_root.resolve()):
        return None
    return resolved


def _verify_entries(
    project: Path,
    entries: Any,
    *,
    allowed_root: Path | None,
    code: str,
    report: Report,
) -> dict[str, dict[str, Any]]:
    verified: dict[str, dict[str, Any]] = {}
    if not isinstance(entries, list):
        report.add("error", code, "Manifest artifact entries must be an array.")
        return verified
    for entry in entries:
        if not isinstance(entry, dict):
            report.add("error", code, "Manifest artifact entry must be an object.")
            continue
        relative = entry.get("path")
        path = _safe_artifact_path(project, relative, allowed_root=allowed_root)
        if path is None:
            report.add("error", code, f"Manifest contains an unsafe artifact path: {relative!r}")
            continue
        relative_text = str(relative)
        if relative_text in verified:
            report.add("error", code, f"Manifest repeats artifact path: {relative_text}")
            continue
        verified[relative_text] = entry
        if not path.is_file():
            report.add("error", code, "Manifest artifact is missing.", path)
            continue
        expected_hash = entry.get("sha256")
        expected_size = entry.get("size")
        if not isinstance(expected_hash, str) or sha256_file(path) != expected_hash:
            report.add("error", code, "Manifest artifact hash no longer matches.", path)
        if not isinstance(expected_size, int) or path.stat().st_size != expected_size:
            report.add("error", code, "Manifest artifact size no longer matches.", path)
    return verified


def verify_results_manifest(
    project: Path,
    *,
    rows: list[dict[str, str]] | None = None,
    required: bool = True,
) -> Report:
    project = project.resolve()
    manifest_path = project / MANIFEST_RELATIVE
    results_path = project / RESULTS_RELATIVE
    report = Report(
        metadata={
            "results_manifest": str(manifest_path),
            "tamper_evident": False,
            "producer_authenticated": False,
            "trust_boundary": TRUST_BOUNDARY,
        }
    )
    try:
        result_rows = rows if rows is not None else load_csv(results_path)
    except (OSError, UnicodeError, ValueError) as exc:
        report.add("error", "results_manifest_ledger", str(exc), results_path)
        return report
    formal_rows = [row for row in result_rows if row.get("status") == "formal"]
    if not formal_rows:
        return report
    if not manifest_path.is_file():
        report.add(
            "error" if required else "warning",
            "results_manifest_missing",
            "Formal results are not bound to a successful econos run-pipeline execution.",
            manifest_path,
        )
        return report
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        report.add("error", "results_manifest_invalid", str(exc), manifest_path)
        return report
    if not isinstance(manifest, dict) or manifest.get("format_version") != 1:
        report.add(
            "error",
            "results_manifest_invalid",
            "Result manifest must be a format_version=1 object.",
            manifest_path,
        )
        return report
    if manifest.get("kind") != "econos.stata.formal-results":
        report.add("error", "results_manifest_invalid", "Unexpected manifest kind.", manifest_path)
    if manifest.get("trust_boundary") != TRUST_BOUNDARY:
        report.add("error", "results_manifest_invalid", "Manifest trust boundary was changed.", manifest_path)
    sealed_at = manifest.get("sealed_at")
    try:
        if not isinstance(sealed_at, str):
            raise ValueError
        datetime.fromisoformat(sealed_at.replace("Z", "+00:00"))
    except ValueError:
        report.add("error", "results_manifest_invalid", "Manifest sealed_at is not an ISO timestamp.", manifest_path)

    run = manifest.get("run")
    ledger = manifest.get("ledger")
    if not isinstance(run, dict) or not isinstance(ledger, dict):
        report.add("error", "results_manifest_invalid", "Manifest lacks run or ledger objects.", manifest_path)
        return report
    for key in (
        "ledger_rewritten_during_run",
        "raw_data_unchanged",
        "external_data_unchanged",
    ):
        if run.get(key) is not True:
            report.add("error", "results_manifest_run", f"Manifest run.{key} must be true.", manifest_path)
    if run.get("status") != "success":
        report.add("error", "results_manifest_run", "Manifest does not record a successful run.", manifest_path)
    if run.get("allow_external_commands") is True:
        report.add(
            "warning",
            "results_manifest_external_commands",
            "The sealed run explicitly allowed external runtime commands; review that code boundary.",
            manifest_path,
        )

    ledger_path = _safe_artifact_path(project, ledger.get("path"))
    if ledger_path != results_path.resolve():
        report.add("error", "results_manifest_ledger", "Manifest points to the wrong result ledger.", manifest_path)
    elif not ledger_path.is_file():
        report.add("error", "results_manifest_ledger", "Manifest result ledger is missing.", ledger_path)
    else:
        if ledger.get("sha256") != sha256_file(ledger_path):
            report.add("error", "results_manifest_ledger", "Result ledger changed after the sealed Stata run.", ledger_path)
        if ledger.get("size") != ledger_path.stat().st_size:
            report.add("error", "results_manifest_ledger", "Result ledger size changed after the sealed Stata run.", ledger_path)

    expected_ids = sorted(row.get("result_id", "") for row in formal_rows)
    if ledger.get("formal_result_ids") != expected_ids:
        report.add("error", "results_manifest_ids", "Formal result IDs do not match the sealed run.", manifest_path)
    expected_fingerprints = sorted({row.get("data_fingerprint", "") for row in formal_rows})
    if ledger.get("data_fingerprints") != expected_fingerprints:
        report.add("error", "results_manifest_fingerprint", "Data fingerprints do not match the sealed run.", manifest_path)

    dofiles = _verify_entries(
        project,
        run.get("dofiles"),
        allowed_root=project / "dofiles",
        code="results_manifest_dofile",
        report=report,
    )
    logs = _verify_entries(
        project,
        run.get("logs"),
        allowed_root=project / "logs",
        code="results_manifest_log",
        report=report,
    )
    for row in formal_rows:
        if row.get("source_do", "") not in dofiles:
            report.add(
                "error",
                "results_manifest_source_do",
                f"Formal result {row.get('result_id')!r} source_do is absent from the sealed run.",
                manifest_path,
            )
        if row.get("source_log", "") not in logs:
            report.add(
                "error",
                "results_manifest_source_log",
                f"Formal result {row.get('result_id')!r} source_log is absent from the sealed run.",
                manifest_path,
            )

    command = run.get("command")
    if not isinstance(command, dict) or run.get("command_sha256") != sha256_json(command):
        report.add("error", "results_manifest_command", "Stata command record is malformed or changed.", manifest_path)

    entry_path = _safe_artifact_path(
        project,
        run.get("entry_dofile"),
        allowed_root=project / "dofiles",
    )
    try:
        expected_master = configured_master_dofile(project)
    except (OSError, ValueError):
        expected_master = None
    if entry_path is None or expected_master is None or entry_path != expected_master:
        report.add("error", "results_manifest_entry", "Sealed run did not use the configured master do-file.", manifest_path)

    if not report.errors:
        report.metadata["tamper_evident"] = True
        report.metadata["formal_result_count"] = len(formal_rows)
        report.metadata["manifest_sha256"] = sha256_file(manifest_path)
    return report


def require_results_manifest(
    project: Path,
    *,
    rows: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    report = verify_results_manifest(project, rows=rows, required=True)
    if report.errors:
        detail = "; ".join(f"{issue.code}: {issue.message}" for issue in report.errors)
        raise ValueError(detail)
    manifest_path = project.resolve() / MANIFEST_RELATIVE
    if not manifest_path.is_file():
        raise ValueError("results manifest is missing")
    value = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("results manifest is not an object")
    return value
