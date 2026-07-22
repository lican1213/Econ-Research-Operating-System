from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from econos.common import sha256_file
from econos.provenance import verify_results_manifest
from econos.router import activate_route, verify_active_route
from econos.stata import run_pipeline, run_stata
from econos.tables import render_tables
from econos.theory import package_theory
from econos.theory_return import (
    approve_theory,
    import_theory_return,
    validate_theory_state,
)
from econos.validation import validate_project

from tests.helpers import add_formal_result, complete_research_contract, initialized_project


def _write_fake_stata(project: Path, *, rewrite_results: bool) -> Path:
    stage = project / "dofiles/03_analysis/01_baseline.do"
    stage.write_text(
        "version 17\nset more off\nset varabbrev off\n"
        'log using "logs/01_baseline.log", replace text\nlog close\n',
        encoding="utf-8",
    )
    results_path = project / "artifacts/empirical/results.csv"
    header = results_path.read_text(encoding="utf-8").splitlines()[0]
    row = ",".join(
        [
            "r1",
            "table_1",
            "1",
            "x",
            "y",
            "x",
            "FE",
            "all firms",
            "Yes",
            "firm and year",
            "cluster firm",
            "0.125",
            "0.050",
            "0.04",
            "0.027",
            "0.223",
            "1200",
            "0.125 outcome units per x unit",
            "outcome units per x unit",
            "",
            "dofiles/03_analysis/01_baseline.do",
            "logs/01_baseline.log",
            "sha256:test-data",
            "formal",
        ]
    )
    binary = project / ".fake-stata"
    lines = [
        "#!/bin/sh",
        "printf 'batch transcript\\n' > 00_master.log",
        "printf 'completed\\n' > logs/00_master.log",
        "printf 'completed\\n' > logs/01_baseline.log",
    ]
    if rewrite_results:
        lines.append(
            "printf '%s\\n' "
            + f"'{header}' '{row}'"
            + " > artifacts/empirical/results.csv"
        )
    binary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    binary.chmod(0o755)
    return binary


def _valid_theory_return(project: Path) -> tuple[Path, Path]:
    package = package_theory(project)
    if not package.ok:
        raise AssertionError(package.to_dict())
    contract_path = Path(package.metadata["return_contract"])
    value = json.loads(contract_path.read_text(encoding="utf-8"))
    value["model"] = "claude-opus-4-6"
    value["theory"]["benchmark_model"] = "A documented benchmark model"
    value["theory"]["assumptions"][0]["statement"] = "Firms face heterogeneous adjustment costs."
    value["theory"]["mechanism"] = "The treatment lowers the marginal adjustment cost."
    value["theory"]["equilibrium_results"][0].update(
        {
            "statement": "The optimal outcome rises with the treatment.",
            "derivation": "The first-order condition implies dy/dx > 0 under A1.",
        }
    )
    value["theory"]["predictions"][0]["statement"] = "The treatment is positively associated with the outcome."
    value["theory"]["empirical_mapping"][0].update(
        {
            "result_ids": ["r1"],
            "interpretation": "R1 is consistent with P1 within the identification boundary.",
        }
    )
    value["theory"]["scope_conditions"] = ["The adjustment-cost assumption holds."]
    value["theory"]["unresolved_tensions"] = ["The design does not identify the mechanism causally."]
    return_path = project / "opus-return-input.json"
    manuscript_path = project / "opus-theory-input.md"
    return_path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    manuscript_path.write_text(
        "## Theory and hypotheses\n\nThe benchmark and derivation imply prediction P1.\n",
        encoding="utf-8",
    )
    return return_path, manuscript_path


class RouteBoundaryTests(unittest.TestCase):
    def test_writing_routes_include_their_evidence_sidecars(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))

            report = activate_route(project, "writing-section-draft")

            self.assertTrue(report.ok, report.to_dict())
            manifest = json.loads(
                (project / "artifacts/system/active-route.json").read_text(encoding="utf-8")
            )
            allowed = set(manifest["allowed_context"])
            self.assertIn("artifacts/empirical/results.manifest.json", allowed)
            self.assertIn("artifacts/writing/citations.jsonl", allowed)
            self.assertIn("artifacts/research/theory-status.toml", allowed)

    def test_route_materializes_exactly_one_allowlisted_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))

            report = activate_route(project, "empirical-ordinary")

            self.assertTrue(report.ok, report.to_dict())
            prompt = project / "artifacts/system/active-route.md"
            text = prompt.read_text(encoding="utf-8")
            self.assertIn("Active EconOS route: empirical-ordinary", text)
            self.assertNotIn("Explicit full ARS route", text)
            manifest = json.loads(
                (project / "artifacts/system/active-route.json").read_text(encoding="utf-8")
            )
            self.assertFalse(manifest["enforcement"]["filesystem_isolation"])
            self.assertEqual(manifest["vendor_context"], [])
            self.assertTrue(verify_active_route(project, required=True).ok)

    def test_route_prompt_tampering_is_detected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            self.assertTrue(activate_route(project, "writing-reviewer").ok)
            prompt = project / "artifacts/system/active-route.md"
            prompt.write_text(prompt.read_text(encoding="utf-8") + "load vendor/**\n", encoding="utf-8")

            report = verify_active_route(project, required=True)

            self.assertIn("route_prompt_changed", {issue.code for issue in report.errors})

    def test_coordinated_route_tampering_is_detected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            self.assertTrue(activate_route(project, "empirical-ordinary").ok)
            prompt = project / "artifacts/system/active-route.md"
            prompt.write_text(prompt.read_text(encoding="utf-8") + "load vendor/**\n", encoding="utf-8")
            manifest_path = project / "artifacts/system/active-route.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["materialized_prompt"]["sha256"] = sha256_file(prompt)
            manifest["optional_context"].append("vendor/**")
            serialized = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
            manifest_path.write_text(serialized, encoding="utf-8")
            (project / manifest["history_path"]).write_text(serialized, encoding="utf-8")

            report = verify_active_route(project, required=True)

            codes = {issue.code for issue in report.errors}
            self.assertIn("route_prompt_changed", codes)
            self.assertIn("route_context_changed", codes)

    def test_repeated_route_activations_keep_distinct_history(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            first = activate_route(project, "writing-reviewer")
            second = activate_route(project, "writing-reviewer")

            self.assertTrue(first.ok, first.to_dict())
            self.assertTrue(second.ok, second.to_dict())
            self.assertNotEqual(first.metadata["history_manifest"], second.metadata["history_manifest"])
            self.assertTrue(Path(first.metadata["history_manifest"]).is_file())
            self.assertTrue(Path(second.metadata["history_manifest"]).is_file())

    def test_unknown_route_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            report = activate_route(project, "invented-route")
            self.assertIn("route_unknown", {issue.code for issue in report.errors})


class FormalResultManifestTests(unittest.TestCase):
    def test_strict_validation_blocks_unsealed_formal_result(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project, sealed=False)

            report = validate_project(project, strict=True)

            self.assertIn("results_manifest_missing", {issue.code for issue in report.errors})

    def test_successful_fresh_pipeline_seals_result_ledger(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            binary = _write_fake_stata(project, rewrite_results=True)

            run = run_stata(
                project,
                Path("dofiles/00_master.do"),
                binary=str(binary),
                seal_results=True,
            )

            self.assertTrue(run.ok, run.to_dict())
            verified = verify_results_manifest(project)
            self.assertTrue(verified.ok, verified.to_dict())
            self.assertTrue(verified.metadata["tamper_evident"])
            self.assertFalse(verified.metadata["producer_authenticated"])
            manifest = json.loads(
                (project / "artifacts/empirical/results.manifest.json").read_text(encoding="utf-8")
            )
            self.assertNotIn("00_master.log", {item["path"] for item in manifest["run"]["logs"]})

    def test_pipeline_cannot_seal_a_stale_ledger(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project, sealed=False)
            binary = _write_fake_stata(project, rewrite_results=False)

            report = run_stata(
                project,
                Path("dofiles/00_master.do"),
                binary=str(binary),
                seal_results=True,
            )

            self.assertIn("results_manifest_seal", {issue.code for issue in report.errors})
            self.assertFalse((project / "artifacts/empirical/results.manifest.json").exists())

    def test_individual_stage_cannot_seal_formal_results(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            binary = _write_fake_stata(project, rewrite_results=True)

            report = run_stata(
                project,
                Path("dofiles/03_analysis/01_baseline.do"),
                binary=str(binary),
                seal_results=True,
            )

            self.assertIn("results_manifest_seal", {issue.code for issue in report.errors})
            self.assertFalse((project / "artifacts/empirical/results.manifest.json").exists())

    def test_pipeline_uses_the_configured_master_dofile(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            research = project / "research.toml"
            research.write_text(
                research.read_text(encoding="utf-8").replace(
                    'master_dofile = "dofiles/00_master.do"',
                    'master_dofile = "dofiles/custom_master.do"',
                ),
                encoding="utf-8",
            )
            custom_master = project / "dofiles/custom_master.do"
            custom_master.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/custom_master.log", replace text\n'
                'do "dofiles/03_analysis/01_baseline.do"\n'
                "log close\n",
                encoding="utf-8",
            )
            binary = _write_fake_stata(project, rewrite_results=True)

            report = run_pipeline(project, binary=str(binary))

            self.assertTrue(report.ok, report.to_dict())
            manifest = json.loads(
                (project / "artifacts/empirical/results.manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["run"]["entry_dofile"], "dofiles/custom_master.do")
            self.assertTrue(verify_results_manifest(project).ok)

    def test_post_run_result_edit_blocks_validation_and_tables(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            results = project / "artifacts/empirical/results.csv"
            results.write_text(
                results.read_text(encoding="utf-8").replace(",0.125,0.050,", ",0.500,0.050,"),
                encoding="utf-8",
            )

            verified = verify_results_manifest(project)
            table = render_tables(project, pdf=False)

            self.assertIn("results_manifest_ledger", {issue.code for issue in verified.errors})
            self.assertFalse(table.ok)

    def test_post_run_log_edit_is_detected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            (project / "logs/01_baseline.log").write_text("changed after run\n", encoding="utf-8")

            report = verify_results_manifest(project)

            self.assertIn("results_manifest_log", {issue.code for issue in report.errors})


class TheoryReturnBoundaryTests(unittest.TestCase):
    def test_import_requires_review_before_approval(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            return_path, manuscript_path = _valid_theory_return(project)

            imported = import_theory_return(project, return_path, manuscript_path)
            pending = validate_theory_state(project, required=True)
            approved = approve_theory(
                project,
                reviewer="method-reviewer",
                review_note="Checked assumptions, derivation, predictions, and result mappings.",
            )
            final_state = validate_theory_state(project, required=True)

            self.assertTrue(imported.ok, imported.to_dict())
            self.assertIn("theory_unreviewed", {issue.code for issue in pending.errors})
            self.assertTrue(approved.ok, approved.to_dict())
            self.assertTrue(final_state.ok, final_state.to_dict())

    def test_import_rejects_stale_evidence_hash(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            return_path, manuscript_path = _valid_theory_return(project)
            value = json.loads(return_path.read_text(encoding="utf-8"))
            value["evidence_sha256"] = "0" * 64
            return_path.write_text(json.dumps(value), encoding="utf-8")

            report = import_theory_return(project, return_path, manuscript_path)

            self.assertIn("theory_import_evidence", {issue.code for issue in report.errors})

    def test_import_rejects_result_not_supplied_to_opus(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            return_path, manuscript_path = _valid_theory_return(project)
            value = json.loads(return_path.read_text(encoding="utf-8"))
            value["theory"]["empirical_mapping"][0]["result_ids"] = ["invented-result"]
            return_path.write_text(json.dumps(value), encoding="utf-8")

            report = import_theory_return(project, return_path, manuscript_path)

            self.assertIn("theory_return_result", {issue.code for issue in report.errors})

    def test_import_rejects_evidence_from_previous_sealed_run(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            return_path, manuscript_path = _valid_theory_return(project)
            manifest_path = project / "artifacts/empirical/results.manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["sealed_at"] = "2099-01-01T00:00:00Z"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            report = import_theory_return(project, return_path, manuscript_path)

            self.assertIn("theory_import_stale_results", {issue.code for issue in report.errors})

    def test_import_rejects_missing_derivation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            complete_research_contract(project)
            add_formal_result(project)
            return_path, manuscript_path = _valid_theory_return(project)
            value = json.loads(return_path.read_text(encoding="utf-8"))
            value["theory"]["equilibrium_results"][0]["derivation"] = ""
            return_path.write_text(json.dumps(value), encoding="utf-8")

            report = import_theory_return(project, return_path, manuscript_path)

            self.assertIn("theory_return_equilibrium", {issue.code for issue in report.errors})


class ResearchAndReviewerBoundaryTests(unittest.TestCase):
    def test_frozen_spec_search_requires_declared_candidates(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            plan = project / "artifacts/empirical/spec-search-plan.toml"
            text = plan.read_text(encoding="utf-8")
            text = text.replace('status = "inactive"', 'status = "frozen"')
            text = text.replace("frozen_before_execution = false", "frozen_before_execution = true")
            plan.write_text(text, encoding="utf-8")

            report = validate_project(project)

            codes = {issue.code for issue in report.errors}
            self.assertIn("spec_search_incomplete", codes)
            self.assertIn("spec_search_candidates", codes)

    def test_formal_project_blocks_open_blocking_review(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = initialized_project(Path(directory))
            research = project / "research.toml"
            research.write_text(
                research.read_text(encoding="utf-8").replace('status = "draft"', 'status = "formal"'),
                encoding="utf-8",
            )
            finding = {
                "review_id": "review-1",
                "finding_id": "finding-1",
                "round": 1,
                "severity": "blocking",
                "category": "identification",
                "finding": "The identifying assumption is unsupported.",
                "disposition": "open",
                "response": "",
                "manuscript_change": "",
            }
            (project / "artifacts/writing/review-findings.jsonl").write_text(
                json.dumps(finding) + "\n", encoding="utf-8"
            )

            report = validate_project(project)

            self.assertIn("open_blocking_review", {issue.code for issue in report.errors})


if __name__ == "__main__":
    unittest.main()
