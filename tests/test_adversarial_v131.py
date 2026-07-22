from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from econos.common import sha256_file, sha256_json
from econos.provenance import seal_results_manifest, verify_results_manifest
from econos.spec_search import freeze_spec_search, verify_spec_search
from econos.theory import _numeric_result, package_theory
from econos.theory_return import import_theory_return, validate_theory_state
from econos.validation import validate_project
from econos.writing import lint_writing

from tests.helpers import add_formal_result, complete_research_contract, initialized_project
from tests.test_v13_boundaries import _valid_theory_return


def _write_claim(project: Path, claim: dict[str, object]) -> None:
    (project / "artifacts/writing/claims.jsonl").write_text(
        json.dumps(claim, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _set_result_values(project: Path, **updates: str) -> None:
    path = project / "artifacts/empirical/results.csv"
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    if not rows:
        raise AssertionError("fixture result row is missing")
    rows[0].update(updates)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _append_candidate_result(project: Path) -> None:
    path = project / "artifacts/empirical/results.csv"
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    if not rows:
        raise AssertionError("fixture result row is missing")
    candidate = dict(rows[0])
    candidate.update(
        {
            "result_id": "candidate_r2",
            "table_id": "exploratory_table",
            "status": "candidate",
        }
    )
    rows.append(candidate)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _configure_confirmation_search(project: Path) -> Path:
    path = project / "artifacts/empirical/spec-search-plan.toml"
    text = path.read_text(encoding="utf-8")
    replacements = {
        'status = "inactive"': 'status = "planned"',
        'search_target = ""': 'search_target = "x"',
        'theoretical_support = ""': 'theoretical_support = "documented transformation"',
        'fixed_baseline = ""': 'fixed_baseline = "firm and year FE"',
        "candidate_transformations = []": 'candidate_transformations = ["level", "ln1p"]',
        "candidate_measures = []": 'candidate_measures = ["x"]',
        "candidate_estimators = []": 'candidate_estimators = ["FE"]',
        "candidate_samples = []": 'candidate_samples = ["all"]',
        "dimension_order = []": 'dimension_order = ["transformation"]',
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    text += (
        "\n[[candidate]]\n"
        'spec_id = "s1"\n'
        'transformation = "level"\n'
        'measure = "x"\n'
        'estimator = "FE"\n'
        'sample = "all"\n'
        'controls = "baseline"\n'
        'fixed_effects = "firm year"\n'
        'vcov = "cluster firm"\n'
        "\n[[candidate]]\n"
        'spec_id = "s2"\n'
        'transformation = "ln1p"\n'
        'measure = "x"\n'
        'estimator = "FE"\n'
        'sample = "all"\n'
        'controls = "baseline"\n'
        'fixed_effects = "firm year"\n'
        'vcov = "cluster firm"\n'
    )
    path.write_text(text, encoding="utf-8")
    return path


class ContractAdversarialTests(unittest.TestCase):
    def test_paper_spine_rejects_candidate_result(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            _append_candidate_result(project)
            spine = project / "artifacts/research/paper-spine.toml"
            spine.write_text(
                spine.read_text(encoding="utf-8").replace(
                    "result_ids = []",
                    'result_ids = ["candidate_r2"]',
                    1,
                ),
                encoding="utf-8",
            )

            report = validate_project(project)

            self.assertIn("paper_spine_nonformal_result", {issue.code for issue in report.errors})

    def test_formal_paper_spine_requires_verified_citations(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            (project / "artifacts/writing/references.bib").write_text(
                "@article{unverified2026, title={Fixture}}\n",
                encoding="utf-8",
            )
            research = project / "research.toml"
            research.write_text(
                research.read_text(encoding="utf-8").replace('status = "draft"', 'status = "formal"'),
                encoding="utf-8",
            )
            spine = project / "artifacts/research/paper-spine.toml"
            spine.write_text(
                spine.read_text(encoding="utf-8")
                .replace("citation_keys = []", 'citation_keys = ["unverified2026"]', 1)
                .replace('status = "planned"', 'status = "complete"')
                .replace('status = "external_pending"', 'status = "complete"'),
                encoding="utf-8",
            )

            report = validate_project(project)

            self.assertIn("paper_spine_citation_unverified", {issue.code for issue in report.errors})

    def test_mechanism_map_rejects_unknown_classification(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            mechanism = project / "artifacts/research/mechanism-map.toml"
            mechanism.write_text(
                mechanism.read_text(encoding="utf-8").replace(
                    'classification = "channel"',
                    'classification = "generic_checklist_item"',
                ),
                encoding="utf-8",
            )

            report = validate_project(project)

            self.assertIn("mechanism_classification", {issue.code for issue in report.errors})

    def test_string_false_cannot_enable_causal_language(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            card = project / "artifacts/research/identification-card.toml"
            text = card.read_text(encoding="utf-8")
            text = text.replace(
                "causal_language_allowed = false",
                'causal_language_allowed = "false"',
            ).replace("assumptions = []", 'assumptions = ["documented assumption"]')
            card.write_text(text, encoding="utf-8")

            report = validate_project(project)

            self.assertIn("identification_schema", {issue.code for issue in report.errors})

    def test_strict_validation_rejects_incomplete_data_readiness(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            readiness = project / "artifacts/research/data-readiness.toml"
            text = readiness.read_text(encoding="utf-8").replace(
                'data_version = "fixture-v1"',
                'data_version = ""',
            )
            readiness.write_text(text, encoding="utf-8")

            report = validate_project(project, strict=True)

            self.assertIn("data_readiness_incomplete", {issue.code for issue in report.errors})

    def test_formal_result_fingerprint_matches_data_contract(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            _set_result_values(project, data_fingerprint="sha256:another-data-version")

            report = validate_project(project)

            self.assertIn("data_fingerprint_mismatch", {issue.code for issue in report.errors})

    def test_confidence_interval_must_contain_point_estimate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            _set_result_values(project, ci_low="0.200", ci_high="0.300")

            report = validate_project(project)

            self.assertIn("confidence_interval", {issue.code for issue in report.errors})

    def test_formal_result_requires_table_interpretation_fields(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            _set_result_values(project, estimator="", controls="")

            report = validate_project(project)

            self.assertIn("formal_result_incomplete", {issue.code for issue in report.errors})

    def test_paper_spine_rejects_unknown_citation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            spine = project / "artifacts/research/paper-spine.toml"
            spine.write_text(
                spine.read_text(encoding="utf-8").replace(
                    "citation_keys = []",
                    'citation_keys = ["invented2026"]',
                    1,
                ),
                encoding="utf-8",
            )

            report = validate_project(project)

            self.assertIn("unknown_citation_key", {issue.code for issue in report.errors})

    def test_formal_paper_spine_requires_core_sections(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            research = project / "research.toml"
            research.write_text(
                research.read_text(encoding="utf-8").replace('status = "draft"', 'status = "formal"'),
                encoding="utf-8",
            )
            (project / "artifacts/research/paper-spine.toml").write_text(
                "format_version = 1\n\n"
                "[[section]]\n"
                'section_id = "theory_and_hypotheses"\n'
                'purpose = "Integrate external theory."\n'
                "claim_ids = []\nresult_ids = []\ncitation_keys = []\n"
                'status = "complete"\n',
                encoding="utf-8",
            )

            report = validate_project(project)

            self.assertIn("paper_spine_required_section", {issue.code for issue in report.errors})

    def test_formal_claim_must_be_assigned_to_paper_spine(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            _write_claim(
                project,
                {
                    "claim_id": "c1",
                    "text": "结果表明，x 与 y 呈显著正相关。",
                    "strength": "associational",
                    "status": "supported",
                    "result_ids": ["r1"],
                    "citation_keys": [],
                },
            )
            research = project / "research.toml"
            research.write_text(
                research.read_text(encoding="utf-8").replace('status = "draft"', 'status = "formal"'),
                encoding="utf-8",
            )
            spine = project / "artifacts/research/paper-spine.toml"
            spine.write_text(
                spine.read_text(encoding="utf-8").replace('status = "planned"', 'status = "complete"').replace(
                    'status = "external_pending"',
                    'status = "complete"',
                ),
                encoding="utf-8",
            )

            report = validate_project(project)

            self.assertIn("paper_spine_claim_coverage", {issue.code for issue in report.errors})


class WritingAdversarialTests(unittest.TestCase):
    def test_empirical_claim_cannot_mix_formal_and_candidate_results(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            _append_candidate_result(project)
            sentence = "结果表明，x 与 y 呈显著正相关。"
            _write_claim(
                project,
                {
                    "claim_id": "c1",
                    "text": sentence,
                    "strength": "associational",
                    "status": "supported",
                    "result_ids": ["r1", "candidate_r2"],
                    "citation_keys": [],
                },
            )
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text(f"## Results\n{sentence}\n", encoding="utf-8")

            validation = validate_project(project)
            lint = lint_writing(manuscript, project=project)

            self.assertIn("nonformal_claim_evidence", {issue.code for issue in validation.errors})
            self.assertIn("nonformal_claim_in_text", {issue.code for issue in lint.errors})

    def test_writing_style_cannot_raise_hard_marker_limit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            style = project / "writing-style.toml"
            style.write_text(
                style.read_text(encoding="utf-8").replace(
                    "max_structure_markers_per_subsection = 3",
                    "max_structure_markers_per_subsection = 99",
                ),
                encoding="utf-8",
            )
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text("## Results\nNo empirical claim.\n", encoding="utf-8")

            report = lint_writing(manuscript, project=project)

            self.assertIn("writing_style", {issue.code for issue in report.errors})

    def test_writing_style_cannot_lower_required_marker_allowance(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            style = project / "writing-style.toml"
            style.write_text(
                style.read_text(encoding="utf-8").replace(
                    "max_structure_markers_per_subsection = 3",
                    "max_structure_markers_per_subsection = 1",
                ),
                encoding="utf-8",
            )
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text("## Results\nNo empirical claim.\n", encoding="utf-8")

            report = lint_writing(manuscript, project=project)

            self.assertIn("writing_style", {issue.code for issue in report.errors})

    def test_writing_style_cannot_remove_required_marker(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            style = project / "writing-style.toml"
            style.write_text(
                style.read_text(encoding="utf-8").replace('"首先", ', ""),
                encoding="utf-8",
            )
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text("## Results\nNo empirical claim.\n", encoding="utf-8")

            report = lint_writing(manuscript, project=project)

            self.assertIn("writing_style", {issue.code for issue in report.errors})

    def test_four_sentence_initial_markers_without_commas_still_fail(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text(
                "## Results\n"
                "首先我们报告基准结果。其次我们核对样本。"
                "再次我们报告稳健性。最后我们总结证据。\n",
                encoding="utf-8",
            )

            report = lint_writing(manuscript, project=project)

            self.assertIn("structure_marker_limit", {issue.code for issue in report.errors})

    def test_fixed_industry_terms_are_not_structure_markers(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text(
                "## Background\n第一产业增长。第二产业调整。第三产业升级。\n",
                encoding="utf-8",
            )

            report = lint_writing(manuscript, project=project)

            self.assertNotIn("structure_marker_limit", {issue.code for issue in report.errors})

    def test_fixed_ordinal_terms_are_not_structure_markers(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text(
                "## Background\n第一阶段持续两年。第二季度出现调整。"
                "第三次调查完成。最后期限已经确定。\n",
                encoding="utf-8",
            )

            report = lint_writing(manuscript, project=project)

            self.assertNotIn("structure_marker_limit", {issue.code for issue in report.errors})

    def test_suggestive_empirical_claim_cannot_use_only_candidate_result(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project, p_value=0.20)
            _set_result_values(project, status="candidate")
            _write_claim(
                project,
                {
                    "claim_id": "c1",
                    "text": "结果提示，x 与 y 呈正相关。",
                    "strength": "suggestive",
                    "status": "suggestive",
                    "result_ids": ["r1"],
                    "citation_keys": [],
                },
            )

            report = validate_project(project)

            self.assertIn("nonformal_claim_evidence", {issue.code for issue in report.errors})

    def test_formal_claim_must_appear_in_manuscript(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            _write_claim(
                project,
                {
                    "claim_id": "c1",
                    "text": "结果表明，x 与 y 呈显著正相关。",
                    "strength": "associational",
                    "status": "supported",
                    "result_ids": ["r1"],
                    "citation_keys": [],
                },
            )
            research = project / "research.toml"
            research.write_text(
                research.read_text(encoding="utf-8").replace('status = "draft"', 'status = "formal"'),
                encoding="utf-8",
            )
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text("## Results\nThis section contains no mapped finding.\n", encoding="utf-8")

            report = lint_writing(manuscript, project=project)

            self.assertIn("claim_missing_from_manuscript", {issue.code for issue in report.errors})

    def test_promotes_wording_is_treated_as_causal(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project, causal=False)
            add_formal_result(project)
            sentence = "结果表明，x 显著促进 y。"
            _write_claim(
                project,
                {
                    "claim_id": "c1",
                    "text": sentence,
                    "strength": "associational",
                    "status": "supported",
                    "result_ids": ["r1"],
                    "citation_keys": [],
                },
            )
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text(f"## Results\n{sentence}\n", encoding="utf-8")

            report = lint_writing(manuscript, project=project)

            self.assertIn("unmapped_causal_language", {issue.code for issue in report.errors})

    def test_lifts_wording_is_treated_as_causal(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project, causal=False)
            add_formal_result(project)
            sentence = "结果表明，x 显著提升 y。"
            _write_claim(
                project,
                {
                    "claim_id": "c1",
                    "text": sentence,
                    "strength": "associational",
                    "status": "supported",
                    "result_ids": ["r1"],
                    "citation_keys": [],
                },
            )
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text(f"## Results\n{sentence}\n", encoding="utf-8")

            report = lint_writing(manuscript, project=project)

            self.assertIn("unmapped_causal_language", {issue.code for issue in report.errors})

    def test_causal_sentence_requires_causal_claim_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project, causal=True)
            add_formal_result(project)
            sentence = "本文发现，x 导致 y 显著提高。"
            _write_claim(
                project,
                {
                    "claim_id": "c1",
                    "text": sentence,
                    "strength": "associational",
                    "status": "supported",
                    "result_ids": ["r1"],
                    "citation_keys": [],
                },
            )
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text(f"## Results\n{sentence}\n", encoding="utf-8")

            report = lint_writing(manuscript, project=project)

            self.assertIn("causal_claim_mapping", {issue.code for issue in report.errors})

    def test_positive_wording_rejects_negative_linked_results(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            _set_result_values(project, coefficient="-0.125", ci_low="-0.223", ci_high="-0.027")
            sentence = "结果表明，x 与 y 呈显著正相关。"
            _write_claim(
                project,
                {
                    "claim_id": "c1",
                    "text": sentence,
                    "strength": "associational",
                    "status": "supported",
                    "result_ids": ["r1"],
                    "citation_keys": [],
                },
            )
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text(f"## Results\n{sentence}\n", encoding="utf-8")

            report = lint_writing(manuscript, project=project)

            self.assertIn("result_direction_mismatch", {issue.code for issue in report.errors})

    def test_null_wording_rejects_significant_linked_results(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project, p_value=0.01)
            sentence = "本文未发现 x 与 y 关系的统计支持。"
            _write_claim(
                project,
                {
                    "claim_id": "c1",
                    "text": sentence,
                    "strength": "associational",
                    "status": "supported",
                    "result_ids": ["r1"],
                    "citation_keys": [],
                },
            )
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text(f"## Results\n{sentence}\n", encoding="utf-8")

            report = lint_writing(manuscript, project=project)

            self.assertIn("null_result_mismatch", {issue.code for issue in report.errors})

    def test_suggestive_claim_requires_one_calibrated_qualifier(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project, p_value=0.20)
            sentence = "核心解释变量 x 与企业结果 y 呈正相关。"
            _write_claim(
                project,
                {
                    "claim_id": "c1",
                    "text": sentence,
                    "strength": "suggestive",
                    "status": "suggestive",
                    "result_ids": ["r1"],
                    "citation_keys": [],
                },
            )
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text(f"## Results\n{sentence}\n", encoding="utf-8")

            report = lint_writing(manuscript, project=project)

            self.assertIn("suggestive_overstatement", {issue.code for issue in report.errors})

    def test_suggestive_claim_rejects_two_qualifiers(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project, p_value=0.20)
            sentence = "结果提示，x 可能与企业结果 y 呈正相关。"
            _write_claim(
                project,
                {
                    "claim_id": "c1",
                    "text": sentence,
                    "strength": "suggestive",
                    "status": "suggestive",
                    "result_ids": ["r1"],
                    "citation_keys": [],
                },
            )
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text(f"## Results\n{sentence}\n", encoding="utf-8")

            report = lint_writing(manuscript, project=project)

            self.assertIn("suggestive_stacked_qualifiers", {issue.code for issue in report.errors})

    def test_supported_result_rejects_unnecessary_qualifier(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project, p_value=0.04)
            sentence = "结果提示，x 与企业结果 y 呈显著正相关。"
            _write_claim(
                project,
                {
                    "claim_id": "c1",
                    "text": sentence,
                    "strength": "associational",
                    "status": "supported",
                    "result_ids": ["r1"],
                    "citation_keys": [],
                },
            )
            manuscript = project / "manuscript/draft.md"
            manuscript.write_text(f"## Results\n{sentence}\n", encoding="utf-8")

            report = lint_writing(manuscript, project=project)

            self.assertIn("supported_claim_hedged", {issue.code for issue in report.errors})


class SpecificationSearchAdversarialTests(unittest.TestCase):
    def test_freeze_manifest_must_be_a_json_object(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            _configure_confirmation_search(project)
            frozen = freeze_spec_search(project)
            self.assertTrue(frozen.ok, frozen.to_dict())
            (project / "artifacts/empirical/spec-search.freeze.json").write_text(
                "[]\n",
                encoding="utf-8",
            )

            report = verify_spec_search(project)

            self.assertIn("spec_search_freeze", {issue.code for issue in report.errors})

    def test_frozen_plan_detects_candidate_tampering(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            plan = _configure_confirmation_search(project)
            frozen = freeze_spec_search(project)
            self.assertTrue(frozen.ok, frozen.to_dict())
            plan.write_text(
                plan.read_text(encoding="utf-8").replace(
                    '["level", "ln1p"]',
                    '["level", "ln1p", "asinh"]',
                ),
                encoding="utf-8",
            )

            report = verify_spec_search(project)

            self.assertIn("spec_search_freeze_changed", {issue.code for issue in report.errors})

    def test_confirmation_log_rejects_undeclared_candidate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            plan = _configure_confirmation_search(project)
            frozen = freeze_spec_search(project)
            self.assertTrue(frozen.ok, frozen.to_dict())
            plan.write_text(
                plan.read_text(encoding="utf-8").replace(
                    'status = "frozen"',
                    'status = "complete"',
                ),
                encoding="utf-8",
            )
            log = project / "artifacts/empirical/spec-search.csv"
            with log.open("a", newline="", encoding="utf-8") as handle:
                csv.writer(handle).writerow(
                    [
                        "s1",
                        "x",
                        "asinh",
                        "x",
                        "FE",
                        "all",
                        "baseline",
                        "firm year",
                        "cluster firm",
                        "0.10",
                        "0.05",
                        "0.04",
                        "1200",
                        "estimated",
                        "retained for comparison",
                        "explorations/search.do",
                        "explorations/search.log",
                    ]
                )

            report = validate_project(project)

            self.assertIn("spec_search_undeclared_candidate", {issue.code for issue in report.errors})

    def test_confirmation_log_rejects_unplanned_exact_specification(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            plan = _configure_confirmation_search(project)
            frozen = freeze_spec_search(project)
            self.assertTrue(frozen.ok, frozen.to_dict())
            plan.write_text(
                plan.read_text(encoding="utf-8").replace(
                    'status = "frozen"',
                    'status = "complete"',
                ),
                encoding="utf-8",
            )
            log = project / "artifacts/empirical/spec-search.csv"
            with log.open("a", newline="", encoding="utf-8") as handle:
                csv.writer(handle).writerow(
                    [
                        "p_hacked_after_freeze",
                        "x",
                        "level",
                        "x",
                        "FE",
                        "all",
                        "baseline",
                        "firm year",
                        "cluster firm",
                        "0.10",
                        "0.05",
                        "0.04",
                        "1200",
                        "estimated",
                        "added after inspecting interim results",
                        "explorations/search.do",
                        "explorations/search.log",
                    ]
                )

            report = verify_spec_search(project)

            self.assertIn("spec_search_unplanned_spec", {issue.code for issue in report.errors})

    def test_confirmation_log_cannot_change_frozen_controls(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            plan = _configure_confirmation_search(project)
            frozen = freeze_spec_search(project)
            self.assertTrue(frozen.ok, frozen.to_dict())
            log = project / "artifacts/empirical/spec-search.csv"
            with log.open("a", newline="", encoding="utf-8") as handle:
                csv.writer(handle).writerow(
                    [
                        "s1",
                        "x",
                        "level",
                        "x",
                        "FE",
                        "all",
                        "controls selected after seeing p-values",
                        "firm year",
                        "cluster firm",
                        "0.10",
                        "0.05",
                        "0.04",
                        "1200",
                        "estimated",
                        "retained for comparison",
                        "explorations/search.do",
                        "explorations/search.log",
                    ]
                )

            report = verify_spec_search(project)

            self.assertIn("spec_search_candidate_mismatch", {issue.code for issue in report.errors})

    def test_completed_confirmation_requires_every_frozen_spec_id(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            plan = _configure_confirmation_search(project)
            frozen = freeze_spec_search(project)
            self.assertTrue(frozen.ok, frozen.to_dict())
            plan.write_text(
                plan.read_text(encoding="utf-8").replace(
                    'status = "frozen"',
                    'status = "complete"',
                ),
                encoding="utf-8",
            )
            search_do = project / "explorations/search.do"
            search_log = project / "explorations/search.log"
            search_do.write_text("* frozen search fixture\n", encoding="utf-8")
            search_log.write_text("fixture\n", encoding="utf-8")
            log = project / "artifacts/empirical/spec-search.csv"
            with log.open("a", newline="", encoding="utf-8") as handle:
                csv.writer(handle).writerow(
                    [
                        "s1",
                        "x",
                        "level",
                        "x",
                        "FE",
                        "all",
                        "baseline",
                        "firm year",
                        "cluster firm",
                        "0.10",
                        "0.05",
                        "0.04",
                        "1200",
                        "estimated",
                        "retained for comparison",
                        "explorations/search.do",
                        "explorations/search.log",
                    ]
                )

            report = verify_spec_search(project)

            self.assertIn("spec_search_incomplete_coverage", {issue.code for issue in report.errors})


class ApprovalAndManifestAdversarialTests(unittest.TestCase):
    def test_theory_package_omits_unlinked_planning_placeholders(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)

            report = package_theory(project)

            self.assertTrue(report.ok, report.to_dict())
            evidence = json.loads(Path(report.metadata["evidence"]).read_text(encoding="utf-8"))
            self.assertEqual(evidence["robustness_tests"], [])
            self.assertEqual(evidence["mechanism_evidence"], [])

    def test_theory_package_rejects_incomplete_linked_robustness(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            robustness = project / "artifacts/research/robustness-plan.toml"
            robustness.write_text(
                robustness.read_text(encoding="utf-8").replace(
                    "result_ids = []",
                    'result_ids = ["r1"]',
                ),
                encoding="utf-8",
            )

            report = package_theory(project)

            self.assertIn("theory_result_mapping", {issue.code for issue in report.errors})

    def test_theory_numeric_conversion_rejects_zero_sample(self) -> None:
        row = {
            "result_id": "r1",
            "table_id": "t1",
            "column_id": "1",
            "term": "x",
            "outcome": "y",
            "treatment": "x",
            "estimator": "OLS",
            "sample": "fixture",
            "controls": "none",
            "fixed_effects": "none",
            "vcov": "robust",
            "coefficient": "0.1",
            "std_error": "0.05",
            "p_value": "0.04",
            "ci_low": "0.002",
            "ci_high": "0.198",
            "n": "0",
            "economic_magnitude": "0.1 outcome units",
            "economic_unit": "outcome units",
            "source_do": "dofiles/03_analysis/01_baseline.do",
            "source_log": "logs/01_baseline.log",
            "data_fingerprint": "fixture-data",
            "status": "formal",
        }

        with self.assertRaisesRegex(ValueError, "invalid n"):
            _numeric_result(row)

    def test_seal_rejects_incomplete_formal_ledger(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project, sealed=False)
            _set_result_values(project, controls="")
            binary = project / ".fixture-stata"
            binary.write_text("fixture Stata binary\n", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "missing controls"):
                seal_results_manifest(
                    project,
                    entry_dofile=project / "dofiles/00_master.do",
                    audited_dofiles=[project / "dofiles/03_analysis/01_baseline.do"],
                    fresh_logs=[project / "logs/01_baseline.log"],
                    stata_binary=binary,
                    command_arguments=["-b", "do", "dofiles/00_master.do"],
                    allow_external_commands=False,
                    ledger_rewritten_during_run=True,
                    raw_data_unchanged=True,
                    external_data_unchanged=True,
                    formal_code_unchanged=True,
                    research_contracts_unchanged=True,
                )

    def test_theory_package_rejects_data_version_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            readiness = project / "artifacts/research/data-readiness.toml"
            readiness.write_text(
                readiness.read_text(encoding="utf-8").replace(
                    'data_fingerprint = "sha256:test-data"',
                    'data_fingerprint = "sha256:different-data"',
                ),
                encoding="utf-8",
            )

            report = package_theory(project)

            self.assertIn("theory_result", {issue.code for issue in report.errors})

    def test_theory_package_requires_ready_data_contract(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            readiness = project / "artifacts/research/data-readiness.toml"
            readiness.write_text(
                readiness.read_text(encoding="utf-8").replace(
                    'status = "ready"',
                    'status = "draft"',
                ),
                encoding="utf-8",
            )

            report = package_theory(project)

            self.assertIn("theory_data_readiness", {issue.code for issue in report.errors})

    def test_theory_package_rejects_research_identification_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            card = project / "artifacts/research/identification-card.toml"
            card.write_text(
                card.read_text(encoding="utf-8").replace(
                    'treatment = "x"',
                    'treatment = "different treatment"',
                ),
                encoding="utf-8",
            )

            report = package_theory(project)

            self.assertIn("theory_contract_mismatch", {issue.code for issue in report.errors})

    def test_theory_assumption_citation_requires_verification(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            (project / "artifacts/writing/references.bib").write_text(
                "@article{smith2020, title={Fixture}}\n",
                encoding="utf-8",
            )
            return_path, manuscript_path = _valid_theory_return(project)
            value = json.loads(return_path.read_text(encoding="utf-8"))
            value["theory"]["assumptions"][0]["citation_keys"] = ["smith2020"]
            return_path.write_text(json.dumps(value), encoding="utf-8")
            imported = import_theory_return(project, return_path, manuscript_path)
            self.assertTrue(imported.ok, imported.to_dict())

            report = validate_theory_state(project)

            self.assertIn("theory_citation_unverified", {issue.code for issue in report.errors})

    def test_verified_citation_requires_locator_and_timestamp(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            (project / "artifacts/writing/references.bib").write_text(
                "@article{smith2020, title={Fixture}}\n",
                encoding="utf-8",
            )
            (project / "artifacts/writing/citations.jsonl").write_text(
                json.dumps(
                    {
                        "citation_key": "smith2020",
                        "status": "verified",
                        "verified_against": "publisher metadata",
                    }
                )
                + "\n",
                encoding="utf-8",
            )

            report = validate_project(project, strict=True)

            self.assertIn("citation_verification_source", {issue.code for issue in report.errors})
            self.assertIn("citation_verification_time", {issue.code for issue in report.errors})

    def test_blocking_review_requires_substantive_disposition(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            finding = {
                "review_id": "review-1",
                "finding_id": "finding-1",
                "round": 1,
                "severity": "blocking",
                "category": "identification",
                "finding": "The identifying assumption is unsupported.",
                "disposition": "rejected_with_reason",
                "response": "No.",
                "manuscript_change": "",
            }
            (project / "artifacts/writing/review-findings.jsonl").write_text(
                json.dumps(finding) + "\n",
                encoding="utf-8",
            )

            report = validate_project(project)

            self.assertIn("review_response", {issue.code for issue in report.errors})

    def test_manifest_rejects_self_consistent_empty_command(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            path = project / "artifacts/empirical/results.manifest.json"
            manifest = json.loads(path.read_text(encoding="utf-8"))
            manifest["run"]["command"] = {}
            manifest["run"]["command_sha256"] = sha256_json({})
            path.write_text(json.dumps(manifest), encoding="utf-8")

            report = verify_results_manifest(project)

            self.assertIn("results_manifest_command", {issue.code for issue in report.errors})

    def test_manifest_detects_post_run_identification_change(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            card = project / "artifacts/research/identification-card.toml"
            card.write_text(
                card.read_text(encoding="utf-8").replace(
                    'comparison = "within firm"',
                    'comparison = "post-run comparison"',
                ),
                encoding="utf-8",
            )

            report = verify_results_manifest(project)

            self.assertIn("results_manifest_contract", {issue.code for issue in report.errors})

    def test_manifest_allows_nonempirical_project_status_change(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            research = project / "research.toml"
            research.write_text(
                research.read_text(encoding="utf-8").replace(
                    'status = "draft"',
                    'status = "formal"',
                ),
                encoding="utf-8",
            )

            report = verify_results_manifest(project)

            self.assertTrue(report.ok, report.to_dict())

    def test_theory_import_rejects_tampered_evidence_with_updated_return_hash(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            return_path, manuscript_path = _valid_theory_return(project)
            evidence_path = project / "handoff/opus_evidence.json"
            evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
            evidence["results"][0]["coefficient"] = 99.0
            evidence_path.write_text(json.dumps(evidence), encoding="utf-8")
            returned = json.loads(return_path.read_text(encoding="utf-8"))
            returned["evidence_sha256"] = sha256_file(evidence_path)
            return_path.write_text(json.dumps(returned), encoding="utf-8")

            report = import_theory_return(project, return_path, manuscript_path)

            self.assertIn("theory_evidence_changed", {issue.code for issue in report.errors})


if __name__ == "__main__":
    unittest.main()
