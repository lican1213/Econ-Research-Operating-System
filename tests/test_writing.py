from __future__ import annotations

import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from econos.writing import lint_writing

from tests.helpers import add_formal_result, complete_research_contract, initialized_project


class WritingLintTests(unittest.TestCase):
    def _write(self, root: Path, body: str) -> Path:
        path = root / "draft.md"
        path.write_text(body, encoding="utf-8")
        return path

    def test_three_structure_markers_pass(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manuscript = self._write(
                root,
                "## Results\n首先，报告基准结果。\n其次，解释经济量级。\n最后，陈述边界。\n",
            )
            report = lint_writing(manuscript)
            self.assertTrue(report.ok, report.to_dict())
            self.assertEqual(report.metadata["structure_marker_count"], 3)

    def test_four_structure_markers_fail_within_one_subsection(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manuscript = self._write(
                root,
                "## Results\n首先，甲。\n其次，乙。\n再次，丙。\n最后，丁。\n",
            )
            report = lint_writing(manuscript)
            self.assertFalse(report.ok)
            self.assertIn("structure_marker_limit", {issue.code for issue in report.errors})
            marker_issues = [issue for issue in report.errors if issue.code == "structure_marker_limit"]
            self.assertEqual(len(marker_issues), 4)
            self.assertEqual([issue.line for issue in marker_issues], [2, 3, 4, 5])

    def test_marker_limit_resets_by_subsection(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manuscript = self._write(
                root,
                "## Baseline\n首先，甲。\n其次，乙。\n再次，丙。\n"
                "## Robustness\n首先，甲。\n其次，乙。\n最后，丙。\n",
            )
            report = lint_writing(manuscript)
            self.assertTrue(report.ok, report.to_dict())

    def test_first_level_heading_ends_previous_subsection(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manuscript = self._write(
                root,
                "# Empirical results\n## Baseline\n首先，甲。\n其次，乙。\n再次，丙。\n"
                "# Conclusion\n最后，丁。\n",
            )

            report = lint_writing(manuscript)

            self.assertTrue(report.ok, report.to_dict())
            self.assertEqual(report.metadata["subsection_count"], 3)

    def test_stacked_hedges_fail(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manuscript = self._write(root, "## Results\n该结果可能在一定程度上表明关系存在。\n")
            report = lint_writing(manuscript)
            self.assertFalse(report.ok)
            self.assertIn("stacked_hedges", {issue.code for issue in report.errors})

    def test_strong_causal_wording_fails_when_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = initialized_project(root)
            complete_research_contract(project, causal=False)
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text("## Results\nx 导致 y 显著提高。\n", encoding="utf-8")
            report = lint_writing(manuscript, project=project)
            self.assertFalse(report.ok)
            self.assertIn("unmapped_causal_language", {issue.code for issue in report.errors})

    def test_direct_finding_with_formal_evidence_passes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = initialized_project(root)
            complete_research_contract(project, causal=False)
            add_formal_result(project)
            text = "结果表明，x 与 y 呈显著正相关。"
            claim = {
                "claim_id": "c1",
                "text": text,
                "strength": "associational",
                "status": "supported",
                "result_ids": ["r1"],
                "citation_keys": [],
            }
            (project / "artifacts/writing/claims.jsonl").write_text(
                json.dumps(claim, ensure_ascii=False) + "\n", encoding="utf-8"
            )
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text(f"## Results\n{text}\n", encoding="utf-8")
            report = lint_writing(manuscript, project=project)
            self.assertTrue(report.ok, report.to_dict())

    def test_paraphrased_direct_effect_still_checks_result_precision(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = initialized_project(root)
            complete_research_contract(project, causal=False)
            add_formal_result(project, p_value=0.20)
            claim = {
                "claim_id": "c1",
                "text": "结果表明，x与y呈显著正相关。",
                "strength": "associational",
                "status": "supported",
                "result_ids": ["r1"],
                "citation_keys": [],
            }
            (project / "artifacts/writing/claims.jsonl").write_text(
                json.dumps(claim, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text("## Results\n结果表明，x 与 y 呈显著正相关。\n", encoding="utf-8")

            report = lint_writing(manuscript, project=project)

            self.assertFalse(report.ok)
            self.assertIn("result_strength_mismatch", {issue.code for issue in report.errors})

    def test_unmapped_direct_finding_fails(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = initialized_project(root)
            complete_research_contract(project, causal=False)
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text("## Results\n本文发现，x 与 y 呈正相关。\n", encoding="utf-8")
            report = lint_writing(manuscript, project=project)
            self.assertFalse(report.ok)
            self.assertIn("unmapped_strong_claim", {issue.code for issue in report.errors})

    def test_unmapped_significant_effect_fails_without_lead_phrase(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = initialized_project(root)
            complete_research_contract(project, causal=False)
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text("## Results\nx 与 y 呈显著正相关。\n", encoding="utf-8")
            report = lint_writing(manuscript, project=project)
            self.assertFalse(report.ok)
            self.assertIn("unmapped_strong_claim", {issue.code for issue in report.errors})

    def test_short_generic_claim_does_not_map_full_finding(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = initialized_project(root)
            complete_research_contract(project, causal=False)
            add_formal_result(project)
            claim = {
                "claim_id": "c1",
                "text": "结果表明",
                "strength": "associational",
                "status": "supported",
                "result_ids": ["r1"],
                "citation_keys": [],
            }
            (project / "artifacts/writing/claims.jsonl").write_text(
                json.dumps(claim, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text("## Results\n结果表明，x 与 y 呈显著正相关。\n", encoding="utf-8")

            report = lint_writing(manuscript, project=project)

            self.assertFalse(report.ok)
            self.assertIn("unmapped_strong_claim", {issue.code for issue in report.errors})

    def test_english_causal_wording_fails_when_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = initialized_project(root)
            complete_research_contract(project, causal=False)
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text("## Results\nx causes y.\n", encoding="utf-8")
            report = lint_writing(manuscript, project=project)
            self.assertFalse(report.ok)
            self.assertIn("unmapped_causal_language", {issue.code for issue in report.errors})

    def test_significance_threshold_method_sentence_is_not_a_finding(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = initialized_project(root)
            complete_research_contract(project, causal=False)
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text("## Method\n显著性水平设定为 10%。\n", encoding="utf-8")
            report = lint_writing(manuscript, project=project)
            self.assertTrue(report.ok, report.to_dict())

    def test_docx_uncompressed_size_limit_blocks_zip_bomb_shape(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            manuscript = Path(directory) / "bomb.docx"
            with zipfile.ZipFile(manuscript, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("word/document.xml", b"0" * (101 * 1024 * 1024))

            report = lint_writing(manuscript)

            self.assertFalse(report.ok)
            self.assertIn("manuscript_parse", {issue.code for issue in report.errors})

    def test_docx_dtd_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            manuscript = Path(directory) / "entity.docx"
            document = b'<!DOCTYPE x [<!ENTITY y "boom">]><x>&y;</x>'
            with zipfile.ZipFile(manuscript, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("word/document.xml", document)

            report = lint_writing(manuscript)

            self.assertFalse(report.ok)
            self.assertIn("manuscript_parse", {issue.code for issue in report.errors})

    def test_invalid_writing_style_returns_report_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = initialized_project(root)
            (project / "writing-style.toml").write_text(
                "[style]\nstructure_markers = 3\n",
                encoding="utf-8",
            )

            report = lint_writing(project / "manuscript/draft.md", project=project)

            self.assertFalse(report.ok)
            self.assertIn("writing_style", {issue.code for issue in report.errors})

    def test_invalid_identification_card_returns_report_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = initialized_project(root)
            (project / "artifacts/research/identification-card.toml").write_text(
                "invalid = [\n",
                encoding="utf-8",
            )

            report = lint_writing(project / "manuscript/draft.md", project=project)

            self.assertFalse(report.ok)
            self.assertIn("identification_audit_unavailable", {issue.code for issue in report.errors})


if __name__ == "__main__":
    unittest.main()
