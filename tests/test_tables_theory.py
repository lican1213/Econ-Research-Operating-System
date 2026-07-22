from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
import zipfile
import hashlib
from pathlib import Path
from typing import Any
from unittest.mock import patch

from econos.tables import _render_pdf, render_tables
from econos.theory import package_theory

from tests.helpers import add_formal_result, complete_research_contract, initialized_project


class TablesAndTheoryTests(unittest.TestCase):
    def test_pdf_render_uses_isolated_libreoffice_profile(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            docx_path = root / "table.docx"
            docx_path.write_bytes(b"fixture")
            stale_pdf = root / "table.pdf"
            stale_pdf.write_bytes(b"stale")

            def fake_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
                self.assertEqual(stale_pdf.read_bytes(), b"stale")
                self.assertTrue(any(arg.startswith("-env:UserInstallation=file://") for arg in command))
                self.assertEqual(kwargs["env"]["SOURCE_DATE_EPOCH"], "946684800")
                conversion_directory = Path(command[command.index("--outdir") + 1])
                (conversion_directory / "table.pdf").write_bytes(b"fresh")
                return subprocess.CompletedProcess(command, 0, "converted", "")

            with patch("econos.tables.find_soffice", return_value="/fake/soffice"):
                with patch("econos.tables.subprocess.run", side_effect=fake_run):
                    pdf_path, warning = _render_pdf(docx_path, root)

            self.assertEqual(pdf_path, stale_pdf)
            self.assertIsNone(warning)
            self.assertEqual(stale_pdf.read_bytes(), b"fresh")

    def test_pdf_timeout_preserves_existing_preview(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            docx_path = root / "table.docx"
            docx_path.write_bytes(b"fixture")
            stale_pdf = root / "table.pdf"
            stale_pdf.write_bytes(b"stale")

            with patch("econos.tables.find_soffice", return_value="/fake/soffice"):
                with patch(
                    "econos.tables.subprocess.run",
                    side_effect=subprocess.TimeoutExpired("soffice", 120),
                ):
                    pdf_path, warning = _render_pdf(docx_path, root)

            self.assertIsNone(pdf_path)
            self.assertIn("PDF preview failed", warning or "")
            self.assertEqual(stale_pdf.read_bytes(), b"stale")

    def test_table_outputs_are_generated_from_result_ledger(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project, p_value=0.04)
            report = render_tables(project, pdf=False)
            self.assertTrue(report.ok, report.to_dict())
            tex_path = Path(report.metadata["outputs"]["tex"])
            docx_path = Path(report.metadata["outputs"]["docx"])
            self.assertIn("0.125**", tex_path.read_text(encoding="utf-8"))
            with zipfile.ZipFile(docx_path) as archive:
                document = archive.read("word/document.xml").decode("utf-8")
            self.assertIn("0.125**", document)
            self.assertIn("因变量", document)
            self.assertIn("注：本表报告", document)
            self.assertIn('w:jc w:val="right"', document)
            self.assertIn('w:insideV w:val="nil"', document)
            self.assertIn(r"\begin{tabular}{lr}", tex_path.read_text(encoding="utf-8"))
            first_hash = hashlib.sha256(docx_path.read_bytes()).hexdigest()
            second = render_tables(project, pdf=False)
            self.assertTrue(second.ok, second.to_dict())
            self.assertEqual(first_hash, hashlib.sha256(docx_path.read_bytes()).hexdigest())

    def test_table_output_basename_cannot_escape_output_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = initialized_project(root)
            complete_research_contract(project)
            add_formal_result(project)
            profile = project / "tables/table-profile.toml"
            profile.write_text(
                profile.read_text(encoding="utf-8").replace(
                    'output_basename = "table_1"',
                    'output_basename = "../../escaped"',
                ),
                encoding="utf-8",
            )

            report = render_tables(project, pdf=False)

            self.assertFalse(report.ok)
            self.assertIn("table_render", {issue.code for issue in report.errors})
            self.assertFalse((project / "escaped.tex").exists())

    def test_table_output_directory_cannot_escape_project_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = initialized_project(root / "project")
            complete_research_contract(project)
            add_formal_result(project)

            report = render_tables(project, output_dir=root / "outside", pdf=False)

            self.assertFalse(report.ok)
            self.assertIn("table_render_scope", {issue.code for issue in report.errors})
            self.assertFalse((root / "outside").exists())

    def test_malformed_table_profile_returns_report_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            profile = project / "tables/table-profile.toml"
            profile.write_text('format_version = 1\ntable = "invalid"\n', encoding="utf-8")

            report = render_tables(project, pdf=False)

            self.assertFalse(report.ok)
            self.assertIn("table_render", {issue.code for issue in report.errors})

    def test_table_renderer_rejects_nonformal_results(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            results = project / "artifacts/empirical/results.csv"
            results.write_text(
                results.read_text(encoding="utf-8").replace(",formal\n", ",candidate\n"),
                encoding="utf-8",
            )

            report = render_tables(project, pdf=False)

            self.assertFalse(report.ok)
            self.assertIn("table_render", {issue.code for issue in report.errors})

    def test_theory_package_contains_formal_results_and_boundaries(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            report = package_theory(project)
            self.assertTrue(report.ok, report.to_dict())
            evidence = json.loads(Path(report.metadata["evidence"]).read_text(encoding="utf-8"))
            self.assertEqual([row["result_id"] for row in evidence["results"]], ["r1"])
            self.assertEqual([row["result_id"] for row in evidence["facts_requiring_explanation"]], ["r1"])
            self.assertIn("null_or_imprecise_results", evidence)
            self.assertEqual(evidence["robustness_tests"], [])
            self.assertEqual(evidence["mechanism_evidence"], [])
            self.assertEqual(evidence["prohibited_overinterpretations"], evidence["boundaries"])
            brief = Path(report.metadata["brief"]).read_text(encoding="utf-8")
            self.assertIn("does not prescribe a model or equation", brief)

    def test_theory_package_rejects_incomplete_formal_result(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            results = project / "artifacts/empirical/results.csv"
            results.write_text(
                results.read_text(encoding="utf-8").replace(",0.125,0.050,", ",,0.050,"),
                encoding="utf-8",
            )

            report = package_theory(project)

            self.assertFalse(report.ok)
            self.assertIn("theory_result", {issue.code for issue in report.errors})

    def test_theory_package_rejects_external_provenance(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = initialized_project(root)
            complete_research_contract(project)
            add_formal_result(project)
            outside = root / "outside.do"
            outside.write_text("external", encoding="utf-8")
            results = project / "artifacts/empirical/results.csv"
            results.write_text(
                results.read_text(encoding="utf-8").replace(
                    "dofiles/03_analysis/01_baseline.do",
                    "../outside.do",
                ),
                encoding="utf-8",
            )

            report = package_theory(project)

            self.assertFalse(report.ok)
            self.assertIn("theory_result", {issue.code for issue in report.errors})

    def test_theory_package_rejects_unreachable_formal_result(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            master = project / "dofiles/00_master.do"
            master.write_text(
                master.read_text(encoding="utf-8").replace(
                    '    "dofiles/03_analysis/01_baseline.do" ///\n',
                    "",
                ),
                encoding="utf-8",
            )

            report = package_theory(project)

            self.assertFalse(report.ok)
            self.assertIn("theory_result", {issue.code for issue in report.errors})

    def test_theory_output_directory_cannot_escape_project_handoff(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = initialized_project(root / "project")
            complete_research_contract(project)
            add_formal_result(project)

            report = package_theory(project, output_dir=root / "outside")

            self.assertFalse(report.ok)
            self.assertIn("theory_output_scope", {issue.code for issue in report.errors})
            self.assertFalse((root / "outside").exists())


if __name__ == "__main__":
    unittest.main()
