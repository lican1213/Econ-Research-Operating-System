from __future__ import annotations

import math
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .common import Report, load_csv, load_toml, sha256_file, write_json, write_text
from .provenance import MANIFEST_RELATIVE, require_results_manifest
from .stata_syntax import referenced_dofiles


THEORY_BOUNDARIES = (
    "Do not infer a theory from coefficient significance.",
    "Do not change empirical definitions or result values.",
    "Do not claim a mechanism is causal unless the supplied design identifies that mechanism.",
    "Treat null and imprecise estimates as facts to explain, not results to omit.",
)

def _numeric_result(row: dict[str, str]) -> dict[str, Any]:
    converted: dict[str, Any] = dict(row)
    required_text = (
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
        "source_do",
        "source_log",
        "data_fingerprint",
        "economic_magnitude",
        "economic_unit",
    )
    for field in required_text:
        if not row.get(field, "").strip():
            raise ValueError(f"formal result is missing {field}: {row.get('result_id', '')}")
    for field in ("coefficient", "std_error", "p_value", "ci_low", "ci_high"):
        value = row.get(field, "").strip()
        if not value:
            raise ValueError(f"formal result is missing {field}: {row.get('result_id', '')}")
        parsed = float(value)
        if not math.isfinite(parsed):
            raise ValueError(f"formal result contains non-finite {field}: {row.get('result_id', '')}")
        if field == "std_error" and parsed < 0:
            raise ValueError(f"formal result contains negative std_error: {row.get('result_id', '')}")
        if field == "p_value" and not 0 <= parsed <= 1:
            raise ValueError(f"formal result contains invalid p_value: {row.get('result_id', '')}")
        converted[field] = parsed
    value = row.get("n", "").strip()
    if not value:
        raise ValueError(f"formal result is missing n: {row.get('result_id', '')}")
    parsed_n = float(value)
    if not math.isfinite(parsed_n) or parsed_n <= 0 or not parsed_n.is_integer():
        raise ValueError(f"formal result contains invalid n: {row.get('result_id', '')}")
    converted["n"] = int(parsed_n)
    if (
        converted["ci_low"] is not None
        and converted["ci_high"] is not None
        and converted["ci_low"] > converted["ci_high"]
    ):
        raise ValueError(f"formal result has an inverted confidence interval: {row.get('result_id', '')}")
    if not converted["ci_low"] <= converted["coefficient"] <= converted["ci_high"]:
        raise ValueError(
            f"formal result confidence interval excludes its point estimate: {row.get('result_id', '')}"
        )
    return converted


def _reachable_dofiles(project: Path, master: Path) -> set[Path]:
    reachable = {master}
    pending = [master]
    while pending:
        current = pending.pop()
        text = current.read_text(encoding="utf-8-sig", errors="replace")
        for reference in referenced_dofiles(text):
            candidate = (project / reference).resolve()
            if not candidate.is_relative_to(project) or not candidate.is_file():
                continue
            if candidate not in reachable:
                reachable.add(candidate)
                pending.append(candidate)
    return reachable


def _validate_provenance(
    project: Path,
    result: dict[str, Any],
    reachable_dofiles: set[Path],
) -> None:
    source_do = (project / str(result["source_do"])).resolve()
    source_log = (project / str(result["source_log"])).resolve()
    formal_roots = tuple(
        (project / f"dofiles/0{stage}_{name}").resolve()
        for stage, name in ((1, "clean"), (2, "construct"), (3, "analysis"), (4, "output"))
    )
    logs_root = (project / "logs").resolve()
    if not any(source_do == root or source_do.is_relative_to(root) for root in formal_roots):
        raise ValueError(f"formal result source_do is outside the formal chain: {result['result_id']}")
    if source_do not in reachable_dofiles:
        raise ValueError(f"formal result source_do is not reachable from the master: {result['result_id']}")
    if not source_log.is_relative_to(logs_root):
        raise ValueError(f"formal result source_log is outside logs/: {result['result_id']}")
    if not source_do.is_file() or not source_log.is_file():
        raise ValueError(f"formal result provenance file is missing: {result['result_id']}")


def _markdown_cell(value: Any) -> str:
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")


def build_theory_evidence(
    *,
    generated_at: str,
    research: dict[str, Any],
    project_metadata: dict[str, Any],
    data_readiness: dict[str, Any],
    identification: dict[str, Any],
    formal_results: list[dict[str, Any]],
    robustness_tests: list[dict[str, Any]],
    mechanism_evidence: list[dict[str, Any]],
    results_manifest_sha256: str,
    results_manifest_sealed_at: str,
) -> dict[str, Any]:
    robustness_evidence = [
        record
        for record in robustness_tests
        if isinstance(record.get("result_ids"), list) and record.get("result_ids")
    ]
    mechanism_results = [
        record
        for record in mechanism_evidence
        if isinstance(record.get("result_ids"), list) and record.get("result_ids")
    ]
    null_or_imprecise_results = [
        result
        for result in formal_results
        if result.get("p_value") is not None and float(result["p_value"]) > 0.10
    ]
    fact_patterns = [
        {
            "result_id": result.get("result_id"),
            "fact": result.get("economic_magnitude")
            or f"coefficient={result.get('coefficient')}, p={result.get('p_value')}",
        }
        for result in formal_results
    ]
    scope_boundaries = identification.get("scope_boundaries", [])
    boundaries = [str(value) for value in scope_boundaries]
    boundaries.extend(THEORY_BOUNDARIES)
    return {
        "format_version": 1,
        "generated_at": generated_at,
        "research": research,
        "project": project_metadata,
        "data_readiness": data_readiness,
        "identification": identification,
        "results": formal_results,
        "null_or_imprecise_results": null_or_imprecise_results,
        "facts_requiring_explanation": fact_patterns,
        "robustness_tests": robustness_evidence,
        "mechanism_evidence": mechanism_results,
        "prohibited_overinterpretations": boundaries,
        "boundaries": boundaries,
        "results_manifest": {
            "path": MANIFEST_RELATIVE.as_posix(),
            "sha256": results_manifest_sha256,
            "sealed_at": results_manifest_sealed_at,
        },
    }


def package_theory(project: Path, output_dir: Path | None = None) -> Report:
    project = project.resolve()
    output_dir = (output_dir or project / "handoff").resolve()
    report = Report(metadata={"project": str(project), "output_dir": str(output_dir)})
    handoff_root = (project / "handoff").resolve()
    if not handoff_root.is_relative_to(project) or not output_dir.is_relative_to(handoff_root):
        report.add(
            "error",
            "theory_output_scope",
            "Opus handoff files must stay under the project handoff/ directory.",
            output_dir,
        )
        return report
    try:
        research_config = load_toml(project / "research.toml")
        identification = load_toml(project / "artifacts/research/identification-card.toml")
        data_readiness = load_toml(project / "artifacts/research/data-readiness.toml")
        robustness = load_toml(project / "artifacts/research/robustness-plan.toml")
        mechanisms = load_toml(project / "artifacts/research/mechanism-map.toml")
        result_rows = load_csv(project / "artifacts/empirical/results.csv")
    except (OSError, ValueError) as exc:
        report.add("error", "theory_input", str(exc), project)
        return report

    research = research_config.get("research", {})
    project_metadata = research_config.get("project", {})
    paths = research_config.get("paths", {})
    robustness_tests = robustness.get("test", [])
    mechanism_evidence = mechanisms.get("mechanism", [])
    if not all(isinstance(value, dict) for value in (research, project_metadata, paths)):
        report.add(
            "error",
            "theory_input",
            "research, project, and paths must be TOML tables.",
            project / "research.toml",
        )
        return report
    if (
        not isinstance(robustness_tests, list)
        or any(not isinstance(value, dict) for value in robustness_tests)
        or not isinstance(mechanism_evidence, list)
        or any(not isinstance(value, dict) for value in mechanism_evidence)
    ):
        report.add(
            "error",
            "theory_input",
            "robustness test and mechanism entries must be arrays of tables.",
            project,
        )
        return report
    if not isinstance(identification, dict) or not isinstance(data_readiness, dict):
        report.add(
            "error",
            "theory_input",
            "Identification and data-readiness artifacts must be TOML tables.",
            project,
        )
        return report
    if identification.get("format_version") != 1 or identification.get("status") != "ready":
        report.add(
            "error",
            "theory_identification",
            "Identification card must be format_version=1 and status='ready' before theory packaging.",
            project / "artifacts/research/identification-card.toml",
        )
    if data_readiness.get("format_version") != 1 or data_readiness.get("status") != "ready":
        report.add(
            "error",
            "theory_data_readiness",
            "Data readiness must be format_version=1 and status='ready' before theory packaging.",
            project / "artifacts/research/data-readiness.toml",
        )
    if not isinstance(identification.get("causal_language_allowed"), bool):
        report.add(
            "error",
            "theory_identification",
            "causal_language_allowed must be a boolean before theory packaging.",
            project / "artifacts/research/identification-card.toml",
        )
        return report
    for key in (
        "question",
        "contribution",
        "theory_support",
        "estimand",
        "treatment",
        "outcome",
        "unit",
        "period",
    ):
        if not isinstance(research.get(key), str) or not str(research.get(key)).strip():
            report.add(
                "error",
                "theory_input",
                f"research.{key} must be complete before theory packaging.",
                project / "research.toml",
            )
    for key in ("design", "estimand", "treatment", "outcome", "comparison", "estimator", "vcov"):
        if not isinstance(identification.get(key), str) or not str(identification.get(key)).strip():
            report.add(
                "error",
                "theory_identification",
                f"identification {key} must be complete before theory packaging.",
                project / "artifacts/research/identification-card.toml",
            )
    for key in ("estimand", "treatment", "outcome"):
        if (
            isinstance(research.get(key), str)
            and isinstance(identification.get(key), str)
            and str(research.get(key)).strip() != str(identification.get(key)).strip()
        ):
            report.add(
                "error",
                "theory_contract_mismatch",
                f"research.{key} differs from identification-card {key}.",
                project / "artifacts/research/identification-card.toml",
            )
    sources = data_readiness.get("sources")
    if (
        not isinstance(sources, list)
        or not sources
        or any(not isinstance(value, str) or not value.strip() for value in sources)
    ):
        report.add(
            "error",
            "theory_data_readiness",
            "data-readiness sources must contain at least one non-empty source.",
            project / "artifacts/research/data-readiness.toml",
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
        if not isinstance(data_readiness.get(key), str) or not str(data_readiness.get(key)).strip():
            report.add(
                "error",
                "theory_data_readiness",
                f"data-readiness {key} must be complete before theory packaging.",
                project / "artifacts/research/data-readiness.toml",
            )
    if data_readiness.get("access_confirmed") is not True:
        report.add(
            "error",
            "theory_data_readiness",
            "Data access must be confirmed before theory packaging.",
            project / "artifacts/research/data-readiness.toml",
        )
    identification_arrays = {
        key: identification.get(key, [])
        for key in ("assumptions", "threats", "diagnostics", "falsification_tests", "scope_boundaries")
    }
    if any(
        not isinstance(values, list)
        or any(not isinstance(value, str) or not value.strip() for value in values)
        for values in identification_arrays.values()
    ):
        report.add(
            "error",
            "theory_identification",
            "Identification arrays must contain non-empty strings only.",
            project / "artifacts/research/identification-card.toml",
        )
    elif identification.get("causal_language_allowed") is True and not identification_arrays["assumptions"]:
        report.add(
            "error",
            "theory_identification",
            "Causal identification requires recorded assumptions before theory packaging.",
            project / "artifacts/research/identification-card.toml",
        )
    if report.errors:
        return report

    master_value = str(paths.get("master_dofile", "dofiles/00_master.do"))
    master_relative = Path(master_value)
    master = (project / master_relative).resolve()
    if master_relative.is_absolute() or not master.is_relative_to(project) or not master.is_file():
        report.add("error", "theory_input", "A valid in-project master do-file is required.", project / "research.toml")
        return report
    reachable_dofiles = _reachable_dofiles(project, master)

    try:
        provenance_manifest = require_results_manifest(project, rows=result_rows)
        formal_results = []
        for row in result_rows:
            if row.get("status") != "formal":
                continue
            result = _numeric_result(row)
            _validate_provenance(project, result, reachable_dofiles)
            if str(result.get("data_fingerprint", "")).strip() != str(
                data_readiness.get("data_fingerprint", "")
            ).strip():
                raise ValueError(
                    f"formal result data fingerprint differs from data-readiness: {result.get('result_id', '')}"
                )
            formal_results.append(result)
    except ValueError as exc:
        report.add("error", "theory_result", str(exc), project / "artifacts/empirical/results.csv")
        return report
    if not formal_results:
        report.add(
            "error",
            "no_formal_results",
            "Theory handoff requires at least one result with status='formal'.",
            project / "artifacts/empirical/results.csv",
        )
        return report

    formal_result_ids = {str(result.get("result_id", "")) for result in formal_results}
    for artifact_name, records, required_fields in (
        (
            "robustness test",
            robustness_tests,
            ("test_id", "threat", "rationale", "method", "expected_diagnostic", "status"),
        ),
        (
            "mechanism",
            mechanism_evidence,
            (
                "mechanism_id",
                "classification",
                "theoretical_source",
                "prediction",
                "falsification",
                "measure",
                "timing",
                "status",
            ),
        ),
    ):
        for record in records:
            linked = record.get("result_ids", [])
            if not isinstance(linked, list) or any(not isinstance(value, str) for value in linked):
                report.add(
                    "error",
                    "theory_result_mapping",
                    f"Each {artifact_name} result_ids field must be an array of strings.",
                    project,
                )
                continue
            if linked:
                missing_fields = [
                    field
                    for field in required_fields
                    if not isinstance(record.get(field), str) or not str(record.get(field)).strip()
                ]
                if missing_fields:
                    report.add(
                        "error",
                        "theory_result_mapping",
                        f"Linked {artifact_name} record lacks: {', '.join(missing_fields)}.",
                        project,
                    )
                if artifact_name == "mechanism":
                    classification = record.get("classification")
                    causal_mediation = record.get("causal_mediation_claim")
                    if classification not in {
                        "mechanism",
                        "channel",
                        "heterogeneity",
                        "causal_mediation",
                    }:
                        report.add(
                            "error",
                            "theory_result_mapping",
                            f"Linked mechanism has invalid classification: {classification!r}.",
                            project,
                        )
                    if not isinstance(causal_mediation, bool):
                        report.add(
                            "error",
                            "theory_result_mapping",
                            "Linked mechanism causal_mediation_claim must be a boolean.",
                            project,
                        )
                    elif causal_mediation and (
                        classification != "causal_mediation"
                        or identification.get("causal_language_allowed") is not True
                    ):
                        report.add(
                            "error",
                            "theory_result_mapping",
                            "Linked causal mediation evidence exceeds the identification boundary.",
                            project,
                        )
            unknown = sorted(set(linked) - formal_result_ids)
            if unknown:
                report.add(
                    "error",
                    "theory_result_mapping",
                    f"{artifact_name.title()} links results absent from the formal handoff: {', '.join(unknown)}.",
                    project,
                )
    if report.errors:
        return report

    generated_at = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    evidence = build_theory_evidence(
        generated_at=generated_at,
        research=research,
        project_metadata=project_metadata,
        data_readiness=data_readiness,
        identification=identification,
        formal_results=formal_results,
        robustness_tests=robustness_tests,
        mechanism_evidence=mechanism_evidence,
        results_manifest_sha256=sha256_file(project / MANIFEST_RELATIVE),
        results_manifest_sealed_at=str(provenance_manifest.get("sealed_at", "")),
    )
    null_or_imprecise_results = evidence["null_or_imprecise_results"]
    boundaries = evidence["boundaries"]

    markdown: list[str] = [
        "# Opus 4.6 theory handoff",
        "",
        "> This package supplies empirical facts and boundaries. It does not prescribe a model or equation.",
        "",
        "## Research question",
        "",
        str(research.get("question", "")),
        "",
        "## Estimand and variables",
        "",
        f"- Estimand: {research.get('estimand', '')}",
        f"- Treatment/exposure: {research.get('treatment', '')}",
        f"- Outcome: {research.get('outcome', '')}",
        f"- Unit and period: {research.get('unit', '')}; {research.get('period', '')}",
        "",
        "## Identification boundary",
        "",
        f"- Design: {identification.get('design', '')}",
        f"- Comparison: {identification.get('comparison', '')}",
        f"- Estimator: {identification.get('estimator', '')}",
        f"- Causal language allowed: {identification.get('causal_language_allowed') is True}",
        "",
        "## Formal empirical facts",
        "",
        "| Result ID | Outcome | Term | Coefficient | Reported CI | p-value | Economic magnitude | N | Table/column |",
        "|---|---|---|---:|---|---:|---|---:|---|",
    ]
    for result in formal_results:
        markdown.append(
            "| "
            + " | ".join(
                _markdown_cell(value)
                for value in (
                    result.get("result_id"),
                    result.get("outcome"),
                    result.get("term") or result.get("treatment"),
                    result.get("coefficient"),
                    f"[{result.get('ci_low')}, {result.get('ci_high')}]",
                    result.get("p_value"),
                    f"{result.get('economic_magnitude', '')} ({result.get('economic_unit', '')})",
                    result.get("n"),
                    f"{result.get('table_id')}/{result.get('column_id')}",
                )
            )
            + " |"
        )
    markdown.extend(["", "## Null or imprecise facts", ""])
    if null_or_imprecise_results:
        markdown.extend(
            f"- {result.get('result_id')}: coefficient={result.get('coefficient')}, "
            f"reported CI=[{result.get('ci_low')}, {result.get('ci_high')}], p={result.get('p_value')}."
            for result in null_or_imprecise_results
        )
    else:
        markdown.append("- None among the supplied formal results.")
    markdown.extend(["", "## Facts requiring explanation", ""])
    markdown.extend(
        f"- {item['result_id']}: {item['fact']}"
        for item in evidence["facts_requiring_explanation"]
    )
    markdown.extend(["", "## Boundaries", ""])
    markdown.extend(f"- {boundary}" for boundary in boundaries)
    markdown.extend(
        [
            "",
            "## Requested theory task",
            "",
            "Explain the joint pattern of the supplied formal results, including null findings, with the smallest defensible extension of an established economic mechanism. State assumptions, derive predictions, and keep every empirical implication linked to a supplied result ID. Do not revise the data, identification, or empirical claims.",
            "",
        ]
    )

    brief_path = output_dir / "opus_theory_brief.md"
    evidence_path = output_dir / "opus_evidence.json"
    return_contract_path = output_dir / "opus_return_contract.json"
    return_instructions_path = output_dir / "opus_return_instructions.md"
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        write_text(brief_path, "\n".join(markdown))
        write_json(evidence_path, evidence)
        evidence_sha256 = sha256_file(evidence_path)
        write_json(
            return_contract_path,
            {
                "format_version": 1,
                "model": "",
                "evidence_sha256": evidence_sha256,
                "theory": {
                    "benchmark_model": "",
                    "assumptions": [
                        {"assumption_id": "A1", "statement": "", "citation_keys": []}
                    ],
                    "mechanism": "",
                    "equilibrium_results": [
                        {"equilibrium_id": "E1", "statement": "", "derivation": ""}
                    ],
                    "predictions": [
                        {"prediction_id": "P1", "statement": "", "test_status": "tested"}
                    ],
                    "empirical_mapping": [
                        {
                            "prediction_id": "P1",
                            "relationship": "consistent",
                            "result_ids": [],
                            "interpretation": "",
                        }
                    ],
                    "scope_conditions": [],
                    "unresolved_tensions": [],
                },
            },
        )
        write_text(
            return_instructions_path,
            "\n".join(
                [
                    "# Opus return instructions",
                    "",
                    "Return two files: a completed JSON object following `opus_return_contract.json` and a Markdown theory-and-hypotheses section.",
                    "Do not change `evidence_sha256`. Use only result IDs present in `opus_evidence.json`.",
                    "A tested prediction requires supplied result IDs; an untested prediction uses `test_status=not_tested`, `relationship=not_tested`, and no result IDs.",
                    "Citations, if used, must use keys already present in the EconOS project bibliography.",
                    "The import gate validates structure and evidence mapping; it does not certify the economics. Independent approval remains required.",
                    "",
                ]
            ),
        )
    except (OSError, TypeError, ValueError) as exc:
        report.add("error", "theory_output", str(exc), output_dir)
        return report
    report.metadata.update(
        {
            "brief": str(brief_path),
            "evidence": str(evidence_path),
            "return_contract": str(return_contract_path),
            "return_instructions": str(return_instructions_path),
            "formal_result_count": len(formal_results),
        }
    )
    return report
