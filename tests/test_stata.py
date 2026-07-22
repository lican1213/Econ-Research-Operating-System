from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from econos.stata import _static_audit, find_stata, run_stata
from econos.common import Report


class StataAdapterTests(unittest.TestCase):
    def test_static_audit_accepts_reproducible_dofile(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            dofile = Path(directory) / "analysis.do"
            dofile.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/test.log", replace text\nlog close\n',
                encoding="utf-8",
            )
            report = Report()
            _static_audit(dofile, report)
            self.assertTrue(report.ok, report.to_dict())

    def test_static_audit_blocks_raw_data_write(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            dofile = Path(directory) / "analysis.do"
            dofile.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/test.log", replace text\nsave "data/raw/changed.dta", replace\n',
                encoding="utf-8",
            )
            report = Report()
            _static_audit(dofile, report)
            self.assertIn("raw_data_write", {issue.code for issue in report.errors})

    def test_static_audit_blocks_other_raw_data_writers(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            dofile = Path(directory) / "analysis.do"
            dofile.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/test.log", replace text\n'
                'export delimited using "data/raw/changed.csv", replace\n',
                encoding="utf-8",
            )
            report = Report()
            _static_audit(dofile, report)
            self.assertIn("raw_data_write", {issue.code for issue in report.errors})

    def test_static_audit_blocks_external_runtime_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            dofile = Path(directory) / "analysis.do"
            dofile.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/test.log", replace text\n'
                'shell python3 untrusted.py\n',
                encoding="utf-8",
            )
            report = Report()

            _static_audit(dofile, report)

            self.assertIn("stata_external_command", {issue.code for issue in report.errors})

    def test_static_audit_allows_reviewed_external_runtime_opt_in(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            dofile = Path(directory) / "analysis.do"
            dofile.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/test.log", replace text\n'
                'shell python3 reviewed.py\n',
                encoding="utf-8",
            )
            report = Report()

            _static_audit(dofile, report, allow_external_commands=True)

            self.assertTrue(report.ok, report.to_dict())

    def test_pipeline_audits_referenced_stage_before_execution(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            master = project / "dofiles/00_master.do"
            stage = project / "dofiles/03_analysis/01_baseline.do"
            stage.parent.mkdir(parents=True)
            (project / "logs").mkdir()
            master.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/master.log", replace text\n'
                'do "dofiles/03_analysis/01_baseline.do"\nlog close\n',
                encoding="utf-8",
            )
            stage.write_text(
                "version 17\nset more off\n"
                'log using "logs/stage.log", replace text\nlog close\n',
                encoding="utf-8",
            )
            report = run_stata(project, Path("dofiles/00_master.do"), binary="/not/reached")
            self.assertFalse(report.ok)
            self.assertIn("stata_set_varabbrev_off", {issue.code for issue in report.errors})
            self.assertEqual(report.metadata["audited_stage_dofiles"], [str(stage.resolve())])

    def test_runtime_deduplicates_and_preserves_external_data_roots(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            external = root / "external"
            nested = external / "nested"
            (project / "dofiles").mkdir(parents=True)
            (project / "logs").mkdir()
            nested.mkdir(parents=True)
            (external / "input.dta").write_bytes(b"unchanged")
            (project / "research.toml").write_text(
                "[data]\n"
                f'external_roots = ["{external}", "{nested}"]\n'
                "[migration]\n"
                f'external_data_roots = ["{nested}"]\n',
                encoding="utf-8",
            )
            dofile = project / "dofiles/00_master.do"
            dofile.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/master.log", replace text\nlog close\n',
                encoding="utf-8",
            )
            binary = root / "stata-mp"
            binary.write_text(
                "#!/bin/sh\nprintf 'completed\\n' > logs/runtime.log\n",
                encoding="utf-8",
            )
            binary.chmod(0o755)

            report = run_stata(project, Path("dofiles/00_master.do"), binary=str(binary))

            self.assertTrue(report.ok, report.to_dict())
            self.assertEqual(report.metadata["external_data_roots"], [str(external.resolve())])
            self.assertTrue(report.metadata["external_data_unchanged"])

    def test_runtime_blocks_external_data_modification(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            external = root / "external"
            (project / "dofiles").mkdir(parents=True)
            (project / "logs").mkdir()
            external.mkdir()
            external_input = external / "input.dta"
            external_input.write_bytes(b"before")
            (project / "research.toml").write_text(
                f'[data]\nexternal_roots = ["{external}"]\n',
                encoding="utf-8",
            )
            dofile = project / "dofiles/00_master.do"
            dofile.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/master.log", replace text\nlog close\n',
                encoding="utf-8",
            )
            binary = root / "stata-mp"
            binary.write_text(
                "#!/bin/sh\nprintf changed >> "
                f'"{external_input}"\n'
                "printf 'completed\\n' > logs/runtime.log\n",
                encoding="utf-8",
            )
            binary.chmod(0o755)

            report = run_stata(project, Path("dofiles/00_master.do"), binary=str(binary))

            self.assertFalse(report.ok)
            self.assertIn("external_data_changed", {issue.code for issue in report.errors})
            self.assertFalse(report.metadata["external_data_unchanged"])
            self.assertEqual(
                report.metadata["external_data_changes"],
                {str(external.resolve()): ["input.dta"]},
            )

    def test_runtime_rechecks_external_data_after_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            external = root / "external"
            (project / "dofiles").mkdir(parents=True)
            (project / "logs").mkdir()
            external.mkdir()
            external_input = external / "input.dta"
            external_input.write_bytes(b"before")
            (project / "research.toml").write_text(
                f'[data]\nexternal_roots = ["{external}"]\n',
                encoding="utf-8",
            )
            dofile = project / "dofiles/00_master.do"
            dofile.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/master.log", replace text\nlog close\n',
                encoding="utf-8",
            )
            binary = root / "stata-mp"
            binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            binary.chmod(0o755)

            def timeout_after_write(*_: object, **__: object) -> object:
                external_input.write_bytes(b"changed")
                raise __import__("subprocess").TimeoutExpired("stata", 1)

            with patch("econos.stata.subprocess.run", side_effect=timeout_after_write):
                report = run_stata(project, Path("dofiles/00_master.do"), binary=str(binary))

            codes = {issue.code for issue in report.errors}
            self.assertIn("stata_timeout", codes)
            self.assertIn("external_data_changed", codes)
            self.assertFalse(report.metadata["external_data_unchanged"])

    def test_explicit_binary_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "stata-mp"
            binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            binary.chmod(0o755)
            self.assertEqual(find_stata(str(binary)), str(binary))


if __name__ == "__main__":
    unittest.main()
