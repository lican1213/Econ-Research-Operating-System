from __future__ import annotations

import json
import math
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .common import (
    Report,
    duplicates,
    load_csv,
    load_jsonl,
    load_toml,
    parse_bibtex_keys,
    relative_display,
)
from .provenance import verify_results_manifest
from .router import verify_active_route
from .spec_search import verify_spec_search
from .stata_syntax import referenced_dofiles
from .theory_return import validate_theory_state


RESULT_FIELDS = {
    "result_id",
    "table_id",
    "column_id",
    "term",
    "outcome",
    "treatment",
    "estimator",
    "sample",
    "controls",
    "fixed_effects",
    "vcov",
    "coefficient",
    "std_error",
    "p_value",
    "ci_low",
    "ci_high",
    "n",
    "economic_magnitude",
    "economic_unit",
    "table_note",
    "source_do",
    "source_log",
    "data_fingerprint",
    "status",
}

CLAIM_STRENGTHS = {"descriptive", "associational", "suggestive", "causal"}
CLAIM_STATUSES = {"supported", "suggestive", "unsupported", "external_pending"}
RESULT_STATUSES = {"exploratory", "candidate", "formal", "rejected"}
CITATION_STATUSES = {"verified", "partial", "contradicted", "unverified"}
REVIEW_SEVERITIES = {"blocking", "bounded", "optional"}
REVIEW_DISPOSITIONS = {"open", "accepted", "resolved", "rejected_with_reason"}


def _safe_toml(path: Path, report: Report) -> dict[str, Any]:
    if not path.exists():
        report.add("error", "missing_file", "Required file is missing.", path)
        return {}
    try:
        return load_toml(path)
    except (OSError, ValueError) as exc:
        report.add("error", "invalid_toml", str(exc), path)
        return {}


def _severity(strict: bool) -> str:
    return "error" if strict else "warning"


def _nonempty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _valid_timestamp(value: Any) -> bool:
    if not _nonempty_string(value):
        return False
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def _validate_string_array(
    value: Any,
    *,
    field: str,
    path: Path,
    report: Report,
) -> list[str]:
    if not isinstance(value, list) or any(not _nonempty_string(item) for item in value):
        report.add("error", "artifact_schema", f"{field} must be an array of non-empty strings.", path)
        return []
    return [str(item).strip() for item in value]


def _project_path(project: Path, value: str) -> Path | None:
    candidate = Path(value)
    if candidate.is_absolute():
        return None
    resolved = (project / candidate).resolve()
    return resolved if resolved.is_relative_to(project) else None


def _reachable_dofiles(project: Path, master: Path) -> set[Path]:
    if not master.is_file():
        return set()
    reachable = {master.resolve()}
    pending = [master.resolve()]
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
                continue
            if candidate.is_file() and candidate not in reachable:
                reachable.add(candidate)
                pending.append(candidate)
    return reachable


def _validate_research(project: Path, strict: bool, report: Report) -> dict[str, Any]:
    path = project / "research.toml"
    config = _safe_toml(path, report)
    if not config:
        return {}
    if config.get("format_version") != 1:
        report.add("error", "format_version", "research.toml must use format_version = 1.", path)

    project_block = config.get("project", {})
    research = config.get("research", {})
    data = config.get("data", {})
    if not isinstance(project_block, dict) or not isinstance(research, dict) or not isinstance(data, dict):
        report.add("error", "research_schema", "project, research, and data must be TOML tables.", path)
        return config
    for key in ("title", "language", "target_venue"):
        if not _nonempty_string(project_block.get(key)):
            report.add(
                _severity(strict),
                "incomplete_project",
                f"project.{key} must be a non-empty string.",
                path,
            )
    required = (
        "question",
        "contribution",
        "theory_support",
        "estimand",
        "treatment",
        "outcome",
        "unit",
        "period",
    )
    for key in required:
        if not _nonempty_string(research.get(key)):
            report.add(
                _severity(strict),
                "incomplete_research_frame",
                f"research.{key} must be a non-empty string.",
                path,
            )
    if data.get("raw_data_policy") != "read_only":
        report.add("error", "raw_data_policy", "data.raw_data_policy must be 'read_only'.", path)
    if project_block.get("status") not in {"draft", "formal", "archived"}:
        report.add("error", "project_status", "project.status must be draft, formal, or archived.", path)
    return config


def _validate_data_readiness(project: Path, strict: bool, report: Report) -> dict[str, Any]:
    path = project / "artifacts/research/data-readiness.toml"
    readiness = _safe_toml(path, report)
    if not readiness:
        return {}
    if readiness.get("format_version") != 1:
        report.add("error", "data_readiness_schema", "Data readiness must use format_version=1.", path)
    status = readiness.get("status")
    if status not in {"draft", "ready"}:
        report.add("error", "data_readiness_schema", f"Invalid data-readiness status: {status!r}", path)
    elif strict and status != "ready":
        report.add("error", "data_readiness_status", "Strict validation requires status='ready'.", path)

    sources = readiness.get("sources")
    if not isinstance(sources, list) or any(not _nonempty_string(value) for value in sources):
        report.add("error", "data_readiness_schema", "sources must be an array of non-empty strings.", path)
        sources = []
    if not sources:
        report.add(
            _severity(strict),
            "data_readiness_incomplete",
            "Data readiness must identify at least one source.",
            path,
        )
    access_confirmed = readiness.get("access_confirmed")
    if not isinstance(access_confirmed, bool):
        report.add("error", "data_readiness_schema", "access_confirmed must be a boolean.", path)
    elif not access_confirmed:
        report.add(
            _severity(strict),
            "data_readiness_incomplete",
            "Data access has not been confirmed.",
            path,
        )
    for key in (
        "unit_of_observation",
        "sample_period",
        "variable_dictionary",
        "sample_construction",
        "missing_value_policy",
        "outlier_policy",
        "data_version",
        "data_fingerprint",
    ):
        if not _nonempty_string(readiness.get(key)):
            report.add(
                _severity(strict),
                "data_readiness_incomplete",
                f"Data-readiness field {key!r} must be a non-empty string.",
                path,
            )
    _validate_string_array(
        readiness.get("notes", []),
        field="data-readiness notes",
        path=path,
        report=report,
    )
    return readiness


def _validate_identification(project: Path, strict: bool, report: Report) -> dict[str, Any]:
    path = project / "artifacts/research/identification-card.toml"
    card = _safe_toml(path, report)
    if not card:
        return {}
    if card.get("format_version") != 1:
        report.add("error", "identification_schema", "Identification card must use format_version=1.", path)
    status = card.get("status")
    if status not in {"draft", "ready"}:
        report.add("error", "identification_schema", f"Invalid identification status: {status!r}", path)
    elif strict and status != "ready":
        report.add("error", "identification_status", "Strict validation requires status='ready'.", path)
    for key in ("design", "estimand", "treatment", "outcome", "comparison", "estimator", "vcov"):
        if not _nonempty_string(card.get(key)):
            report.add(
                _severity(strict),
                "incomplete_identification",
                f"Identification field {key!r} must be a non-empty string.",
                path,
            )
    causal_allowed = card.get("causal_language_allowed")
    if not isinstance(causal_allowed, bool):
        report.add("error", "identification_schema", "causal_language_allowed must be a boolean.", path)
        causal_allowed = False
    arrays: dict[str, list[str]] = {}
    for key in ("assumptions", "threats", "diagnostics", "falsification_tests", "scope_boundaries"):
        arrays[key] = _validate_string_array(
            card.get(key, []),
            field=f"identification {key}",
            path=path,
            report=report,
        )
    if causal_allowed and not arrays.get("assumptions"):
        report.add(
            "error",
            "causal_without_assumptions",
            "Causal language cannot be enabled without recorded assumptions.",
            path,
        )
    return card


def _validate_results(
    project: Path,
    config: dict[str, Any],
    data_readiness: dict[str, Any],
    strict: bool,
    report: Report,
) -> tuple[list[dict[str, str]], set[str]]:
    path = project / "artifacts/empirical/results.csv"
    if not path.exists():
        report.add("error", "missing_results", "Result ledger is missing.", path)
        return [], set()
    try:
        rows = load_csv(path)
    except (OSError, UnicodeError, ValueError) as exc:
        report.add("error", "invalid_results", str(exc), path)
        return [], set()

    if rows:
        header = set(rows[0])
    else:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        header = set(lines[0].split(",")) if lines else set()
    missing = sorted(RESULT_FIELDS - header)
    if missing:
        report.add("error", "results_header", f"Missing result columns: {', '.join(missing)}", path)
    result_ids: list[str] = []
    formal_cells: list[str] = []
    paths = config.get("paths", {})
    if not isinstance(paths, dict):
        report.add(
            "error",
            "research_schema",
            "paths must be a TOML table.",
            project / "research.toml",
        )
        paths = {}
    master_relative = str(paths.get("master_dofile", "dofiles/00_master.do"))
    master_path = _project_path(project, master_relative)
    if master_path is None:
        report.add(
            "error",
            "master_dofile_scope",
            "paths.master_dofile must resolve inside the project.",
            project / "research.toml",
        )
        reachable_dofiles: set[Path] = set()
    else:
        reachable_dofiles = _reachable_dofiles(project, master_path)
    for line, row in enumerate(rows, 2):
        result_id = row.get("result_id", "").strip()
        result_ids.append(result_id)
        if not result_id:
            report.add("error", "result_id", "result_id is empty.", path, line)
        if row.get("status") not in RESULT_STATUSES:
            report.add("error", "result_status", f"Invalid result status: {row.get('status')!r}", path, line)
        for key in ("coefficient", "std_error", "p_value", "ci_low", "ci_high"):
            try:
                value = float(row.get(key, ""))
                if not math.isfinite(value):
                    raise ValueError
                if key == "std_error" and value < 0:
                    raise ValueError
                if key == "p_value" and not 0 <= value <= 1:
                    raise ValueError
            except (TypeError, ValueError):
                report.add("error", "numeric_result", f"{key} is not in its valid numeric range.", path, line)
        try:
            coefficient = float(row.get("coefficient", ""))
            ci_low = float(row.get("ci_low", ""))
            ci_high = float(row.get("ci_high", ""))
            if ci_low > ci_high:
                report.add("error", "confidence_interval", "ci_low exceeds ci_high.", path, line)
            elif not ci_low <= coefficient <= ci_high:
                report.add(
                    "error",
                    "confidence_interval",
                    "The confidence interval does not contain the point estimate.",
                    path,
                    line,
                )
        except (TypeError, ValueError):
            pass
        try:
            sample_size = float(row.get("n", ""))
            if not math.isfinite(sample_size) or sample_size < 0 or not sample_size.is_integer():
                raise ValueError
        except (TypeError, ValueError):
            report.add("error", "sample_size", "n must be a non-negative integer.", path, line)

        if any(star in row.get("coefficient", "") for star in ("*", "†")):
            report.add("error", "manual_stars", "Coefficient values must not contain manual stars.", path, line)

        if row.get("status") == "formal":
            for key in (
                "table_id",
                "column_id",
                "term",
                "outcome",
                "treatment",
                "estimator",
                "sample",
                "controls",
                "fixed_effects",
                "vcov",
            ):
                if not row.get(key, "").strip():
                    report.add(
                        "error",
                        "formal_result_incomplete",
                        f"Formal result lacks {key}.",
                        path,
                        line,
                    )
            formal_cells.append(
                "\x1f".join(
                    row.get(key, "").strip()
                    for key in ("table_id", "column_id", "term")
                )
            )
            for key in ("source_do", "source_log", "data_fingerprint"):
                if not row.get(key, "").strip():
                    report.add("error", "formal_provenance", f"Formal result lacks {key}.", path, line)
            source_do_value = row.get("source_do", "").strip()
            source_log_value = row.get("source_log", "").strip()
            source_do = _project_path(project, source_do_value) if source_do_value else None
            source_log = _project_path(project, source_log_value) if source_log_value else None
            if source_do_value and source_do is None:
                report.add("error", "formal_provenance_scope", "source_do escapes the project.", path, line)
            if source_log_value and source_log is None:
                report.add("error", "formal_provenance_scope", "source_log escapes the project.", path, line)
            if source_do is not None and not source_do.is_file():
                report.add(_severity(strict), "missing_source_do", "Formal source do-file does not exist.", source_do, line)
            if source_log is not None and not source_log.is_file():
                report.add(_severity(strict), "missing_source_log", "Formal source log does not exist.", source_log, line)
            formal_roots = tuple((project / f"dofiles/0{stage}_{name}").resolve() for stage, name in (
                (1, "clean"), (2, "construct"), (3, "analysis"), (4, "output")
            ))
            if source_do is None or not any(
                source_do == root or source_do.is_relative_to(root) for root in formal_roots
            ):
                report.add(
                    "error",
                    "formal_path",
                    "Formal result source_do must be under dofiles/01_clean through dofiles/04_output.",
                    path,
                    line,
                )
            if source_do is None or source_do not in reachable_dofiles:
                report.add(
                    "error",
                    "formal_unreachable",
                    f"Formal result source_do is not reachable from {master_relative}.",
                    path,
                    line,
                )
            logs_root = (project / "logs").resolve()
            if source_log is None or not source_log.is_relative_to(logs_root):
                report.add(
                    "error",
                    "formal_log_path",
                    "Formal result source_log must be under logs/.",
                    path,
                    line,
                )
            if not row.get("economic_magnitude", "").strip() or not row.get("economic_unit", "").strip():
                report.add(
                    _severity(strict),
                    "economic_magnitude_missing",
                    "Formal result lacks an explicit economic magnitude or unit.",
                    path,
                    line,
                )
            expected_fingerprint = data_readiness.get("data_fingerprint")
            if _nonempty_string(expected_fingerprint) and row.get("data_fingerprint", "").strip() != str(
                expected_fingerprint
            ).strip():
                report.add(
                    "error",
                    "data_fingerprint_mismatch",
                    "Formal result data_fingerprint differs from data-readiness.toml.",
                    path,
                    line,
                )
            try:
                if float(row.get("n", "")) <= 0:
                    report.add(
                        "error",
                        "sample_size",
                        "Formal result n must be a positive integer.",
                        path,
                        line,
                    )
            except (TypeError, ValueError):
                pass

    for repeated in sorted(duplicates(result_ids)):
        report.add("error", "duplicate_result_id", f"Duplicate result_id: {repeated}", path)
    for repeated in sorted(duplicates(formal_cells)):
        table_id, column_id, term = repeated.split("\x1f")
        report.add(
            "error",
            "duplicate_result_cell",
            f"Duplicate formal table cell: table={table_id!r}, column={column_id!r}, term={term!r}",
            path,
        )
    return rows, set(result_ids)


def _validate_claims(
    project: Path,
    strict: bool,
    results: list[dict[str, str]],
    citations: dict[str, dict[str, Any]],
    identification: dict[str, Any],
    report: Report,
) -> list[dict[str, Any]]:
    path = project / "artifacts/writing/claims.jsonl"
    try:
        claims = load_jsonl(path)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        report.add("error", "invalid_claims", str(exc), path)
        return []
    bib_keys = parse_bibtex_keys(project / "artifacts/writing/references.bib")
    result_by_id = {row.get("result_id", ""): row for row in results}
    result_ids = set(result_by_id)
    claim_ids: list[str] = []
    for claim in claims:
        line = claim.pop("__line__", None)
        claim_id = str(claim.get("claim_id", "")).strip()
        claim_ids.append(claim_id)
        if not claim_id or not str(claim.get("text", "")).strip():
            report.add("error", "claim_identity", "Claim requires claim_id and text.", path, line)
        if claim.get("strength") not in CLAIM_STRENGTHS:
            report.add("error", "claim_strength", f"Invalid strength: {claim.get('strength')!r}", path, line)
        if claim.get("status") not in CLAIM_STATUSES:
            report.add("error", "claim_status", f"Invalid status: {claim.get('status')!r}", path, line)
        linked_results = claim.get("result_ids", [])
        linked_citations = claim.get("citation_keys", [])
        if not isinstance(linked_results, list) or not isinstance(linked_citations, list):
            report.add("error", "claim_links", "result_ids and citation_keys must be arrays.", path, line)
            continue
        if any(not isinstance(value, str) for value in linked_results + linked_citations):
            report.add(
                "error",
                "claim_links",
                "result_ids and citation_keys must contain strings only.",
                path,
                line,
            )
            continue
        for result_id in linked_results:
            if result_id not in result_ids:
                report.add("error", "unknown_result_id", f"Claim links unknown result_id: {result_id}", path, line)
        for citation_key in linked_citations:
            if citation_key not in bib_keys:
                report.add("error", "unknown_citation_key", f"Claim links unknown citation key: {citation_key}", path, line)
                continue
            verification = citations.get(citation_key)
            if verification is None:
                report.add(
                    _severity(strict),
                    "missing_citation_verification",
                    f"Citation key lacks a verification record: {citation_key}",
                    path,
                    line,
                )
                continue
            verification_status = verification.get("status")
            if verification_status in {"contradicted", "unverified"}:
                report.add(
                    _severity(strict),
                    "citation_not_verified",
                    f"Citation {citation_key} has status {verification_status!r}.",
                    path,
                    line,
                )
            if claim.get("status") == "supported" and verification_status != "verified":
                report.add(
                    _severity(strict),
                    "citation_support_mismatch",
                    f"Supported claim requires citation {citation_key} to be verified, not {verification_status!r}.",
                    path,
                    line,
                )
        if claim.get("status") == "supported" and not linked_results and not linked_citations:
            report.add("error", "unsupported_supported_claim", "A supported claim requires evidence links.", path, line)
        linked_rows = [result_by_id[result_id] for result_id in linked_results if result_id in result_by_id]
        if claim.get("status") in {"supported", "suggestive"} and linked_rows:
            if any(row.get("status") != "formal" for row in linked_rows):
                report.add(
                    "error",
                    "nonformal_claim_evidence",
                    "Every result linked to an empirical manuscript claim must be formal.",
                    path,
                    line,
                )
        if claim.get("status") in {"supported", "suggestive"} and any(
            row.get("status") == "rejected" for row in linked_rows
        ):
            report.add(
                "error",
                "rejected_claim_evidence",
                "A manuscript claim cannot cite a rejected result.",
                path,
                line,
            )
        if claim.get("status") == "suggestive" and not linked_results and not linked_citations:
            report.add(
                "error",
                "suggestive_without_evidence",
                "A suggestive claim still requires a result or citation link.",
                path,
                line,
            )
        if claim.get("status") == "unsupported":
            report.add(_severity(strict), "unsupported_claim", "Unsupported claim cannot enter a final manuscript.", path, line)
        if strict and claim.get("status") == "external_pending":
            report.add(
                "error",
                "external_pending_claim",
                "External-pending claims cannot remain in a formally complete claim map.",
                path,
                line,
            )
        if claim.get("strength") == "causal":
            if identification.get("causal_language_allowed") is not True:
                report.add("error", "causal_language", "Causal claim is not permitted by the identification card.", path, line)
            if not linked_results:
                report.add("error", "causal_evidence", "Causal claim requires at least one result_id.", path, line)
            elif not any(row.get("status") == "formal" for row in linked_rows):
                report.add(
                    "error",
                    "causal_evidence",
                    "Causal claim requires at least one linked formal result.",
                    path,
                    line,
                )

    for repeated in sorted(duplicates(claim_ids)):
        report.add("error", "duplicate_claim_id", f"Duplicate claim_id: {repeated}", path)
    return claims


def _validate_citations(project: Path, report: Report) -> dict[str, dict[str, Any]]:
    path = project / "artifacts/writing/citations.jsonl"
    try:
        records = load_jsonl(path)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        report.add("error", "invalid_citations", str(exc), path)
        return {}
    bib_keys = parse_bibtex_keys(project / "artifacts/writing/references.bib")
    citations: dict[str, dict[str, Any]] = {}
    for record in records:
        line = record.pop("__line__", None)
        citation_key = str(record.get("citation_key", "")).strip()
        if not citation_key:
            report.add("error", "citation_identity", "Citation verification requires citation_key.", path, line)
            continue
        if citation_key in citations:
            report.add("error", "duplicate_citation_key", f"Duplicate citation_key: {citation_key}", path, line)
        citations[citation_key] = record
        if citation_key not in bib_keys:
            report.add(
                "error",
                "verification_without_reference",
                f"Citation verification links a key absent from references.bib: {citation_key}",
                path,
                line,
            )
        if record.get("status") not in CITATION_STATUSES:
            report.add(
                "error",
                "citation_status",
                f"Invalid citation verification status: {record.get('status')!r}",
                path,
                line,
            )
        if record.get("status") in {"verified", "partial", "contradicted"}:
            if not str(record.get("verified_against", "")).strip() or not str(record.get("locator", "")).strip():
                report.add(
                    "error",
                    "citation_verification_source",
                    f"Citation {citation_key} lacks a source and locator for verification.",
                    path,
                    line,
                )
            if not _valid_timestamp(record.get("checked_at")):
                report.add(
                    "error",
                    "citation_verification_time",
                    f"Citation {citation_key} lacks a timezone-aware checked_at timestamp.",
                    path,
                    line,
                )
    return citations


def _validate_linked_artifacts(
    project: Path,
    result_ids: set[str],
    formal_result_ids: set[str],
    identification: dict[str, Any],
    report: Report,
) -> None:
    for relative, array_key, record_id, always_required, evidence_required in (
        (
            "artifacts/research/robustness-plan.toml",
            "test",
            "test_id",
            ("threat", "status"),
            ("rationale", "method", "expected_diagnostic"),
        ),
        (
            "artifacts/research/mechanism-map.toml",
            "mechanism",
            "mechanism_id",
            ("classification", "status"),
            ("theoretical_source", "prediction", "falsification", "measure", "timing"),
        ),
    ):
        path = project / relative
        data = _safe_toml(path, report)
        if data.get("format_version") != 1:
            report.add("error", "artifact_schema", f"{array_key} artifact must use format_version=1.", path)
        if data.get("status") not in {"draft", "ready", "complete"}:
            report.add("error", "artifact_schema", f"Invalid {array_key} artifact status: {data.get('status')!r}.", path)
        records = data.get(array_key, [])
        if not isinstance(records, list):
            report.add("error", "artifact_schema", f"{array_key} must be an array of tables.", path)
            continue
        record_ids: list[str] = []
        for record in records:
            if not isinstance(record, dict):
                report.add("error", "artifact_record", f"Invalid {array_key} record.", path)
                continue
            identity = str(record.get(record_id, "")).strip()
            record_ids.append(identity)
            if not identity:
                report.add("error", "artifact_record", f"{array_key} record lacks {record_id}.", path)
            for field in always_required:
                if not _nonempty_string(record.get(field)):
                    report.add(
                        "error",
                        "artifact_record",
                        f"{identity or array_key} lacks {field}.",
                        path,
                    )
            if array_key == "mechanism":
                classification = record.get("classification")
                if classification not in {"mechanism", "channel", "heterogeneity", "causal_mediation"}:
                    report.add(
                        "error",
                        "mechanism_classification",
                        f"Invalid mechanism classification: {classification!r}.",
                        path,
                    )
                causal_mediation = record.get("causal_mediation_claim")
                if not isinstance(causal_mediation, bool):
                    report.add(
                        "error",
                        "mechanism_causal_boundary",
                        "causal_mediation_claim must be a boolean.",
                        path,
                    )
                elif causal_mediation and classification != "causal_mediation":
                    report.add(
                        "error",
                        "mechanism_causal_boundary",
                        "A causal mediation claim must use classification='causal_mediation'.",
                        path,
                    )
                elif causal_mediation and identification.get("causal_language_allowed") is not True:
                    report.add(
                        "error",
                        "mechanism_causal_boundary",
                        "Causal mediation cannot be claimed when causal language is disabled.",
                        path,
                    )
            linked_results = record.get("result_ids", [])
            if not isinstance(linked_results, list):
                report.add(
                    "error",
                    "artifact_schema",
                    f"{record.get(record_id, array_key)} result_ids must be an array.",
                    path,
                )
                continue
            if any(not isinstance(result_id, str) for result_id in linked_results):
                report.add(
                    "error",
                    "artifact_schema",
                    f"{record.get(record_id, array_key)} result_ids must contain strings only.",
                    path,
                )
                continue
            if linked_results:
                for field in evidence_required:
                    if not _nonempty_string(record.get(field)):
                        report.add(
                            "error",
                            "artifact_evidence_incomplete",
                            f"{identity or array_key} links results but lacks {field}.",
                            path,
                        )
            for result_id in linked_results:
                if result_id not in result_ids:
                    report.add(
                        "error",
                        "unknown_result_id",
                        f"{record.get(record_id, array_key)} links unknown result_id: {result_id}",
                        path,
                    )
                elif result_id not in formal_result_ids:
                    report.add(
                        "error",
                        "nonformal_linked_evidence",
                        f"{record.get(record_id, array_key)} links non-formal result_id: {result_id}",
                        path,
                    )
        for repeated in sorted(duplicates(record_ids)):
            report.add("error", "artifact_record", f"Duplicate {record_id}: {repeated}", path)


def _validate_reviews(project: Path, *, final: bool, report: Report) -> None:
    path = project / "artifacts/writing/review-findings.jsonl"
    try:
        records = load_jsonl(path)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        report.add("error", "invalid_review_findings", str(exc), path)
        return
    finding_ids: list[str] = []
    for record in records:
        line = record.pop("__line__", None)
        finding_id = str(record.get("finding_id", "")).strip()
        finding_ids.append(finding_id)
        if not finding_id or not str(record.get("review_id", "")).strip() or not str(record.get("finding", "")).strip():
            report.add(
                "error",
                "review_identity",
                "Review finding requires review_id, finding_id, and finding text.",
                path,
                line,
            )
        round_value = record.get("round")
        if not isinstance(round_value, int) or isinstance(round_value, bool) or round_value < 1:
            report.add("error", "review_round", "Review round must be a positive integer.", path, line)
        severity = record.get("severity")
        disposition = record.get("disposition")
        if severity not in REVIEW_SEVERITIES:
            report.add("error", "review_severity", f"Invalid review severity: {severity!r}", path, line)
        if disposition not in REVIEW_DISPOSITIONS:
            report.add("error", "review_disposition", f"Invalid review disposition: {disposition!r}", path, line)
        if disposition in {"resolved", "rejected_with_reason"} and len(
            str(record.get("response", "")).strip()
        ) < 12:
            report.add(
                "error",
                "review_response",
                f"Disposition {disposition!r} requires a substantive response of at least 12 characters.",
                path,
                line,
            )
        if final and severity == "blocking" and disposition not in {"resolved", "rejected_with_reason"}:
            report.add(
                "error",
                "open_blocking_review",
                f"Formal manuscript retains unresolved blocking finding: {finding_id}",
                path,
                line,
            )
    for repeated in sorted(duplicates(finding_ids)):
        report.add("error", "duplicate_review_finding", f"Duplicate finding_id: {repeated}", path)
    if final and not records:
        report.add(
            "error",
            "review_missing",
            "Formal submission requires at least one recorded independent reviewer disposition.",
            path,
        )


def _validate_paper_spine(
    project: Path,
    *,
    final: bool,
    result_ids: set[str],
    formal_result_ids: set[str],
    claim_ids: set[str],
    required_claim_ids: set[str],
    bibliography_keys: set[str],
    citations: dict[str, dict[str, Any]],
    theory_status: str | None,
    report: Report,
) -> None:
    path = project / "artifacts/research/paper-spine.toml"
    data = _safe_toml(path, report)
    if data.get("format_version") != 1:
        report.add("error", "paper_spine_schema", "Paper spine must use format_version=1.", path)
    allowed_statuses = {"planned", "drafting", "external_pending", "complete"}
    section_ids: list[str] = []
    mapped_claim_ids: set[str] = set()
    theory_section_status: str | None = None
    sections = data.get("section", [])
    if not isinstance(sections, list):
        report.add("error", "paper_spine_schema", "section must be an array of tables.", path)
        return
    for section in sections:
        if not isinstance(section, dict):
            report.add("error", "paper_spine_record", "Invalid paper-spine section.", path)
            continue
        section_id = str(section.get("section_id", "")).strip()
        section_ids.append(section_id)
        status = section.get("status")
        if section_id == "theory_and_hypotheses":
            theory_section_status = str(status) if status is not None else None
        if not section_id:
            report.add("error", "paper_spine_section", "paper-spine section_id is empty.", path)
        if not _nonempty_string(section.get("purpose")):
            report.add(
                "error",
                "paper_spine_section",
                f"Paper-spine section {section_id!r} lacks a purpose.",
                path,
            )
        if status not in allowed_statuses:
            report.add("error", "paper_spine_status", f"Invalid section status: {status!r}", path)
        linked_results = section.get("result_ids", [])
        linked_claims = section.get("claim_ids", [])
        linked_citations = section.get("citation_keys", [])
        if (
            not isinstance(linked_results, list)
            or not isinstance(linked_claims, list)
            or not isinstance(linked_citations, list)
        ):
            report.add(
                "error",
                "paper_spine_schema",
                f"Paper-spine section {section_id!r} requires array result_ids, claim_ids, and citation_keys.",
                path,
            )
            continue
        if any(not isinstance(value, str) for value in linked_results + linked_claims + linked_citations):
            report.add(
                "error",
                "paper_spine_schema",
                f"Paper-spine section {section_id!r} links must contain strings only.",
                path,
            )
            continue
        mapped_claim_ids.update(str(value) for value in linked_claims)
        for result_id in linked_results:
            if result_id not in result_ids:
                report.add(
                    "error",
                    "unknown_result_id",
                    f"Paper-spine section {section_id!r} links unknown result_id: {result_id}",
                    path,
                )
            elif result_id not in formal_result_ids:
                report.add(
                    "error",
                    "paper_spine_nonformal_result",
                    f"Paper-spine section {section_id!r} links non-formal result_id: {result_id}",
                    path,
                )
        for claim_id in linked_claims:
            if claim_id not in claim_ids:
                report.add(
                    "error",
                    "unknown_claim_id",
                    f"Paper-spine section {section_id!r} links unknown claim_id: {claim_id}",
                    path,
                )
        for citation_key in linked_citations:
            if citation_key not in bibliography_keys:
                report.add(
                    "error",
                    "unknown_citation_key",
                    f"Paper-spine section {section_id!r} links unknown citation key: {citation_key}",
                    path,
                )
            elif final and citations.get(citation_key, {}).get("status") != "verified":
                report.add(
                    "error",
                    "paper_spine_citation_unverified",
                    f"Formal paper-spine citation is not verified: {citation_key}",
                    path,
                )
        if final and status != "complete":
            code = "external_pending_section" if status == "external_pending" else "incomplete_section"
            report.add(
                "error",
                code,
                f"Formal manuscript requires section {section_id!r} to be complete; current status is {status!r}.",
                path,
            )
    for repeated in sorted(duplicates(section_ids)):
        report.add("error", "duplicate_section_id", f"Duplicate section_id: {repeated}", path)
    if final:
        required_sections = {
            "introduction",
            "theory_and_hypotheses",
            "research_design",
            "empirical_results",
            "conclusion",
        }
        for missing_section in sorted(required_sections - set(section_ids)):
            report.add(
                "error",
                "paper_spine_required_section",
                f"Formal paper spine lacks required section: {missing_section}",
                path,
            )
        for missing_claim in sorted(required_claim_ids - mapped_claim_ids):
            report.add(
                "error",
                "paper_spine_claim_coverage",
                f"Formal claim is not assigned to a paper-spine section: {missing_claim}",
                path,
            )
    if theory_section_status is None:
        report.add("error", "theory_section_missing", "Paper spine lacks theory_and_hypotheses.", path)
    elif theory_status == "external_pending" and theory_section_status != "external_pending":
        report.add(
            "error",
            "theory_spine_mismatch",
            "Paper spine advances theory before an external return is imported.",
            path,
        )
    elif theory_status == "imported_unreviewed" and theory_section_status == "complete":
        report.add(
            "error",
            "theory_spine_mismatch",
            "Paper spine marks an unreviewed imported theory complete.",
            path,
        )


def validate_project(project: Path, strict: bool = False) -> Report:
    project = project.resolve()
    report = Report(metadata={"project": str(project), "strict": strict})
    if not project.is_dir():
        report.add("error", "missing_project", "Project directory does not exist.", project)
        return report

    config = _validate_research(project, strict, report)
    project_block = config.get("project", {})
    final = isinstance(project_block, dict) and project_block.get("status") == "formal"
    if final:
        strict = True
        report.metadata["strict"] = True
    data_readiness = _validate_data_readiness(project, strict, report)
    identification = _validate_identification(project, strict, report)
    research = config.get("research", {})
    if isinstance(research, dict):
        for key in ("estimand", "treatment", "outcome"):
            research_value = research.get(key)
            identification_value = identification.get(key)
            if (
                _nonempty_string(research_value)
                and _nonempty_string(identification_value)
                and str(research_value).strip() != str(identification_value).strip()
            ):
                report.add(
                    "error",
                    "contract_mismatch",
                    f"research.{key} differs from identification-card {key}.",
                    project / "artifacts/research/identification-card.toml",
                )
    rows, result_ids = _validate_results(project, config, data_readiness, strict, report)
    manifest_report = verify_results_manifest(project, rows=rows, required=strict)
    report.issues.extend(manifest_report.issues)
    report.metadata["results_provenance"] = manifest_report.to_dict()
    citations = _validate_citations(project, report)
    claims = _validate_claims(project, strict, rows, citations, identification, report)
    formal_result_ids = {
        str(row.get("result_id", "")) for row in rows if row.get("status") == "formal"
    }
    _validate_linked_artifacts(
        project,
        result_ids,
        formal_result_ids,
        identification,
        report,
    )
    spec_search_report = verify_spec_search(project)
    report.issues.extend(spec_search_report.issues)
    report.metadata["spec_search"] = spec_search_report.to_dict()
    theory_report = validate_theory_state(project, required=final)
    report.issues.extend(theory_report.issues)
    report.metadata["theory_state"] = theory_report.to_dict()
    _validate_reviews(project, final=final, report=report)
    route_report = verify_active_route(project)
    report.issues.extend(route_report.issues)
    if route_report.metadata.get("route_id"):
        report.metadata["active_route"] = route_report.to_dict()
    claim_ids = {str(claim.get("claim_id", "")) for claim in claims}
    required_claim_ids = {
        str(claim.get("claim_id", ""))
        for claim in claims
        if claim.get("status") in {"supported", "suggestive"}
        and str(claim.get("claim_id", "")).strip()
    }
    _validate_paper_spine(
        project,
        final=final,
        result_ids=result_ids,
        formal_result_ids=formal_result_ids,
        claim_ids=claim_ids,
        required_claim_ids=required_claim_ids,
        bibliography_keys=parse_bibtex_keys(project / "artifacts/writing/references.bib"),
        citations=citations,
        theory_status=theory_report.metadata.get("theory_status"),
        report=report,
    )
    if final and any(row.get("status") == "formal" for row in rows) and not claims:
        report.add(
            "error",
            "formal_claims_empty",
            "A formal empirical manuscript requires claim-evidence mappings.",
            project / "artifacts/writing/claims.jsonl",
        )
    if final:
        from .writing import lint_writing

        paths = config.get("paths", {})
        if not isinstance(paths, dict):
            paths = {}
        manuscript_relative = str(paths.get("manuscript", "manuscript/draft.md"))
        manuscript_path = _project_path(project, manuscript_relative)
        if manuscript_path is None:
            report.add(
                "error",
                "manuscript_scope",
                "paths.manuscript must resolve inside the project.",
                project / "research.toml",
            )
        else:
            lint_report = lint_writing(manuscript_path, project=project)
            report.issues.extend(lint_report.issues)
            report.metadata["writing_lint"] = lint_report.to_dict()

    for relative in (
        "writing-style.toml",
        "artifacts/research/research-frame.md",
    ):
        path = project / relative
        if not path.exists():
            report.add("error", "missing_file", "Required project artifact is missing.", path)

    report.metadata.update(
        {
            "result_count": len(rows),
            "claim_count": len(claims),
            "citation_verification_count": len(citations),
            "formal_result_count": sum(row.get("status") == "formal" for row in rows),
        }
    )
    return report
