from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from econos.validation import validate_project

from tests.helpers import add_formal_result, complete_research_contract, initialized_project


class ProjectValidationTests(unittest.TestCase):
    def test_fresh_project_is_valid_draft_with_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            report = validate_project(project)
            self.assertTrue(report.ok)
            self.assertGreater(len(report.warnings), 0)

    def test_complete_formal_result_has_traceable_provenance(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            report = validate_project(project, strict=True)
            self.assertTrue(report.ok, report.to_dict())
            self.assertEqual(report.metadata["formal_result_count"], 1)

    def test_causal_claim_is_blocked_without_identification_permission(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project, causal=False)
            add_formal_result(project)
            claim = {
                "claim_id": "c1",
                "text": "x causes y",
                "strength": "causal",
                "status": "supported",
                "result_ids": ["r1"],
                "citation_keys": [],
            }
            (project / "artifacts/writing/claims.jsonl").write_text(
                json.dumps(claim) + "\n", encoding="utf-8"
            )
            report = validate_project(project)
            self.assertFalse(report.ok)
            self.assertIn("causal_language", {issue.code for issue in report.errors})

    def test_supported_empirical_claim_requires_formal_result(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project, causal=False)
            add_formal_result(project)
            results_path = project / "artifacts/empirical/results.csv"
            results_path.write_text(
                results_path.read_text(encoding="utf-8").replace(",formal\n", ",candidate\n"),
                encoding="utf-8",
            )
            claim = {
                "claim_id": "c1",
                "text": "结果表明 x 与 y 正相关。",
                "strength": "associational",
                "status": "supported",
                "result_ids": ["r1"],
                "citation_keys": [],
            }
            (project / "artifacts/writing/claims.jsonl").write_text(
                json.dumps(claim, ensure_ascii=False) + "\n", encoding="utf-8"
            )
            report = validate_project(project)
            self.assertFalse(report.ok)
            self.assertIn("nonformal_claim_evidence", {issue.code for issue in report.errors})

    def test_formal_result_must_be_reachable_from_master(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project, causal=False)
            add_formal_result(project)
            master = project / "dofiles/00_master.do"
            master.write_text(
                master.read_text(encoding="utf-8").replace(
                    '    "dofiles/03_analysis/01_baseline.do" ///\n', ""
                ),
                encoding="utf-8",
            )
            report = validate_project(project)
            self.assertFalse(report.ok)
            self.assertIn("formal_unreachable", {issue.code for issue in report.errors})

    def test_formal_provenance_cannot_escape_project(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = initialized_project(root)
            complete_research_contract(project, causal=False)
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

            report = validate_project(project)

            self.assertFalse(report.ok)
            self.assertIn("formal_provenance_scope", {issue.code for issue in report.errors})

    def test_nonfinite_result_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            results = project / "artifacts/empirical/results.csv"
            results.write_text(
                results.read_text(encoding="utf-8").replace(",0.125,0.050,", ",nan,0.050,"),
                encoding="utf-8",
            )

            report = validate_project(project)

            self.assertFalse(report.ok)
            self.assertIn("numeric_result", {issue.code for issue in report.errors})

    def test_fractional_sample_size_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            results = project / "artifacts/empirical/results.csv"
            results.write_text(
                results.read_text(encoding="utf-8").replace(",1200,", ",1200.5,"),
                encoding="utf-8",
            )

            report = validate_project(project)

            self.assertFalse(report.ok)
            self.assertIn("sample_size", {issue.code for issue in report.errors})

    def test_ragged_result_row_returns_validation_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            results = project / "artifacts/empirical/results.csv"
            header = results.read_text(encoding="utf-8").splitlines()[0]
            results.write_text(f"{header}\nr1,table_1\n", encoding="utf-8")

            report = validate_project(project)

            self.assertFalse(report.ok)
            self.assertIn("invalid_results", {issue.code for issue in report.errors})

    def test_non_table_paths_configuration_returns_validation_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            research = project / "research.toml"
            text = research.read_text(encoding="utf-8")
            text = text.replace("format_version = 1\n", 'format_version = 1\npaths = "invalid"\n')
            text = text.replace("[paths]\n", "")
            research.write_text(text, encoding="utf-8")

            report = validate_project(project)

            self.assertFalse(report.ok)
            self.assertIn("research_schema", {issue.code for issue in report.errors})

    def test_formal_status_runs_writing_lint_and_blocks_pending_theory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project, causal=False)
            research = project / "research.toml"
            research.write_text(
                research.read_text(encoding="utf-8").replace('status = "draft"', 'status = "formal"'),
                encoding="utf-8",
            )
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text(
                "## Results\n首先，甲。\n其次，乙。\n再次，丙。\n最后，丁。\n",
                encoding="utf-8",
            )
            report = validate_project(project)
            codes = {issue.code for issue in report.errors}
            self.assertIn("structure_marker_limit", codes)
            self.assertIn("external_pending_section", codes)

    def test_strict_supported_citation_requires_verified_record(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project, causal=False)
            (project / "artifacts/writing/references.bib").write_text(
                "@article{smith2020, title={Verified fixture}}\n", encoding="utf-8"
            )
            claim = {
                "claim_id": "c1",
                "text": "Prior evidence establishes the association.",
                "strength": "associational",
                "status": "supported",
                "result_ids": [],
                "citation_keys": ["smith2020"],
            }
            (project / "artifacts/writing/claims.jsonl").write_text(
                json.dumps(claim) + "\n", encoding="utf-8"
            )
            missing = validate_project(project, strict=True)
            self.assertIn("missing_citation_verification", {issue.code for issue in missing.errors})

            citation = {
                "citation_key": "smith2020",
                "status": "verified",
                "verified_against": "publisher metadata and full text",
                "locator": "p. 12, Table 3",
                "checked_at": "2026-07-22T12:00:00+08:00",
            }
            (project / "artifacts/writing/citations.jsonl").write_text(
                json.dumps(citation) + "\n", encoding="utf-8"
            )
            verified = validate_project(project, strict=True)
            self.assertTrue(verified.ok, verified.to_dict())


if __name__ == "__main__":
    unittest.main()
