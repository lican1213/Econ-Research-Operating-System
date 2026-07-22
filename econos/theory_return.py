from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .common import (
    Report,
    load_toml,
    parse_bibtex_keys,
    sha256_file,
    write_json,
    write_text,
)
from .provenance import MANIFEST_RELATIVE, require_results_manifest


RETURN_RELATIVE = Path("artifacts/theory/opus-return.json")
MANUSCRIPT_RELATIVE = Path("artifacts/theory/theory-and-hypotheses.md")
STATUS_RELATIVE = Path("artifacts/research/theory-status.toml")
EVIDENCE_RELATIVE = Path("handoff/opus_evidence.json")
MAX_RETURN_JSON = 5 * 1024 * 1024
MAX_THEORY_MARKDOWN = 10 * 1024 * 1024
THEORY_STATUSES = {"external_pending", "imported_unreviewed", "approved"}
RELATIONSHIPS = {"consistent", "mixed", "inconsistent", "not_tested"}
TEST_STATUSES = {"tested", "not_tested"}


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _nonempty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _string_array(
    value: Any,
    *,
    field: str,
    report: Report,
    path: Path,
) -> list[str]:
    if not isinstance(value, list) or any(not _nonempty_string(item) for item in value):
        report.add("error", "theory_return_schema", f"{field} must be an array of non-empty strings.", path)
        return []
    return [str(item).strip() for item in value]


def _object_array(
    value: Any,
    *,
    field: str,
    report: Report,
    path: Path,
) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not value or any(not isinstance(item, dict) for item in value):
        report.add("error", "theory_return_schema", f"{field} must be a non-empty array of objects.", path)
        return []
    return list(value)


def validate_theory_return_value(
    value: Any,
    *,
    evidence: dict[str, Any],
    bibliography_keys: set[str],
    path: Path,
) -> Report:
    report = Report(metadata={"theory_return": str(path)})
    if not isinstance(value, dict) or value.get("format_version") != 1:
        report.add("error", "theory_return_schema", "Theory return must be a format_version=1 object.", path)
        return report
    if not _nonempty_string(value.get("model")):
        report.add("error", "theory_return_model", "Theory return must identify the external model.", path)
    if not _nonempty_string(value.get("evidence_sha256")):
        report.add("error", "theory_return_evidence", "Theory return must echo evidence_sha256.", path)
    theory = value.get("theory")
    if not isinstance(theory, dict):
        report.add("error", "theory_return_schema", "Theory return lacks a theory object.", path)
        return report
    for field in ("benchmark_model", "mechanism"):
        if not _nonempty_string(theory.get(field)):
            report.add("error", "theory_return_schema", f"theory.{field} must be non-empty.", path)

    evidence_results = evidence.get("results", [])
    if not isinstance(evidence_results, list) or any(not isinstance(row, dict) for row in evidence_results):
        report.add("error", "theory_return_evidence", "Opus evidence contains invalid result records.", path)
        evidence_result_ids: set[str] = set()
    else:
        evidence_result_ids = {
            str(row.get("result_id", "")) for row in evidence_results if row.get("result_id")
        }

    assumptions = _object_array(
        theory.get("assumptions"), field="theory.assumptions", report=report, path=path
    )
    assumption_ids: set[str] = set()
    for assumption in assumptions:
        assumption_id = assumption.get("assumption_id")
        if not _nonempty_string(assumption_id) or not _nonempty_string(assumption.get("statement")):
            report.add("error", "theory_return_assumption", "Each assumption requires assumption_id and statement.", path)
            continue
        if str(assumption_id) in assumption_ids:
            report.add("error", "theory_return_assumption", f"Duplicate assumption_id: {assumption_id}", path)
        assumption_ids.add(str(assumption_id))
        citations = assumption.get("citation_keys", [])
        if citations:
            citation_keys = _string_array(
                citations,
                field=f"assumption {assumption_id} citation_keys",
                report=report,
                path=path,
            )
            for citation_key in citation_keys:
                if citation_key not in bibliography_keys:
                    report.add(
                        "error",
                        "theory_return_citation",
                        f"Assumption {assumption_id} uses unknown citation key: {citation_key}",
                        path,
                    )

    equilibria = _object_array(
        theory.get("equilibrium_results"),
        field="theory.equilibrium_results",
        report=report,
        path=path,
    )
    equilibrium_ids: set[str] = set()
    for equilibrium in equilibria:
        equilibrium_id = equilibrium.get("equilibrium_id")
        if not all(
            _nonempty_string(equilibrium.get(field))
            for field in ("equilibrium_id", "statement", "derivation")
        ):
            report.add(
                "error",
                "theory_return_equilibrium",
                "Each equilibrium result requires equilibrium_id, statement, and derivation.",
                path,
            )
            continue
        if str(equilibrium_id) in equilibrium_ids:
            report.add("error", "theory_return_equilibrium", f"Duplicate equilibrium_id: {equilibrium_id}", path)
        equilibrium_ids.add(str(equilibrium_id))

    predictions = _object_array(
        theory.get("predictions"), field="theory.predictions", report=report, path=path
    )
    prediction_ids: set[str] = set()
    prediction_status: dict[str, str] = {}
    for prediction in predictions:
        prediction_id = prediction.get("prediction_id")
        if not _nonempty_string(prediction_id) or not _nonempty_string(prediction.get("statement")):
            report.add("error", "theory_return_prediction", "Each prediction requires prediction_id and statement.", path)
            continue
        prediction_id = str(prediction_id)
        if prediction_id in prediction_ids:
            report.add("error", "theory_return_prediction", f"Duplicate prediction_id: {prediction_id}", path)
        prediction_ids.add(prediction_id)
        test_status = prediction.get("test_status")
        if test_status not in TEST_STATUSES:
            report.add(
                "error",
                "theory_return_prediction",
                f"Prediction {prediction_id} has invalid test_status: {test_status!r}",
                path,
            )
        else:
            prediction_status[prediction_id] = str(test_status)

    mappings = _object_array(
        theory.get("empirical_mapping"),
        field="theory.empirical_mapping",
        report=report,
        path=path,
    )
    mapped_predictions: set[str] = set()
    for mapping in mappings:
        prediction_id = mapping.get("prediction_id")
        if not _nonempty_string(prediction_id) or not _nonempty_string(mapping.get("interpretation")):
            report.add(
                "error",
                "theory_return_mapping",
                "Each empirical mapping requires prediction_id and interpretation.",
                path,
            )
            continue
        prediction_id = str(prediction_id)
        if prediction_id not in prediction_ids:
            report.add("error", "theory_return_mapping", f"Mapping uses unknown prediction_id: {prediction_id}", path)
        if prediction_id in mapped_predictions:
            report.add("error", "theory_return_mapping", f"Prediction is mapped more than once: {prediction_id}", path)
        mapped_predictions.add(prediction_id)
        relationship = mapping.get("relationship")
        if relationship not in RELATIONSHIPS:
            report.add(
                "error",
                "theory_return_mapping",
                f"Prediction {prediction_id} has invalid relationship: {relationship!r}",
                path,
            )
        result_ids = _string_array(
            mapping.get("result_ids", []),
            field=f"mapping {prediction_id} result_ids",
            report=report,
            path=path,
        ) if mapping.get("result_ids") else []
        for result_id in result_ids:
            if result_id not in evidence_result_ids:
                report.add(
                    "error",
                    "theory_return_result",
                    f"Mapping {prediction_id} uses a result absent from the handoff: {result_id}",
                    path,
                )
        status = prediction_status.get(prediction_id)
        if status == "tested" and (not result_ids or relationship == "not_tested"):
            report.add(
                "error",
                "theory_return_mapping",
                f"Tested prediction {prediction_id} requires supplied result IDs and a tested relationship.",
                path,
            )
        if status == "not_tested" and (result_ids or relationship != "not_tested"):
            report.add(
                "error",
                "theory_return_mapping",
                f"Untested prediction {prediction_id} must use relationship='not_tested' and no result IDs.",
                path,
            )
    missing_mappings = sorted(prediction_ids - mapped_predictions)
    if missing_mappings:
        report.add(
            "error",
            "theory_return_mapping",
            f"Predictions lack empirical mappings: {', '.join(missing_mappings)}",
            path,
        )

    for field in ("scope_conditions", "unresolved_tensions"):
        _string_array(theory.get(field, []), field=f"theory.{field}", report=report, path=path)
    return report


def _toml_quote(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _write_status(project: Path, values: dict[str, str]) -> Path:
    keys = (
        "status",
        "model",
        "evidence_sha256",
        "return_sha256",
        "manuscript_sha256",
        "imported_at",
        "approved_at",
        "reviewer",
        "review_note",
    )
    lines = ["format_version = 1"]
    for key in keys:
        lines.append(f"{key} = {_toml_quote(values.get(key, ''))}")
    path = project / STATUS_RELATIVE
    write_text(path, "\n".join(lines) + "\n")
    return path


def import_theory_return(
    project: Path,
    return_path: Path,
    manuscript_path: Path,
    *,
    evidence_path: Path | None = None,
) -> Report:
    project = project.resolve()
    return_path = return_path.resolve()
    manuscript_path = manuscript_path.resolve()
    evidence_path = (evidence_path or project / EVIDENCE_RELATIVE).resolve()
    report = Report(
        metadata={
            "project": str(project),
            "input_return": str(return_path),
            "input_manuscript": str(manuscript_path),
            "evidence": str(evidence_path),
        }
    )
    if not project.is_dir():
        report.add("error", "theory_import_project", "Project directory does not exist.", project)
        return report
    for path, maximum, code in (
        (return_path, MAX_RETURN_JSON, "theory_import_return"),
        (manuscript_path, MAX_THEORY_MARKDOWN, "theory_import_manuscript"),
        (evidence_path, MAX_RETURN_JSON, "theory_import_evidence"),
    ):
        if not path.is_file():
            report.add("error", code, "Required import file is missing.", path)
        elif path.stat().st_size > maximum:
            report.add("error", code, "Import file exceeds its size limit.", path)
    if report.errors:
        return report
    try:
        require_results_manifest(project)
        return_value = json.loads(return_path.read_text(encoding="utf-8"))
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        manuscript = manuscript_path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as exc:
        report.add("error", "theory_import_input", str(exc), project)
        return report
    if not isinstance(evidence, dict):
        report.add("error", "theory_import_evidence", "Opus evidence must be a JSON object.", evidence_path)
        return report
    manifest_reference = evidence.get("results_manifest")
    current_manifest = project / MANIFEST_RELATIVE
    if (
        not isinstance(manifest_reference, dict)
        or manifest_reference.get("path") != MANIFEST_RELATIVE.as_posix()
        or manifest_reference.get("sha256") != sha256_file(current_manifest)
    ):
        report.add(
            "error",
            "theory_import_stale_results",
            "Opus evidence is not bound to the current sealed result run.",
            evidence_path,
        )
    if not manuscript.strip():
        report.add("error", "theory_import_manuscript", "Theory manuscript is empty.", manuscript_path)
    evidence_hash = sha256_file(evidence_path)
    if not isinstance(return_value, dict) or return_value.get("evidence_sha256") != evidence_hash:
        report.add(
            "error",
            "theory_import_evidence",
            "Theory return does not match the current Opus evidence package.",
            return_path,
        )
    validation = validate_theory_return_value(
        return_value,
        evidence=evidence,
        bibliography_keys=parse_bibtex_keys(project / "artifacts/writing/references.bib"),
        path=return_path,
    )
    report.extend(validation)
    if report.errors:
        return report
    canonical_return = project / RETURN_RELATIVE
    canonical_manuscript = project / MANUSCRIPT_RELATIVE
    try:
        write_json(canonical_return, return_value)
        write_text(canonical_manuscript, manuscript)
        status_path = _write_status(
            project,
            {
                "status": "imported_unreviewed",
                "model": str(return_value.get("model", "")),
                "evidence_sha256": evidence_hash,
                "return_sha256": sha256_file(canonical_return),
                "manuscript_sha256": sha256_file(canonical_manuscript),
                "imported_at": _now(),
            },
        )
    except (OSError, TypeError, ValueError) as exc:
        report.add("error", "theory_import_write", str(exc), project)
        return report
    report.metadata.update(
        {
            "return": str(canonical_return),
            "manuscript": str(canonical_manuscript),
            "status": str(status_path),
            "theory_status": "imported_unreviewed",
        }
    )
    return report


def validate_theory_state(project: Path, *, required: bool = False) -> Report:
    project = project.resolve()
    status_path = project / STATUS_RELATIVE
    report = Report(metadata={"theory_status_file": str(status_path)})
    if not status_path.is_file():
        report.add(
            "error" if required else "warning",
            "theory_status_missing",
            "Theory status file is missing.",
            status_path,
        )
        return report
    try:
        status = load_toml(status_path)
    except (OSError, ValueError) as exc:
        report.add("error", "theory_status_invalid", str(exc), status_path)
        return report
    state = status.get("status")
    report.metadata["theory_status"] = state
    if status.get("format_version") != 1 or state not in THEORY_STATUSES:
        report.add("error", "theory_status_invalid", f"Invalid theory status: {state!r}", status_path)
        return report
    if state == "external_pending":
        if required:
            report.add("error", "theory_external_pending", "Formal manuscript still awaits external theory.", status_path)
        return report

    return_path = project / RETURN_RELATIVE
    manuscript_path = project / MANUSCRIPT_RELATIVE
    evidence_path = project / EVIDENCE_RELATIVE
    for path, key in (
        (return_path, "return_sha256"),
        (manuscript_path, "manuscript_sha256"),
        (evidence_path, "evidence_sha256"),
    ):
        if not path.is_file():
            report.add("error", "theory_artifact_missing", "Imported theory artifact is missing.", path)
        elif status.get(key) != sha256_file(path):
            report.add("error", "theory_artifact_changed", "Imported theory artifact changed after import.", path)
    if report.errors:
        return report
    try:
        require_results_manifest(project)
        return_value = json.loads(return_path.read_text(encoding="utf-8"))
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as exc:
        report.add("error", "theory_state_input", str(exc), project)
        return report
    if not isinstance(evidence, dict):
        report.add("error", "theory_state_input", "Opus evidence is not an object.", evidence_path)
        return report
    manifest_reference = evidence.get("results_manifest")
    current_manifest = project / MANIFEST_RELATIVE
    if (
        not isinstance(manifest_reference, dict)
        or manifest_reference.get("path") != MANIFEST_RELATIVE.as_posix()
        or manifest_reference.get("sha256") != sha256_file(current_manifest)
    ):
        report.add(
            "error",
            "theory_state_stale_results",
            "Imported theory evidence does not match the current sealed result run.",
            evidence_path,
        )
    if not isinstance(return_value, dict) or return_value.get("evidence_sha256") != sha256_file(evidence_path):
        report.add(
            "error",
            "theory_state_evidence",
            "Imported theory return does not match the current evidence artifact.",
            return_path,
        )
    validation = validate_theory_return_value(
        return_value,
        evidence=evidence,
        bibliography_keys=parse_bibtex_keys(project / "artifacts/writing/references.bib"),
        path=return_path,
    )
    report.extend(validation)
    if state == "approved":
        for key in ("approved_at", "reviewer", "review_note"):
            if not _nonempty_string(status.get(key)):
                report.add("error", "theory_approval", f"Approved theory lacks {key}.", status_path)
    elif required:
        report.add("error", "theory_unreviewed", "Imported theory has not been explicitly approved.", status_path)
    return report


def approve_theory(project: Path, *, reviewer: str, review_note: str) -> Report:
    project = project.resolve()
    report = Report(metadata={"project": str(project)})
    if not reviewer.strip() or len(review_note.strip()) < 12:
        report.add(
            "error",
            "theory_approval",
            "Approval requires a reviewer identity and a substantive review note.",
            project / STATUS_RELATIVE,
        )
        return report
    state_report = validate_theory_state(project, required=False)
    report.extend(state_report)
    if state_report.metadata.get("theory_status") != "imported_unreviewed":
        report.add(
            "error",
            "theory_approval_state",
            "Only an imported_unreviewed theory can be approved.",
            project / STATUS_RELATIVE,
        )
    if report.errors:
        return report
    status = load_toml(project / STATUS_RELATIVE)
    values = {
        key: str(status.get(key, ""))
        for key in (
            "model",
            "evidence_sha256",
            "return_sha256",
            "manuscript_sha256",
            "imported_at",
        )
    }
    values.update(
        {
            "status": "approved",
            "approved_at": _now(),
            "reviewer": reviewer.strip(),
            "review_note": review_note.strip(),
        }
    )
    try:
        status_path = _write_status(project, values)
    except OSError as exc:
        report.add("error", "theory_approval_write", str(exc), project / STATUS_RELATIVE)
        return report
    report.metadata.update({"status": str(status_path), "theory_status": "approved"})
    return report
