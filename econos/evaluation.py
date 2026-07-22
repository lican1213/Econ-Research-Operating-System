from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .common import Report, load_toml, sha256_file, write_json


SAFE_COMPONENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")


def _safe_component(value: str) -> bool:
    return bool(SAFE_COMPONENT.fullmatch(value)) and value not in {".", ".."}


def build_eval_matrix(manifest_path: Path, bundle: Path | None = None) -> tuple[Report, dict[str, Any]]:
    manifest_path = manifest_path.resolve()
    report = Report(metadata={"manifest": str(manifest_path)})
    try:
        manifest = load_toml(manifest_path)
    except (OSError, ValueError) as exc:
        report.add("error", "eval_manifest", str(exc), manifest_path)
        return report, {}

    raw_models = manifest.get("models", [])
    raw_workflows = manifest.get("workflows", [])
    tasks = manifest.get("task", [])
    if (
        not isinstance(raw_models, list)
        or not isinstance(raw_workflows, list)
        or not isinstance(tasks, list)
        or any(not isinstance(task, dict) for task in tasks)
    ):
        report.add(
            "error",
            "eval_schema",
            "models, workflows, and task must be TOML arrays; every task must be a table.",
            manifest_path,
        )
        return report, {}
    models = [str(model) for model in raw_models]
    workflows = [str(workflow) for workflow in raw_workflows]
    if (
        len(models) < 2
        or len(set(models)) != len(models)
        or len(workflows) != 2
        or set(workflows) != {"old", "new"}
        or not tasks
    ):
        report.add(
            "error",
            "eval_design",
            "Manifest requires at least two models, workflows=['old','new'], and one or more tasks.",
            manifest_path,
        )
        return report, {}
    for model in models:
        if not _safe_component(model):
            report.add("error", "eval_model", f"Unsafe model identifier: {model!r}", manifest_path)
    if report.errors:
        return report, {}

    manifest_root = manifest_path.parent.resolve()
    if bundle is not None:
        bundle = bundle.resolve()
        if not bundle.is_dir():
            report.add("error", "eval_bundle", "Evaluation bundle is not a directory.", bundle)

    cases: list[dict[str, Any]] = []
    task_ids: set[str] = set()
    for task in tasks:
        task_id = str(task.get("task_id", "")).strip()
        fixture_value = str(task.get("fixture", "")).strip()
        fixture_relative = Path(fixture_value)
        fixture = (manifest_root / fixture_relative).resolve()
        if not _safe_component(task_id) or task_id in task_ids:
            report.add("error", "eval_task_id", f"Missing or duplicate task_id: {task_id!r}", manifest_path)
            continue
        task_ids.add(task_id)
        if fixture_relative.is_absolute() or not fixture.is_relative_to(manifest_root):
            report.add("error", "eval_fixture_scope", f"Fixture escapes the manifest directory: {fixture_value}", manifest_path)
            continue
        if not fixture.is_file():
            report.add("error", "eval_fixture", f"Fixture does not exist: {fixture}", manifest_path)
            continue
        for model in models:
            for workflow in workflows:
                relative_output = Path(model) / workflow / f"{task_id}.md"
                case = {
                    "case_id": f"{model}::{workflow}::{task_id}",
                    "model": model,
                    "workflow": workflow,
                    "task_id": task_id,
                    "category": task.get("category", ""),
                    "fixture": str(fixture),
                    "fixture_sha256": sha256_file(fixture),
                    "output": str(relative_output),
                    "settings": manifest.get("settings", {}),
                }
                cases.append(case)
                if bundle is not None and not (bundle / relative_output).is_file():
                    report.add("error", "missing_eval_output", f"Missing paired output: {relative_output}", bundle)

    matrix = {
        "format_version": 1,
        "manifest": str(manifest_path),
        "models": models,
        "workflows": workflows,
        "case_count": len(cases),
        "cases": cases,
        "blind_rubric": manifest.get("rubric", {}),
        "external_model_calls": False,
    }
    report.metadata.update({"case_count": len(cases), "task_count": len(task_ids)})
    return report, matrix


def write_eval_matrix(path: Path, matrix: dict[str, Any]) -> None:
    write_json(path.resolve(), matrix)
