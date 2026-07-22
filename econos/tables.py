from __future__ import annotations

import os
import math
import shutil
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from .common import Report, load_csv, load_toml, sha256_file, write_json, write_text
from .docx import create_docx
from .provenance import require_results_manifest


def _tex_escape(value: str) -> str:
    replacements = {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    return "".join(replacements.get(character, character) for character in value)


def _number(value: str, field: str, line: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise ValueError(f"invalid {field} for result {line}: {value!r}") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"non-finite {field} for result {line}: {value!r}")
    return parsed


def _stars(p_value: float, table: dict[str, Any]) -> str:
    if p_value < float(table.get("star_01", 0.01)):
        return "***"
    if p_value < float(table.get("star_05", 0.05)):
        return "**"
    if p_value < float(table.get("star_10", 0.10)):
        return "*"
    return ""


def _display_columns(column_ids: list[str]) -> list[str]:
    return [column if column.startswith("(") else f"({column})" for column in column_ids]


def _safe_output_basename(value: str) -> str:
    basename = value.strip()
    if not basename or basename in {".", ".."} or "/" in basename or "\\" in basename:
        raise ValueError("table output_basename must be a single file-name component")
    return basename


def _consistent_column_value(
    rows: list[dict[str, str]],
    column_id: str,
    field: str,
) -> str:
    values = {row.get(field, "").strip() for row in rows if row.get(field, "").strip()}
    if len(values) > 1:
        raise ValueError(
            f"column={column_id!r} has inconsistent {field} values: {', '.join(sorted(values))}"
        )
    return next(iter(values), "")


def build_table(project: Path, profile_path: Path | None = None) -> tuple[dict[str, Any], list[list[str]], list[dict[str, str]]]:
    profile_path = profile_path or project / "tables/table-profile.toml"
    profile = load_toml(profile_path)
    table = profile.get("table", {})
    table_id = str(table.get("id", "")).strip()
    column_ids = [str(value) for value in table.get("column_ids", [])]
    terms = [str(value) for value in table.get("coefficient_terms", [])]
    if not table_id or not column_ids or not terms:
        raise ValueError("table profile requires id, column_ids, and coefficient_terms")

    results_path = project / "artifacts/empirical/results.csv"
    all_results = load_csv(results_path)
    require_results_manifest(project, rows=all_results)
    results = [
        row
        for row in all_results
        if row.get("table_id") == table_id and row.get("status") == "formal"
    ]
    if not results:
        raise ValueError(f"no formal result rows found for table_id={table_id!r}")

    by_key: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    by_column: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in results:
        column_id = row.get("column_id", "")
        term = row.get("term", "").strip() or row.get("treatment", "").strip()
        by_key[(column_id, term)].append(row)
        by_column[column_id].append(row)

    labels = profile.get("labels", {})
    decimals = int(table.get("decimals", 3))
    if not 0 <= decimals <= 12:
        raise ValueError("table decimals must be between 0 and 12")
    thresholds = [
        _number(str(table.get(field, default)), field, table_id)
        for field, default in (("star_01", 0.01), ("star_05", 0.05), ("star_10", 0.10))
    ]
    if not (0 <= thresholds[0] <= thresholds[1] <= thresholds[2] <= 1):
        raise ValueError("table star thresholds must be ordered within [0, 1]")
    parenthesized = str(table.get("parenthesized", "std_error"))
    representatives: dict[str, dict[str, str]] = {}
    for column_id in column_ids:
        column_results = by_column.get(column_id, [])
        if not column_results:
            raise ValueError(f"no results found for column={column_id!r}")
        representative: dict[str, str] = {"column_id": column_id}
        for field in (
            "outcome",
            "estimator",
            "sample",
            "controls",
            "fixed_effects",
            "vcov",
            "n",
            "table_note",
        ):
            representative[field] = _consistent_column_value(column_results, column_id, field)
        representatives[column_id] = representative

    rows: list[list[str]] = [
        [
            str(labels.get("dependent_variable", "Dependent variable")),
            *(representatives[column_id]["outcome"] for column_id in column_ids),
        ],
        ["", *_display_columns(column_ids)],
    ]
    used_results: list[dict[str, str]] = []

    for term in terms:
        coefficient_row = [str(labels.get(term, term))]
        uncertainty_row = [""]
        for column_id in column_ids:
            matches = by_key.get((column_id, term), [])
            if len(matches) != 1:
                raise ValueError(
                    f"expected exactly one result for column={column_id!r}, term={term!r}; found {len(matches)}"
                )
            result = matches[0]
            used_results.append(result)
            coefficient = _number(result.get("coefficient", ""), "coefficient", result.get("result_id", ""))
            p_value = _number(result.get("p_value", ""), "p_value", result.get("result_id", ""))
            uncertainty = _number(result.get(parenthesized, ""), parenthesized, result.get("result_id", ""))
            if not 0 <= p_value <= 1:
                raise ValueError(f"p_value is outside [0, 1] for result {result.get('result_id', '')}")
            if parenthesized == "std_error" and uncertainty < 0:
                raise ValueError(f"std_error is negative for result {result.get('result_id', '')}")
            coefficient_row.append(f"{coefficient:.{decimals}f}{_stars(p_value, table)}")
            uncertainty_row.append(f"({uncertainty:.{decimals}f})")
        rows.extend([coefficient_row, uncertainty_row])

    for statistic in profile.get("statistics", {}).get("rows", []):
        statistic = str(statistic)
        row_values = [str(labels.get(statistic, statistic))]
        for column_id in column_ids:
            value = _consistent_column_value(by_column[column_id], column_id, statistic)
            if statistic == "n" and value:
                sample_size = _number(value, "n", column_id)
                if sample_size < 0 or not sample_size.is_integer():
                    raise ValueError(f"n must be a non-negative integer for column {column_id}")
                value = f"{int(sample_size):,}"
            row_values.append(value)
        rows.append(row_values)

    return profile, rows, used_results


def _latex(title: str, rows: list[list[str]], notes: list[str], header_rows: int = 1) -> str:
    column_spec = "l" + "r" * (len(rows[0]) - 1)
    body: list[str] = []
    for index, row in enumerate(rows):
        body.append(" & ".join(_tex_escape(value) for value in row) + r" \\")
        if index == header_rows - 1:
            body.append(r"\midrule")
    note_lines = " ".join(_tex_escape(note) for note in notes)
    return "\n".join(
        [
            r"\begin{table}[!htbp]",
            r"\centering",
            f"\\caption{{{_tex_escape(title)}}}",
            f"\\begin{{tabular}}{{{column_spec}}}",
            r"\toprule",
            *body,
            r"\bottomrule",
            r"\end{tabular}",
            r"\begin{minipage}{0.95\linewidth}",
            r"\footnotesize " + note_lines,
            r"\end{minipage}",
            r"\end{table}",
            "",
        ]
    )


def _summarize_field(
    used_results: list[dict[str, str]],
    column_ids: list[str],
    field: str,
) -> str:
    values: list[str] = []
    for column_id in column_ids:
        rows = [row for row in used_results if row.get("column_id") == column_id]
        values.append(_consistent_column_value(rows, column_id, field))
    if len(set(values)) == 1:
        return values[0]
    return "; ".join(f"{column}: {value}" for column, value in zip(_display_columns(column_ids), values))


def _ledger_notes(
    project: Path,
    table: dict[str, Any],
    used_results: list[dict[str, str]],
) -> list[str]:
    column_ids = [str(value) for value in table.get("column_ids", [])]
    research_path = project / "research.toml"
    language = ""
    if research_path.is_file():
        language = str(load_toml(research_path).get("project", {}).get("language", ""))
    estimator = _summarize_field(used_results, column_ids, "estimator")
    sample = _summarize_field(used_results, column_ids, "sample")
    vcov = _summarize_field(used_results, column_ids, "vcov")
    controls = _summarize_field(used_results, column_ids, "controls")
    fixed_effects = _summarize_field(used_results, column_ids, "fixed_effects")
    result_notes = sorted(
        {
            row.get("table_note", "").strip()
            for row in used_results
            if row.get("table_note", "").strip()
        }
    )
    if language.lower().startswith("zh"):
        notes = [
            f"注：本表报告 {sample} 的 {estimator} 估计结果。括号内为 {vcov} 标准误。"
            f"控制变量：{controls}。固定效应：{fixed_effects}。"
        ]
        notes.extend(result_notes)
        notes.append(
            f"***、**、* 分别表示 p<{float(table.get('star_01', 0.01)):g}、"
            f"p<{float(table.get('star_05', 0.05)):g}、p<{float(table.get('star_10', 0.10)):g}。"
        )
        return notes
    notes = [
        f"Notes: The table reports {estimator} estimates for {sample}. Parentheses contain "
        f"{vcov} standard errors. Controls: {controls}. Fixed effects: {fixed_effects}."
    ]
    notes.extend(result_notes)
    notes.append(
        f"*** p<{float(table.get('star_01', 0.01)):g}, "
        f"** p<{float(table.get('star_05', 0.05)):g}, "
        f"* p<{float(table.get('star_10', 0.10)):g}."
    )
    return notes


def find_soffice() -> str | None:
    candidates = (
        shutil.which("soffice"),
        shutil.which("libreoffice"),
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    )
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def _render_pdf(docx_path: Path, output_dir: Path) -> tuple[Path | None, str | None]:
    soffice = find_soffice()
    if not soffice:
        return None, "LibreOffice was not found; PDF preview was skipped."
    pdf_path = output_dir / f"{docx_path.stem}.pdf"
    try:
        with tempfile.TemporaryDirectory(
            prefix=f".{docx_path.stem}-pdf-",
            dir=output_dir,
        ) as conversion_directory, tempfile.TemporaryDirectory(
            prefix="econos-libreoffice-"
        ) as profile_directory:
            profile_uri = Path(profile_directory).resolve().as_uri()
            result = subprocess.run(
                [
                    soffice,
                    "--headless",
                    "--nologo",
                    "--nodefault",
                    "--nofirststartwizard",
                    f"-env:UserInstallation={profile_uri}",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    conversion_directory,
                    str(docx_path),
                ],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
                env={**os.environ, "SOURCE_DATE_EPOCH": "946684800"},
            )
            generated_pdf = Path(conversion_directory) / pdf_path.name
            if result.returncode != 0 or not generated_pdf.exists():
                detail = (result.stderr or result.stdout or "unknown LibreOffice error").strip()
                return None, f"PDF preview failed: {detail}"
            generated_pdf.replace(pdf_path)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"PDF preview failed: {exc}"
    return pdf_path, None


def render_tables(
    project: Path,
    profile_path: Path | None = None,
    output_dir: Path | None = None,
    pdf: bool = True,
) -> Report:
    project = project.resolve()
    profile_path = (profile_path or project / "tables/table-profile.toml").resolve()
    output_dir = (output_dir or project / "output/tables").resolve()
    report = Report(metadata={"project": str(project), "profile": str(profile_path)})
    profile_root = (project / "tables").resolve()
    output_root = (project / "output").resolve()
    if (
        not profile_root.is_relative_to(project)
        or not profile_path.is_relative_to(profile_root)
        or not output_root.is_relative_to(project)
        or not output_dir.is_relative_to(output_root)
    ):
        report.add(
            "error",
            "table_render_scope",
            "Table profiles must stay under tables/ and rendered files must stay under output/.",
            output_dir,
        )
        return report
    try:
        profile, rows, used_results = build_table(project, profile_path)
        table = profile["table"]
        title = str(table.get("title", table["id"]))
        notes = _ledger_notes(project, table, used_results)
        basename = _safe_output_basename(str(table.get("output_basename", table["id"])))
        output_dir.mkdir(parents=True, exist_ok=True)
        tex_path = output_dir / f"{basename}.tex"
        docx_path = output_dir / f"{basename}.docx"
        write_text(tex_path, _latex(title, rows, notes, header_rows=2))
        create_docx(docx_path, title, rows, notes, header_rows=2)

        pdf_path: Path | None = None
        if pdf:
            pdf_path, warning = _render_pdf(docx_path, output_dir)
            if warning:
                report.add("warning", "pdf_preview", warning, docx_path)

        results_path = project / "artifacts/empirical/results.csv"
        manifest = {
            "format_version": 1,
            "table_id": table["id"],
            "profile_sha256": sha256_file(profile_path),
            "results_sha256": sha256_file(results_path),
            "result_ids": [row["result_id"] for row in used_results],
            "outputs": {
                "tex": str(tex_path),
                "docx": str(docx_path),
                "pdf": str(pdf_path) if pdf_path else None,
            },
        }
        manifest_path = output_dir / f"{basename}.manifest.json"
        write_json(manifest_path, manifest)
        report.metadata.update(manifest)
        report.metadata["manifest"] = str(manifest_path)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        report.add("error", "table_render", str(exc), profile_path)
    return report
