from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .common import Report, write_json
from .evaluation import build_eval_matrix, write_eval_matrix
from .migration import migrate_project
from .project import init_project
from .router import ROUTES, activate_route, list_routes, verify_active_route
from .spec_search import freeze_spec_search
from .stata import run_pipeline, run_stata
from .tables import render_tables
from .theory import package_theory
from .theory_return import approve_theory, import_theory_return
from .validation import validate_project
from .writing import lint_writing


def _print_report(report: Report, as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
        return
    status = "PASS" if report.ok else "FAIL"
    print(f"{status}: {len(report.errors)} error(s), {len(report.warnings)} warning(s)")
    for issue in report.issues:
        location = issue.path
        if issue.line is not None:
            location += f":{issue.line}"
        prefix = f"{issue.severity.upper()} {issue.code}"
        print(f"{prefix} {location}: {issue.message}".rstrip())
    if report.metadata:
        print(json.dumps(report.metadata, ensure_ascii=False, indent=2))


def _path_under(project: Path, value: str | None, default: str) -> Path:
    if value is None:
        return project / default
    path = Path(value)
    return path if path.is_absolute() else project / path


def _cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.target)
    try:
        created = init_project(target)
    except (OSError, ValueError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    payload = {"ok": True, "project": str(target.resolve()), "created_file_count": len(created)}
    print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else f"Initialized {payload['project']} ({len(created)} files)")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    report = validate_project(Path(args.project), strict=args.strict)
    if args.output:
        write_json(Path(args.output), report.to_dict())
    _print_report(report, args.json)
    return 0 if report.ok else 1


def _cmd_lint_writing(args: argparse.Namespace) -> int:
    report = lint_writing(
        Path(args.manuscript),
        project=Path(args.project) if args.project else None,
    )
    if args.output:
        write_json(Path(args.output), report.to_dict())
    _print_report(report, args.json)
    return 0 if report.ok else 1


def _cmd_render_tables(args: argparse.Namespace) -> int:
    project = Path(args.project).resolve()
    profile = _path_under(project, args.profile, "tables/table-profile.toml")
    output = _path_under(project, args.output_dir, "output/tables")
    report = render_tables(project, profile_path=profile, output_dir=output, pdf=not args.no_pdf)
    _print_report(report, args.json)
    return 0 if report.ok else 1


def _cmd_package_theory(args: argparse.Namespace) -> int:
    project = Path(args.project).resolve()
    output = _path_under(project, args.output_dir, "handoff")
    report = package_theory(project, output_dir=output)
    _print_report(report, args.json)
    return 0 if report.ok else 1


def _cmd_import_theory(args: argparse.Namespace) -> int:
    report = import_theory_return(
        Path(args.project),
        Path(args.return_json),
        Path(args.manuscript),
        evidence_path=Path(args.evidence) if args.evidence else None,
    )
    _print_report(report, args.json)
    return 0 if report.ok else 1


def _cmd_approve_theory(args: argparse.Namespace) -> int:
    report = approve_theory(
        Path(args.project),
        reviewer=args.reviewer,
        review_note=args.review_note,
    )
    _print_report(report, args.json)
    return 0 if report.ok else 1


def _cmd_routes(args: argparse.Namespace) -> int:
    routes = list_routes()
    if args.json:
        print(json.dumps({"routes": routes}, ensure_ascii=False, indent=2))
    else:
        for route in routes:
            print(f"{route['route_id']}: {route['purpose']}")
    return 0


def _cmd_route(args: argparse.Namespace) -> int:
    report = activate_route(Path(args.project), args.route_id)
    _print_report(report, args.json)
    return 0 if report.ok else 1


def _cmd_route_check(args: argparse.Namespace) -> int:
    report = verify_active_route(Path(args.project), required=True)
    _print_report(report, args.json)
    return 0 if report.ok else 1


def _cmd_freeze_spec_search(args: argparse.Namespace) -> int:
    report = freeze_spec_search(Path(args.project))
    _print_report(report, args.json)
    return 0 if report.ok else 1


def _cmd_run_stata(args: argparse.Namespace) -> int:
    project = Path(args.project).resolve()
    report = run_stata(
        project,
        Path(args.dofile),
        binary=args.stata_bin,
        timeout=args.timeout,
        allow_external_commands=args.allow_external_commands,
    )
    _print_report(report, args.json)
    return 0 if report.ok else 1


def _cmd_run_pipeline(args: argparse.Namespace) -> int:
    project = Path(args.project).resolve()
    report = run_pipeline(
        project,
        binary=args.stata_bin,
        timeout=args.timeout,
        allow_external_commands=args.allow_external_commands,
    )
    _print_report(report, args.json)
    return 0 if report.ok else 1


def _cmd_migrate(args: argparse.Namespace) -> int:
    try:
        result = migrate_project(Path(args.source), Path(args.target), apply=args.apply)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(
            f"{result['mode']}: {result['eligible_count']} eligible file(s), "
            f"{result['eligible_bytes']} byte(s); source is read-only"
        )
        if result.get("deduplicated_count"):
            print(f"deduplicated: {result['deduplicated_count']} duplicate file(s)")
        print(f"source: {result['source']}")
        print(f"target: {result['target']}")
        print(f"excluded: {json.dumps(result['excluded'], ensure_ascii=False, sort_keys=True)}")
        if result.get("report_path"):
            print(f"report: {result['report_path']}")
        preview = result.get("files", [])[:20]
        for item in preview:
            print(f"  {item['source']} -> {item['destination']}")
        remaining = len(result.get("files", [])) - len(preview)
        if remaining > 0:
            print(f"  ... {remaining} more file(s); use --json for the full inventory")
    return 0


def _cmd_eval(args: argparse.Namespace) -> int:
    bundle = Path(args.bundle).resolve() if args.bundle else None
    report, matrix = build_eval_matrix(Path(args.manifest), bundle=bundle)
    if report.ok:
        write_eval_matrix(Path(args.output), matrix)
        report.metadata["matrix"] = str(Path(args.output).resolve())
    _print_report(report, args.json)
    return 0 if report.ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="econos",
        description="Lean empirical-economics and academic-writing project tools.",
    )
    parser.add_argument("--version", action="version", version="econos 1.3.1")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init = subparsers.add_parser("init", help="Create a no-data paper project.")
    init.add_argument("target")
    init.add_argument("--json", action="store_true")
    init.set_defaults(handler=_cmd_init)

    validate = subparsers.add_parser("validate", help="Validate evidence and provenance contracts.")
    validate.add_argument("project")
    validate.add_argument("--strict", action="store_true", help="Treat incomplete draft fields as errors.")
    validate.add_argument("--output", help="Write the report as JSON.")
    validate.add_argument("--json", action="store_true")
    validate.set_defaults(handler=_cmd_validate)

    lint = subparsers.add_parser("lint-writing", help="Audit manuscript stance and structure markers.")
    lint.add_argument("manuscript")
    lint.add_argument("--project", help="Project root for style, claims, and identification checks.")
    lint.add_argument("--output", help="Write the report as JSON.")
    lint.add_argument("--json", action="store_true")
    lint.set_defaults(handler=_cmd_lint_writing)

    render = subparsers.add_parser(
        "render-tables",
        help="Render deterministic three-line tables under the project output/ directory.",
    )
    render.add_argument("project")
    render.add_argument(
        "--profile",
        help="Profile path, relative to the project by default.",
    )
    render.add_argument(
        "--output-dir",
        help="Table output directory; must remain under the project output/ directory.",
    )
    render.add_argument("--no-pdf", action="store_true", help="Skip LibreOffice PDF preview.")
    render.add_argument("--json", action="store_true")
    render.set_defaults(handler=_cmd_render_tables)

    theory = subparsers.add_parser(
        "package-theory",
        help="Build the bounded Opus 4.6 handoff under the project handoff/ directory.",
    )
    theory.add_argument("project")
    theory.add_argument(
        "--output-dir",
        help="Handoff output directory; must remain under the project handoff/ directory.",
    )
    theory.add_argument("--json", action="store_true")
    theory.set_defaults(handler=_cmd_package_theory)

    theory_import = subparsers.add_parser(
        "import-theory",
        help="Validate and import a structured Opus theory return.",
    )
    theory_import.add_argument("project")
    theory_import.add_argument("return_json")
    theory_import.add_argument("manuscript")
    theory_import.add_argument("--evidence", help="Opus evidence JSON; defaults to project/handoff/opus_evidence.json.")
    theory_import.add_argument("--json", action="store_true")
    theory_import.set_defaults(handler=_cmd_import_theory)

    theory_approve = subparsers.add_parser(
        "approve-theory",
        help="Record explicit review approval for an imported Opus theory.",
    )
    theory_approve.add_argument("project")
    theory_approve.add_argument("--reviewer", required=True)
    theory_approve.add_argument("--review-note", required=True)
    theory_approve.add_argument("--json", action="store_true")
    theory_approve.set_defaults(handler=_cmd_approve_theory)

    routes = subparsers.add_parser("routes", help="List the explicit route allowlist.")
    routes.add_argument("--json", action="store_true")
    routes.set_defaults(handler=_cmd_routes)

    route = subparsers.add_parser("route", help="Materialize exactly one auditable task route.")
    route.add_argument("project")
    route.add_argument("route_id", choices=sorted(ROUTES))
    route.add_argument("--json", action="store_true")
    route.set_defaults(handler=_cmd_route)

    route_check = subparsers.add_parser("route-check", help="Verify the active route manifest and prompt.")
    route_check.add_argument("project")
    route_check.add_argument("--json", action="store_true")
    route_check.set_defaults(handler=_cmd_route_check)

    freeze_search = subparsers.add_parser(
        "freeze-spec-search",
        help="Freeze a planned confirmation candidate set before execution.",
    )
    freeze_search.add_argument("project")
    freeze_search.add_argument("--json", action="store_true")
    freeze_search.set_defaults(handler=_cmd_freeze_spec_search)

    run_one = subparsers.add_parser("run-stata", help="Run and audit one project do-file.")
    run_one.add_argument("project")
    run_one.add_argument("dofile")
    run_one.add_argument("--stata-bin")
    run_one.add_argument("--timeout", type=int, default=1800)
    run_one.add_argument(
        "--allow-external-commands",
        action="store_true",
        help="Run reviewed shell/Python/Java commands embedded in the do-file.",
    )
    run_one.add_argument("--json", action="store_true")
    run_one.set_defaults(handler=_cmd_run_stata)

    run_pipeline = subparsers.add_parser(
        "run-pipeline",
        help="Run and audit the master do-file configured in research.toml.",
    )
    run_pipeline.add_argument("project")
    run_pipeline.add_argument("--stata-bin")
    run_pipeline.add_argument("--timeout", type=int, default=1800)
    run_pipeline.add_argument(
        "--allow-external-commands",
        action="store_true",
        help="Run reviewed shell/Python/Java commands embedded in the formal chain.",
    )
    run_pipeline.add_argument("--json", action="store_true")
    run_pipeline.set_defaults(handler=_cmd_run_pipeline)

    migrate = subparsers.add_parser("migrate", help="Inventory or copy eligible legacy project files.")
    migrate.add_argument("source")
    migrate.add_argument("target")
    migrate.add_argument("--apply", action="store_true", help="Create the target; omitted means dry-run.")
    migrate.add_argument("--json", action="store_true", help="Print the complete migration inventory.")
    migrate.set_defaults(handler=_cmd_migrate)

    evaluation = subparsers.add_parser("eval", help="Create or validate a paired old/new A/B matrix.")
    evaluation.add_argument("manifest")
    evaluation.add_argument("--output", default="eval-matrix.json")
    evaluation.add_argument("--bundle", help="Optional directory containing paired model outputs.")
    evaluation.add_argument("--json", action="store_true")
    evaluation.set_defaults(handler=_cmd_eval)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.handler(args))
