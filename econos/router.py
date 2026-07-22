from __future__ import annotations

import json
import secrets
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .common import Report, sha256_file, sha256_json, write_json, write_text


@dataclass(frozen=True)
class RouteSpec:
    route_id: str
    purpose: str
    instruction_file: str
    allowed_context: tuple[str, ...]
    optional_context: tuple[str, ...] = ()
    vendor_context: tuple[str, ...] = ()


COMMON_CONTEXT = (
    "AGENTS.md",
    "research.toml",
    "artifacts/system/active-route.md",
    "artifacts/system/active-route.json",
)


def _excluded_context() -> list[str]:
    return [
        "all non-selected route instructions",
        "vendor/** except the exact vendor_context entries above",
        "legacy-materials/**",
        "unrequested manuscript sections",
    ]


def _enforcement_metadata() -> dict[str, Any]:
    return {
        "route_selection": "code allowlist",
        "single_route_materialization": True,
        "filesystem_isolation": False,
        "model_context_isolation": False,
        "limitation": (
            "A repository cannot prevent an agent with filesystem access from reading other files. "
            "An external orchestrator must enforce allowed_context for hard isolation."
        ),
    }


ROUTES: dict[str, RouteSpec] = {
    "empirical-discovery": RouteSpec(
        "empirical-discovery",
        "Open empirical diagnostics and mechanism discovery outside the formal chain.",
        "empirical-discovery.md",
        COMMON_CONTEXT
        + (
            "artifacts/research/research-frame.md",
            "artifacts/research/data-readiness.toml",
            "artifacts/research/identification-card.toml",
            "explorations/**",
            "artifacts/empirical/spec-search.csv",
        ),
        ("data/derived/**", "existing formal results for comparison"),
    ),
    "empirical-ordinary": RouteSpec(
        "empirical-ordinary",
        "Cleaning, construction, estimation, design-specific checks, and formal results.",
        "empirical-ordinary.md",
        COMMON_CONTEXT
        + (
            "artifacts/research/research-frame.md",
            "artifacts/research/data-readiness.toml",
            "artifacts/research/identification-card.toml",
            "artifacts/research/robustness-plan.toml",
            "artifacts/research/mechanism-map.toml",
            "dofiles/**",
            "artifacts/empirical/results.csv",
        ),
        ("data dictionaries", "data/derived/**", "logs/**"),
    ),
    "empirical-spec-search": RouteSpec(
        "empirical-spec-search",
        "Explicit, frozen candidate comparison under a fixed research question.",
        "empirical-spec-search.md",
        COMMON_CONTEXT
        + (
            "artifacts/research/research-frame.md",
            "artifacts/research/identification-card.toml",
            "artifacts/empirical/spec-search-plan.toml",
            "artifacts/empirical/spec-search.csv",
            "explorations/**",
        ),
        ("data dictionaries", "data/derived/**", "existing formal results"),
    ),
    "writing-paper-spine": RouteSpec(
        "writing-paper-spine",
        "Build or revise the section-to-claim argument map.",
        "writing-paper-spine.md",
        COMMON_CONTEXT
        + (
            "artifacts/research/research-frame.md",
            "artifacts/research/paper-spine.toml",
            "artifacts/research/theory-status.toml",
            "artifacts/writing/claims.jsonl",
            "artifacts/empirical/results.csv",
            "artifacts/empirical/results.manifest.json",
            "artifacts/writing/citations.jsonl",
            "artifacts/writing/references.bib",
        ),
    ),
    "writing-section-draft": RouteSpec(
        "writing-section-draft",
        "Draft or revise exactly one requested manuscript section.",
        "writing-section-draft.md",
        COMMON_CONTEXT
        + (
            "writing-style.toml",
            "artifacts/research/paper-spine.toml",
            "artifacts/research/identification-card.toml",
            "artifacts/research/theory-status.toml",
            "artifacts/writing/claims.jsonl",
            "artifacts/empirical/results.csv",
            "artifacts/empirical/results.manifest.json",
            "artifacts/writing/citations.jsonl",
            "artifacts/writing/references.bib",
            "requested manuscript section only",
        ),
        ("artifacts/theory/** when drafting theory_and_hypotheses",),
    ),
    "writing-exemplar-style": RouteSpec(
        "writing-exemplar-style",
        "Extract rhetorical function and style from approved exemplar excerpts.",
        "writing-exemplar-style.md",
        COMMON_CONTEXT
        + (
            "writing-style.toml",
            "artifacts/research/paper-spine.toml",
            "artifacts/writing/claims.jsonl",
            "user-approved exemplar excerpts only",
        ),
        vendor_context=(
            "vendor/academic-research-skills-codex/skills/academic-research-suite/ars/shared/style_calibration_protocol.md",
        ),
    ),
    "writing-citation-audit": RouteSpec(
        "writing-citation-audit",
        "Audit claim-to-source alignment without silently rewriting the manuscript.",
        "writing-citation-audit.md",
        COMMON_CONTEXT
        + (
            "artifacts/writing/claims.jsonl",
            "artifacts/writing/citations.jsonl",
            "artifacts/writing/references.bib",
            "requested manuscript section or manuscript",
            "user-approved source material",
        ),
    ),
    "writing-reviewer": RouteSpec(
        "writing-reviewer",
        "Run an independent method or journal review and record dispositions separately.",
        "writing-reviewer.md",
        COMMON_CONTEXT
        + (
            "artifacts/research/**",
            "artifacts/empirical/results.csv",
            "artifacts/empirical/results.manifest.json",
            "artifacts/writing/claims.jsonl",
            "artifacts/writing/citations.jsonl",
            "artifacts/writing/review-findings.jsonl",
            "manuscript/**",
        ),
        ("output/tables/**",),
    ),
    "writing-submission-check": RouteSpec(
        "writing-submission-check",
        "Audit final submission completeness without silently rewriting it.",
        "writing-submission-check.md",
        COMMON_CONTEXT
        + (
            "artifacts/**",
            "manuscript/**",
            "output/tables/**",
            "writing-style.toml",
        ),
    ),
    "writing-ars-full": RouteSpec(
        "writing-ars-full",
        "Explicit opt-in access to the full ARS writing pipeline.",
        "writing-ars-full.md",
        COMMON_CONTEXT + ("artifacts/**", "manuscript/**"),
        vendor_context=(
            "vendor/academic-research-skills-codex/skills/academic-research-suite/SKILL.md",
            "vendor/academic-research-skills-codex/skills/academic-research-suite/ars/academic-pipeline/WORKFLOW.md",
        ),
    ),
}


def route_specs_root() -> Path:
    return Path(__file__).resolve().parent / "route_specs"


def list_routes() -> list[dict[str, Any]]:
    return [asdict(ROUTES[route_id]) for route_id in sorted(ROUTES)]


def _route_materialization(spec: RouteSpec, instruction: str) -> str:
    allowed = "\n".join(f"- `{value}`" for value in spec.allowed_context)
    optional = "\n".join(f"- `{value}`" for value in spec.optional_context) or "- None"
    vendor = "\n".join(f"- `{value}`" for value in spec.vendor_context) or "- None"
    return "\n".join(
        [
            f"# Active EconOS route: {spec.route_id}",
            "",
            f"Purpose: {spec.purpose}",
            "",
            "This file was materialized by `econos route`. It is the only route instruction for this task.",
            "The manifest makes route selection auditable but is not a filesystem or model-context sandbox.",
            "",
            "## Allowed context",
            "",
            allowed,
            "",
            "## Optional context",
            "",
            optional,
            "",
            "## Explicit vendor context",
            "",
            vendor,
            "",
            "## Route instructions",
            "",
            instruction.rstrip(),
            "",
        ]
    )


def activate_route(project: Path, route_id: str) -> Report:
    project = project.resolve()
    report = Report(metadata={"project": str(project), "route_id": route_id})
    if not project.is_dir():
        report.add("error", "route_project", "Project directory does not exist.", project)
        return report
    spec = ROUTES.get(route_id)
    if spec is None:
        report.add("error", "route_unknown", f"Unknown route: {route_id!r}")
        return report
    instruction_path = route_specs_root() / spec.instruction_file
    if not instruction_path.is_file():
        report.add("error", "route_instruction", "Packaged route instruction is missing.", instruction_path)
        return report
    try:
        instruction = instruction_path.read_text(encoding="utf-8")
        materialized = _route_materialization(spec, instruction)
        system_root = project / "artifacts/system"
        prompt_path = system_root / "active-route.md"
        manifest_path = system_root / "active-route.json"
        write_text(prompt_path, materialized)
        activated_at = datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
        activation_nonce = secrets.token_hex(8)
        session_id = sha256_json(
            {
                "route_id": route_id,
                "activated_at": activated_at,
                "instruction_sha256": sha256_file(instruction_path),
                "activation_nonce": activation_nonce,
            }
        )[:16]
        manifest: dict[str, Any] = {
            "format_version": 1,
            "session_id": session_id,
            "activation_nonce": activation_nonce,
            "route_id": route_id,
            "purpose": spec.purpose,
            "activated_at": activated_at,
            "instruction": {
                "package_path": f"econos/route_specs/{spec.instruction_file}",
                "sha256": sha256_file(instruction_path),
            },
            "materialized_prompt": {
                "path": "artifacts/system/active-route.md",
                "sha256": sha256_file(prompt_path),
            },
            "allowed_context": list(spec.allowed_context),
            "optional_context": list(spec.optional_context),
            "vendor_context": list(spec.vendor_context),
            "excluded_by_default": _excluded_context(),
            "enforcement": _enforcement_metadata(),
        }
        history_path = system_root / "route-history" / f"{activated_at.replace(':', '')}_{session_id}.json"
        manifest["history_path"] = history_path.relative_to(project).as_posix()
        write_json(history_path, manifest)
        write_json(manifest_path, manifest)
    except (OSError, UnicodeError, ValueError) as exc:
        report.add("error", "route_write", str(exc), project)
        return report
    report.metadata.update(
        {
            "active_prompt": str(prompt_path),
            "manifest": str(manifest_path),
            "history_manifest": str(history_path),
            "session_id": session_id,
            "hard_isolation": False,
        }
    )
    return report


def verify_active_route(project: Path, *, required: bool = False) -> Report:
    project = project.resolve()
    manifest_path = project / "artifacts/system/active-route.json"
    report = Report(metadata={"active_route_manifest": str(manifest_path)})
    if not manifest_path.is_file():
        if required:
            report.add("error", "route_missing", "No active route has been materialized.", manifest_path)
        return report
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        report.add("error", "route_manifest", str(exc), manifest_path)
        return report
    if not isinstance(manifest, dict) or manifest.get("format_version") != 1:
        report.add("error", "route_manifest", "Active route manifest is not format_version=1.", manifest_path)
        return report
    route_id = manifest.get("route_id")
    spec = ROUTES.get(str(route_id))
    if spec is None:
        report.add("error", "route_manifest", f"Manifest selects unknown route: {route_id!r}", manifest_path)
        return report
    instruction_path = route_specs_root() / spec.instruction_file
    instruction = manifest.get("instruction")
    materialized = manifest.get("materialized_prompt")
    if not isinstance(instruction, dict) or not isinstance(materialized, dict):
        report.add("error", "route_manifest", "Manifest route artifacts are malformed.", manifest_path)
        return report
    if not instruction_path.is_file():
        report.add("error", "route_instruction_changed", "Selected route instruction is missing.", instruction_path)
        return report
    instruction_hash = sha256_file(instruction_path)
    expected_package_path = f"econos/route_specs/{spec.instruction_file}"
    if (
        instruction.get("package_path") != expected_package_path
        or instruction.get("sha256") != instruction_hash
    ):
        report.add("error", "route_instruction_changed", "Selected route instruction changed after activation.", instruction_path)
    prompt_relative = materialized.get("path")
    prompt_path = project / "artifacts/system/active-route.md"
    if prompt_relative != "artifacts/system/active-route.md" or not prompt_path.is_file():
        report.add("error", "route_prompt", "Materialized active route is missing or unsafe.", prompt_path)
    else:
        try:
            expected_prompt = _route_materialization(
                spec,
                instruction_path.read_text(encoding="utf-8"),
            )
            actual_prompt = prompt_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            report.add("error", "route_prompt", str(exc), prompt_path)
        else:
            if actual_prompt != expected_prompt or materialized.get("sha256") != sha256_file(prompt_path):
                report.add(
                    "error",
                    "route_prompt_changed",
                    "Materialized route does not match the packaged allowlisted instruction.",
                    prompt_path,
                )
    if manifest.get("purpose") != spec.purpose:
        report.add("error", "route_context_changed", "Route purpose differs from the allowlist.", manifest_path)
    if manifest.get("allowed_context") != list(spec.allowed_context):
        report.add("error", "route_context_changed", "Allowed context differs from the route allowlist.", manifest_path)
    if manifest.get("optional_context") != list(spec.optional_context):
        report.add("error", "route_context_changed", "Optional context differs from the route allowlist.", manifest_path)
    if manifest.get("vendor_context") != list(spec.vendor_context):
        report.add("error", "route_context_changed", "Vendor context differs from the route allowlist.", manifest_path)
    if manifest.get("excluded_by_default") != _excluded_context():
        report.add("error", "route_context_changed", "Excluded context differs from the route allowlist.", manifest_path)
    if manifest.get("enforcement") != _enforcement_metadata():
        report.add("error", "route_context_changed", "Route enforcement metadata is malformed.", manifest_path)

    activated_at = manifest.get("activated_at")
    activation_nonce = manifest.get("activation_nonce")
    if not isinstance(activated_at, str) or not isinstance(activation_nonce, str):
        report.add("error", "route_session", "Route activation metadata is malformed.", manifest_path)
    else:
        expected_session_id = sha256_json(
            {
                "route_id": spec.route_id,
                "activated_at": activated_at,
                "instruction_sha256": instruction_hash,
                "activation_nonce": activation_nonce,
            }
        )[:16]
        if manifest.get("session_id") != expected_session_id:
            report.add("error", "route_session", "Route session identifier is inconsistent.", manifest_path)

    history_relative = manifest.get("history_path")
    history_root = (project / "artifacts/system/route-history").resolve()
    if not isinstance(history_relative, str):
        report.add("error", "route_history", "Route history path is missing.", manifest_path)
    else:
        history_path = (project / history_relative).resolve()
        if not history_path.is_relative_to(history_root) or history_path.suffix != ".json":
            report.add("error", "route_history", "Route history path is unsafe.", manifest_path)
        elif not history_path.is_file():
            report.add("error", "route_history", "Route history record is missing.", history_path)
        else:
            try:
                history = json.loads(history_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                report.add("error", "route_history", str(exc), history_path)
            else:
                if history != manifest:
                    report.add("error", "route_history", "Active route differs from its history record.", history_path)
    if not report.errors:
        report.metadata.update(
            {
                "route_id": spec.route_id,
                "session_id": manifest.get("session_id"),
                "hard_isolation": False,
            }
        )
    return report
