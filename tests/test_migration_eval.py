from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from econos.evaluation import build_eval_matrix
from econos.migration import migrate_project


class MigrationAndEvalTests(unittest.TestCase):
    def test_migration_is_dry_run_by_default_and_excludes_raw_data(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "legacy"
            source.mkdir()
            (source / "analysis.do").write_text("reg y x\n", encoding="utf-8")
            (source / "data").mkdir()
            (source / "data/raw.dta").write_bytes(b"raw")
            (source / "docs").mkdir()
            (source / "docs/变量映射.csv").write_text("name,label\nx,X\n", encoding="utf-8")
            (source / "docs/变量映射副本.csv").write_text("name,label\nx,X\n", encoding="utf-8")
            (source / "docs/old_prompt.md").write_text("legacy prompt", encoding="utf-8")
            (source / "drafts").mkdir()
            (source / "drafts/table1.csv").write_text("term,beta\nx,1\n", encoding="utf-8")
            (source / "paper_rewriting_output").mkdir()
            (source / "paper_rewriting_output/paper_spine_config.json").write_text(
                '{"legacy": true}\n', encoding="utf-8"
            )
            (source / "AGENTS.md").write_text("legacy rules", encoding="utf-8")
            before = (source / "analysis.do").read_bytes()

            dry_target = root / "dry-target"
            dry = migrate_project(source, dry_target)
            self.assertEqual(dry["mode"], "dry-run")
            self.assertFalse(dry_target.exists())
            self.assertEqual((source / "analysis.do").read_bytes(), before)

            applied_target = root / "applied-target"
            applied = migrate_project(source, applied_target, apply=True)
            self.assertTrue(applied["source_hashes_unchanged"])
            self.assertTrue((applied_target / "dofiles/03_analysis/legacy/analysis.do").exists())
            self.assertFalse((applied_target / "legacy-materials/data/raw.dta").exists())
            self.assertFalse((applied_target / "legacy-materials/AGENTS.md").exists())
            self.assertFalse((applied_target / "legacy-materials/docs/old_prompt.md").exists())
            self.assertFalse((applied_target / "legacy-materials/drafts/table1.csv").exists())
            self.assertFalse(
                (applied_target / "legacy-materials/paper_rewriting_output/paper_spine_config.json").exists()
            )
            self.assertEqual(applied["deduplicated_count"], 1)
            self.assertEqual(len(applied["duplicates"]), 1)
            self.assertEqual(applied["duplicates"][0]["source"], "docs/变量映射副本.csv")
            self.assertEqual(applied["duplicates"][0]["canonical_source"], "docs/变量映射.csv")
            self.assertEqual((source / "analysis.do").read_bytes(), before)

    def test_migration_rejects_symlinked_source_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "legacy"
            source.mkdir()
            outside = root / "outside.md"
            outside.write_text("private source", encoding="utf-8")
            (source / "README.md").symlink_to(outside)

            report = migrate_project(source, root / "target")

            self.assertEqual(report["eligible_count"], 0)
            self.assertEqual(report["excluded"]["symlink"], 1)

    def test_eval_rejects_fixture_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "outside.md").write_text("private fixture", encoding="utf-8")
            manifest_root = root / "evals"
            manifest_root.mkdir()
            manifest = manifest_root / "pilot.toml"
            manifest.write_text(
                'models = ["sol", "terra"]\n'
                'workflows = ["old", "new"]\n'
                '[[task]]\n'
                'task_id = "escape"\n'
                'fixture = "../outside.md"\n',
                encoding="utf-8",
            )

            report, _matrix = build_eval_matrix(manifest)

            self.assertFalse(report.ok)
            self.assertIn("eval_fixture_scope", {issue.code for issue in report.errors})

    def test_eval_rejects_unsafe_model_identifier(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "fixture.md").write_text("fixture", encoding="utf-8")
            manifest = root / "pilot.toml"
            manifest.write_text(
                'models = ["../escape", "terra"]\n'
                'workflows = ["old", "new"]\n'
                '[[task]]\n'
                'task_id = "safe"\n'
                'fixture = "fixture.md"\n',
                encoding="utf-8",
            )

            report, _matrix = build_eval_matrix(manifest)

            self.assertFalse(report.ok)
            self.assertIn("eval_model", {issue.code for issue in report.errors})

    def test_eval_matrix_is_paired_across_models_and_workflows(self) -> None:
        manifest = Path(__file__).resolve().parents[1] / "evals/pilot.toml"
        report, matrix = build_eval_matrix(manifest)
        self.assertTrue(report.ok, report.to_dict())
        self.assertEqual(matrix["case_count"], 32)
        self.assertFalse(matrix["external_model_calls"])


if __name__ == "__main__":
    unittest.main()
