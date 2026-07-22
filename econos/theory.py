from __future__ import annotations

import math
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .common import Report, load_csv, load_toml, sha256_file, write_json, write_text
from .provenance import MANIFEST_RELATIVE, require_results_manifest


DOFILE_REFERENCE = re.compile(r"[\"'](?P<path>[^\"']+\.do)[\"']", re.IGNORECASE)


def _numeric_result(row: dict[str, str]) -> dict[str, Any]:
    converted: dict[str, Any] = dict(row)
    required_text = (
        "result_id",
        "table_id",
        "column_id",
        "outcome",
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
    if not math.isfinite(parsed_n) or parsed_n < 0 or not parsed_n.is_integer():
        raise ValueError(f"formal result contains invalid n: {row.get('result_id', '')}")
    converted["n"] = int(parsed_n)
    if (
        converted["ci_low"] is not None
        and converted["ci_high"] is not None
        and converted["ci_low"] > converted["ci_high"]
    ):
        raise ValueError(f"formal result has an inverted confidence interval: {row.get('result_id', '')}")
    return converted


def _reachable_dofiles(project: Path, master: Path) -> set[Path]:
    reachable = {master}
    pending = [master]
    while pending:
        current = pending.pop()
        text = current.read_text(encoding="utf-8-sig", errors="replace")
        for match in DOFILE_REFERENCE.finditer(text):
            candidate = (project / match.group("path")).resolve()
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


def package_theory(project: Path, output_dir: Path | None = None) -> Report:
    project = project.resolve()
    output_dir = (output_dir or project / "handoff").resolve()
    report = Report(metadata={"project": str(project), "output_dir": str(output_dir)})
    try:
        research_config = load_toml(project / "research.toml")
        identification = load_toml(project / "artifacts/research/identification-card.toml")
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
    if not isinstance(robustness_tests, list) or not isinstance(mechanism_evidence, list):
        report.add(
            "error",
            "theory_input",
            "robustness test and mechanism entries must be arrays of tables.",
            project,
        )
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

    generated_at = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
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
    boundaries = [str(value) for value in identification.get("scope_boundaries", [])]
    boundaries.extend(
        [
            "Do not infer a theory from coefficient significance.",
            "Do not change empirical definitions or result values.",
            "Do not claim a mechanism is causal unless the supplied design identifies that mechanism.",
            "Treat null and imprecise estimates as facts to explain, not results to omit.",
        ]
    )
    evidence = {
        "format_version": 1,
        "generated_at": generated_at,
        "research": research,
        "project": project_metadata,
        "identification": identification,
        "results": formal_results,
        "null_or_imprecise_results": null_or_imprecise_results,
        "facts_requiring_explanation": fact_patterns,
        "robustness_tests": robustness_tests,
        "mechanism_evidence": mechanism_evidence,
        "prohibited_overinterpretations": boundaries,
        "boundaries": boundaries,
        "results_manifest": {
            "path": MANIFEST_RELATIVE.as_posix(),
            "sha256": sha256_file(project / MANIFEST_RELATIVE),
            "sealed_at": provenance_manifest.get("sealed_at", ""),
        },
    }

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
        f"- Causal language allowed: {bool(identification.get('causal_language_allowed'))}",
        "",
        "## Formal empirical facts",
        "",
        "| Result ID | Outcome | Term | Coefficient | 95% CI | p-value | Economic magnitude | N | Table/column |",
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
            f"95% CI=[{result.get('ci_low')}, {result.get('ci_high')}], p={result.get('p_value')}."
            for result in null_or_imprecise_results
        )
    else:
        markdown.append("- None among the supplied formal results.")
    markdown.extend(["", "## Facts requiring explanation", ""])
    markdown.extend(f"- {item['result_id']}: {item['fact']}" for item in fact_patterns)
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
