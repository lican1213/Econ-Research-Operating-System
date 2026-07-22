from __future__ import annotations

import json
import math
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .common import Report, duplicates, load_csv, load_toml, nonempty, sha256_json, write_json, write_text


PLAN_RELATIVE = Path("artifacts/empirical/spec-search-plan.toml")
LOG_RELATIVE = Path("artifacts/empirical/spec-search.csv")
FREEZE_RELATIVE = Path("artifacts/empirical/spec-search.freeze.json")
FREEZE_TRUST_BOUNDARY = (
    "This record makes later edits to the declared confirmation set detectable. "
    "It does not authenticate who froze the plan or prove that every attempted command was logged."
)
CANDIDATE_COLUMNS = {
    "candidate_transformations": "transformation",
    "candidate_measures": "measure",
    "candidate_estimators": "estimator",
    "candidate_samples": "sample",
}
DIMENSIONS = {"transformation", "measure", "estimator", "sample"}
SPEC_DIMENSION_FIELDS = ("transformation", "measure", "estimator", "sample")
SPEC_BASELINE_FIELDS = ("controls", "fixed_effects", "vcov")
SPEC_FIELDS = (*SPEC_DIMENSION_FIELDS, *SPEC_BASELINE_FIELDS)
LOG_FIELDS = {
    "spec_id",
    "search_target",
    "transformation",
    "measure",
    "estimator",
    "sample",
    "controls",
    "fixed_effects",
    "vcov",
    "coefficient",
    "std_error",
    "p_value",
    "n",
    "status",
    "retention_reason",
    "source_do",
    "source_log",
}


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _nonempty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _candidate_sets(plan: dict[str, Any], path: Path, report: Report) -> dict[str, list[str]]:
    candidates: dict[str, list[str]] = {}
    for field in CANDIDATE_COLUMNS:
        values = plan.get(field, [])
        if not isinstance(values, list) or any(not _nonempty_string(value) for value in values):
            report.add(
                "error",
                "spec_search_schema",
                f"{field} must be an array of non-empty strings.",
                path,
            )
            candidates[field] = []
            continue
        normalized = [str(value).strip() for value in values]
        if duplicates(normalized):
            report.add(
                "error",
                "spec_search_candidates",
                f"{field} contains duplicate candidates.",
                path,
            )
        candidates[field] = normalized
    return candidates


def _planned_specs(
    plan: dict[str, Any],
    path: Path,
    report: Report,
    candidates: dict[str, list[str]],
    *,
    required: bool,
) -> dict[str, dict[str, str]]:
    raw_specs = plan.get("candidate", [])
    if not isinstance(raw_specs, list) or any(not isinstance(value, dict) for value in raw_specs):
        report.add("error", "spec_search_schema", "candidate must be an array of tables.", path)
        return {}
    if required and not raw_specs:
        report.add(
            "error",
            "spec_search_candidates",
            "Frozen confirmation plan must declare each exact candidate specification.",
            path,
        )
        return {}

    planned: dict[str, dict[str, str]] = {}
    combinations: set[tuple[str, ...]] = set()
    for index, raw_spec in enumerate(raw_specs, 1):
        spec_id = raw_spec.get("spec_id")
        if not _nonempty_string(spec_id):
            report.add("error", "spec_search_candidate", f"Candidate {index} lacks spec_id.", path)
            continue
        spec_id = str(spec_id).strip()
        if spec_id in planned:
            report.add("error", "spec_search_candidate", f"Duplicate candidate spec_id: {spec_id}", path)
            continue
        normalized: dict[str, str] = {}
        valid = True
        for field in SPEC_FIELDS:
            value = raw_spec.get(field)
            if not _nonempty_string(value):
                report.add(
                    "error",
                    "spec_search_candidate",
                    f"Candidate {spec_id!r} lacks {field}.",
                    path,
                )
                valid = False
                continue
            normalized[field] = str(value).strip()
            declared_field = f"candidate_{field}s"
            if field in SPEC_DIMENSION_FIELDS and normalized[field] not in candidates.get(declared_field, []):
                report.add(
                    "error",
                    "spec_search_candidate",
                    f"Candidate {spec_id!r} uses undeclared {field}: {normalized[field]!r}.",
                    path,
                )
                valid = False
        if not valid:
            continue
        combination = tuple(normalized[field] for field in SPEC_FIELDS)
        if combination in combinations:
            report.add(
                "error",
                "spec_search_candidate",
                f"Candidate {spec_id!r} duplicates an exact specification combination.",
                path,
            )
            continue
        combinations.add(combination)
        planned[spec_id] = normalized

    if required and planned:
        for declared_field, log_field in CANDIDATE_COLUMNS.items():
            used = {spec[log_field] for spec in planned.values()}
            unused = sorted(set(candidates.get(declared_field, [])) - used)
            if unused:
                report.add(
                    "error",
                    "spec_search_candidate",
                    f"Declared {log_field} values lack exact candidate rows: {', '.join(unused)}.",
                    path,
                )
    return planned


def _validate_plan(
    plan: dict[str, Any],
    path: Path,
    report: Report,
) -> tuple[dict[str, list[str]], dict[str, dict[str, str]]]:
    if plan.get("format_version") != 1:
        report.add("error", "spec_search_schema", "Specification plan must use format_version=1.", path)
    status = plan.get("status")
    mode = plan.get("mode")
    if status not in {"inactive", "planned", "frozen", "complete"}:
        report.add("error", "spec_search_status", f"Invalid specification-search status: {status!r}", path)
    if mode not in {"discovery", "confirmation"}:
        report.add("error", "spec_search_mode", f"Invalid specification-search mode: {mode!r}", path)
    if not isinstance(plan.get("frozen_before_execution"), bool):
        report.add(
            "error",
            "spec_search_schema",
            "frozen_before_execution must be a boolean.",
            path,
        )

    candidates = _candidate_sets(plan, path, report)
    frozen_or_complete = status in {"frozen", "complete"}
    if frozen_or_complete:
        if mode != "confirmation":
            report.add(
                "error",
                "spec_search_mode",
                "Only confirmation searches use frozen or complete status.",
                path,
            )
        for field in ("search_target", "theoretical_support", "fixed_baseline", "stopping_condition"):
            if not _nonempty_string(plan.get(field)):
                report.add("error", "spec_search_incomplete", f"Frozen plan lacks {field}.", path)
        for field, values in candidates.items():
            if not values:
                report.add(
                    "error",
                    "spec_search_candidates",
                    f"Frozen confirmation plan has no values in {field}.",
                    path,
                )
        dimension_order = plan.get("dimension_order")
        if (
            not isinstance(dimension_order, list)
            or not dimension_order
            or any(not _nonempty_string(value) or value not in DIMENSIONS for value in dimension_order)
        ):
            report.add(
                "error",
                "spec_search_schema",
                "dimension_order must be a non-empty array of declared dimension names.",
                path,
            )
        elif duplicates(str(value) for value in dimension_order):
            report.add("error", "spec_search_schema", "dimension_order contains duplicates.", path)
        if plan.get("frozen_before_execution") is not True:
            report.add(
                "error",
                "spec_search_not_frozen",
                "A frozen or complete plan must be frozen before execution.",
                path,
            )
    planned = _planned_specs(
        plan,
        path,
        report,
        candidates,
        required=frozen_or_complete,
    )
    return candidates, planned


def _frozen_definition(plan: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "format_version",
        "mode",
        "search_target",
        "theoretical_support",
        "fixed_baseline",
        *CANDIDATE_COLUMNS.keys(),
        "candidate",
        "dimension_order",
        "stopping_condition",
    )
    return {key: plan.get(key) for key in keys}


def _replace_root_assignment(text: str, key: str, value: str) -> str:
    pattern = re.compile(rf"(?m)^{re.escape(key)}\s*=\s*[^\n]+$")
    updated, count = pattern.subn(f"{key} = {value}", text, count=1)
    if count != 1:
        raise ValueError(f"specification plan must contain exactly one root {key} assignment")
    return updated


def freeze_spec_search(project: Path) -> Report:
    project = project.resolve()
    plan_path = project / PLAN_RELATIVE
    report = Report(metadata={"project": str(project), "plan": str(plan_path)})
    if not project.is_dir() or not plan_path.is_file():
        report.add("error", "spec_search_freeze", "Specification-search project or plan is missing.", plan_path)
        return report
    try:
        plan = load_toml(plan_path)
    except (OSError, ValueError) as exc:
        report.add("error", "spec_search_schema", str(exc), plan_path)
        return report
    if plan.get("status") != "planned" or plan.get("mode") != "confirmation":
        report.add(
            "error",
            "spec_search_freeze_state",
            "Freeze requires a planned confirmation search.",
            plan_path,
        )
        return report

    preview = dict(plan)
    preview["status"] = "frozen"
    preview["frozen_before_execution"] = True
    _validate_plan(preview, plan_path, report)
    if report.errors:
        return report
    try:
        text = plan_path.read_text(encoding="utf-8")
        text = _replace_root_assignment(text, "status", '"frozen"')
        text = _replace_root_assignment(text, "frozen_before_execution", "true")
        write_text(plan_path, text)
        frozen_plan = load_toml(plan_path)
        definition = _frozen_definition(frozen_plan)
        manifest = {
            "format_version": 1,
            "kind": "econos.spec-search.confirmation-freeze",
            "frozen_at": _now(),
            "plan_path": PLAN_RELATIVE.as_posix(),
            "definition_sha256": sha256_json(definition),
            "definition": definition,
            "trust_boundary": FREEZE_TRUST_BOUNDARY,
        }
        manifest_path = project / FREEZE_RELATIVE
        write_json(manifest_path, manifest)
    except (OSError, TypeError, ValueError) as exc:
        report.add("error", "spec_search_freeze", str(exc), plan_path)
        return report
    report.metadata.update(
        {
            "freeze_manifest": str(manifest_path),
            "definition_sha256": manifest["definition_sha256"],
            "status": "frozen",
        }
    )
    return report


def _safe_exploration_path(project: Path, value: Any) -> Path | None:
    if not _nonempty_string(value):
        return None
    relative = Path(str(value))
    if relative.is_absolute():
        return None
    resolved = (project / relative).resolve()
    root = (project / "explorations").resolve()
    return resolved if resolved.is_relative_to(root) else None


def _validate_search_log(
    project: Path,
    plan: dict[str, Any],
    candidates: dict[str, list[str]],
    planned_specs: dict[str, dict[str, str]],
    report: Report,
) -> None:
    path = project / LOG_RELATIVE
    try:
        rows = load_csv(path)
    except (OSError, UnicodeError, ValueError) as exc:
        report.add("error", "spec_search_log", str(exc), path)
        return
    if path.is_file():
        first_line = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        header = set(first_line[0].split(",")) if first_line else set()
    else:
        header = set()
    missing = sorted(LOG_FIELDS - header)
    if missing:
        report.add("error", "spec_search_log", f"Search log lacks columns: {', '.join(missing)}", path)
        return

    status = plan.get("status")
    if status == "complete" and not rows:
        report.add("error", "spec_search_log_empty", "Completed search has no logged specifications.", path)
    spec_ids: list[str] = []
    observed: dict[str, set[str]] = {field: set() for field in CANDIDATE_COLUMNS}
    for line, row in enumerate(rows, 2):
        spec_id = row.get("spec_id", "").strip()
        spec_ids.append(spec_id)
        if not spec_id:
            report.add("error", "spec_search_log", "Search row lacks spec_id.", path, line)
        planned_spec = planned_specs.get(spec_id)
        if spec_id and planned_spec is None:
            report.add(
                "error",
                "spec_search_unplanned_spec",
                f"Search log contains a specification absent from the frozen exact candidate set: {spec_id!r}.",
                path,
                line,
            )
        if row.get("search_target", "").strip() != str(plan.get("search_target", "")).strip():
            report.add(
                "error",
                "spec_search_target_mismatch",
                f"Specification {spec_id!r} changes the frozen search target.",
                path,
                line,
            )
        for field, column in CANDIDATE_COLUMNS.items():
            value = row.get(column, "").strip()
            observed[field].add(value)
            if value not in candidates.get(field, []):
                report.add(
                    "error",
                    "spec_search_undeclared_candidate",
                    f"Specification {spec_id!r} uses undeclared {column}: {value!r}.",
                    path,
                    line,
                )
            if planned_spec is not None and value != planned_spec[column]:
                report.add(
                    "error",
                    "spec_search_candidate_mismatch",
                    f"Specification {spec_id!r} changes frozen {column} from {planned_spec[column]!r} to {value!r}.",
                    path,
                    line,
                )
        for column in SPEC_BASELINE_FIELDS:
            value = row.get(column, "").strip()
            if planned_spec is not None and value != planned_spec[column]:
                report.add(
                    "error",
                    "spec_search_candidate_mismatch",
                    f"Specification {spec_id!r} changes frozen {column} from {planned_spec[column]!r} to {value!r}.",
                    path,
                    line,
                )
        if not row.get("status", "").strip() or not row.get("retention_reason", "").strip():
            report.add(
                "error",
                "spec_search_retention",
                f"Specification {spec_id!r} requires status and retention_reason.",
                path,
                line,
            )
        numeric_values = [row.get(field, "").strip() for field in ("coefficient", "std_error", "p_value", "n")]
        if any(numeric_values) and not all(numeric_values):
            report.add(
                "error",
                "spec_search_numeric",
                f"Specification {spec_id!r} has a partial numeric result.",
                path,
                line,
            )
        elif all(numeric_values):
            try:
                coefficient, std_error, p_value, sample_size = (float(value) for value in numeric_values)
                if (
                    not all(math.isfinite(value) for value in (coefficient, std_error, p_value, sample_size))
                    or std_error < 0
                    or not 0 <= p_value <= 1
                    or sample_size < 0
                    or not sample_size.is_integer()
                ):
                    raise ValueError
            except ValueError:
                report.add(
                    "error",
                    "spec_search_numeric",
                    f"Specification {spec_id!r} has invalid numeric output.",
                    path,
                    line,
                )
        for column in ("source_do", "source_log"):
            source = _safe_exploration_path(project, row.get(column))
            if source is None:
                report.add(
                    "error",
                    "spec_search_source",
                    f"Specification {spec_id!r} {column} must stay under explorations/.",
                    path,
                    line,
                )
            elif status == "complete" and not source.is_file():
                report.add(
                    "error",
                    "spec_search_source",
                    f"Specification {spec_id!r} {column} does not exist.",
                    source,
                    line,
                )
    for repeated in sorted(duplicates(spec_ids)):
        report.add("error", "spec_search_duplicate", f"Duplicate spec_id: {repeated}", path)
    if status == "complete":
        missing_specs = sorted(set(planned_specs) - set(spec_ids))
        if missing_specs:
            report.add(
                "error",
                "spec_search_incomplete_coverage",
                f"Completed search omits frozen candidate IDs: {', '.join(missing_specs)}.",
                path,
            )
        for field, declared in candidates.items():
            missing_values = sorted(set(declared) - observed[field])
            if missing_values:
                report.add(
                    "error",
                    "spec_search_incomplete_coverage",
                    f"Completed search never logs declared {CANDIDATE_COLUMNS[field]} values: {', '.join(missing_values)}.",
                    path,
                )


def verify_spec_search(project: Path) -> Report:
    project = project.resolve()
    plan_path = project / PLAN_RELATIVE
    report = Report(metadata={"project": str(project), "plan": str(plan_path)})
    if not plan_path.is_file():
        report.add("error", "spec_search_missing", "Specification-search plan is missing.", plan_path)
        return report
    try:
        plan = load_toml(plan_path)
    except (OSError, ValueError) as exc:
        report.add("error", "spec_search_schema", str(exc), plan_path)
        return report
    candidates, planned_specs = _validate_plan(plan, plan_path, report)
    if plan.get("mode") != "confirmation" or plan.get("status") not in {"frozen", "complete"}:
        return report

    manifest_path = project / FREEZE_RELATIVE
    if not manifest_path.is_file():
        report.add(
            "error",
            "spec_search_freeze_missing",
            "Frozen confirmation plan lacks an econos freeze record.",
            manifest_path,
        )
    else:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            report.add("error", "spec_search_freeze", str(exc), manifest_path)
            manifest = None
        if not isinstance(manifest, dict):
            report.add(
                "error",
                "spec_search_freeze",
                "Freeze record must be a JSON object.",
                manifest_path,
            )
        else:
            definition = _frozen_definition(plan)
            if (
                manifest.get("format_version") != 1
                or manifest.get("kind") != "econos.spec-search.confirmation-freeze"
                or manifest.get("plan_path") != PLAN_RELATIVE.as_posix()
                or manifest.get("trust_boundary") != FREEZE_TRUST_BOUNDARY
            ):
                report.add("error", "spec_search_freeze", "Freeze record schema is invalid.", manifest_path)
            if (
                manifest.get("definition") != definition
                or manifest.get("definition_sha256") != sha256_json(definition)
            ):
                report.add(
                    "error",
                    "spec_search_freeze_changed",
                    "Declared confirmation candidates changed after the plan was frozen.",
                    plan_path,
                )
            frozen_at = manifest.get("frozen_at")
            try:
                parsed = datetime.fromisoformat(str(frozen_at).replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    raise ValueError
            except ValueError:
                report.add("error", "spec_search_freeze", "Freeze timestamp is invalid.", manifest_path)
    _validate_search_log(project, plan, candidates, planned_specs, report)
    if not report.errors:
        report.metadata.update(
            {
                "status": plan.get("status"),
                "mode": plan.get("mode"),
                "freeze_manifest": str(manifest_path),
                "tamper_evident": True,
            }
        )
    return report
