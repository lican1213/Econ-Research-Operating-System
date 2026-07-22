from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from econos.stata import _formal_code_snapshot, _static_audit, find_stata, run_stata
from econos.common import Report, sha256_file
from econos.stata_syntax import referenced_dofiles


class StataAdapterTests(unittest.TestCase):
    def test_formal_code_snapshot_uses_content_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            master = project / "dofiles/00_master.do"
            master.parent.mkdir(parents=True)
            master.write_text("version 17\n", encoding="utf-8")

            snapshot = _formal_code_snapshot(project, master, [])

            self.assertEqual(
                snapshot["dofiles/00_master.do"],
                (master.stat().st_size, sha256_file(master)),
            )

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

    def test_static_audit_does_not_treat_division_as_an_absolute_path(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            dofile = Path(directory) / "analysis.do"
            dofile.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/test.log", replace text\n'
                "local p = 2 * ttail(e(df_r), abs(_b[x] / _se[x]))\n",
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

    def test_static_audit_blocks_continued_raw_data_write(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            dofile = Path(directory) / "analysis.do"
            dofile.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/test.log", replace text\n'
                "save ///\n"
                '    "data/raw/changed.dta", replace\n',
                encoding="utf-8",
            )
            report = Report()

            _static_audit(dofile, report)

            self.assertIn("raw_data_write", {issue.code for issue in report.errors})

    def test_static_audit_blocks_prefixed_and_abbreviated_raw_data_write(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            dofile = Path(directory) / "analysis.do"
            dofile.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/test.log", replace text\n'
                "quietly: sa ///\n"
                '    "data/raw/changed.dta", replace\n',
                encoding="utf-8",
            )
            report = Report()

            _static_audit(dofile, report)

            self.assertIn("raw_data_write", {issue.code for issue in report.errors})

    def test_static_audit_blocks_no_space_prefixed_raw_data_write(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            dofile = Path(directory) / "analysis.do"
            dofile.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/test.log", replace text\n'
                'capture:save "data/raw/changed.dta", replace\n',
                encoding="utf-8",
            )
            report = Report()

            _static_audit(dofile, report)

            self.assertIn("raw_data_write", {issue.code for issue in report.errors})

    def test_static_audit_blocks_raw_data_write_through_saving_option(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            for name, command in (
                (
                    "direct",
                    'statsby _b, saving("data/raw/estimates.dta", replace): regress y x',
                ),
                (
                    "dot-relative",
                    'statsby _b, saving("./data/raw/estimates.dta", replace): regress y x',
                ),
                ("saveold", 'capture:saveold "./data/raw/changed.dta", replace'),
                ("outfile", 'outfile using "data/raw/changed.raw", replace'),
            ):
                with self.subTest(name=name):
                    dofile = Path(directory) / f"raw-{name}.do"
                    dofile.write_text(
                        "version 17\nset more off\nset varabbrev off\n"
                        'log using "logs/test.log", replace text\n'
                        f"{command}\n",
                        encoding="utf-8",
                    )
                    report = Report()

                    _static_audit(dofile, report)

                    self.assertIn("raw_data_write", {issue.code for issue in report.errors})

    def test_static_audit_blocks_short_raw_writer_abbreviations(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            dofile = Path(directory) / "analysis.do"
            dofile.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/test.log", replace text\n'
                'sav "data/raw/changed.dta", replace\n',
                encoding="utf-8",
            )
            report = Report()

            _static_audit(dofile, report)

            self.assertIn("raw_data_write", {issue.code for issue in report.errors})

    def test_static_audit_blocks_semicolon_delimiter(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            dofile = Path(directory) / "analysis.do"
            dofile.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/test.log", replace text\n'
                '#delimit ;\n'
                'display "ok"; sh echo bypass;\n',
                encoding="utf-8",
            )
            report = Report()

            _static_audit(dofile, report)

            self.assertIn("stata_delimiter", {issue.code for issue in report.errors})

    def test_static_audit_blocks_external_and_parent_write_paths(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            for name, command in (
                ("absolute", 'save "/Volumes/research/raw.dta", replace'),
                ("unquoted_absolute", "save /etc/research/raw.dta, replace"),
                ("parent", 'export delimited using "../raw.csv", replace'),
            ):
                with self.subTest(name=name):
                    dofile = Path(directory) / f"{name}.do"
                    dofile.write_text(
                        "version 17\nset more off\nset varabbrev off\n"
                        'log using "logs/test.log", replace text\n'
                        f"{command}\n",
                        encoding="utf-8",
                    )
                    report = Report()

                    _static_audit(dofile, report)

                    self.assertIn("external_write_path", {issue.code for issue in report.errors})

    def test_static_audit_blocks_external_saving_option_paths(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            for name, command in (
                ("absolute", 'statsby _b, saving("/tmp/estimates.dta", replace): regress y x'),
                ("parent", 'statsby _b, saving("../estimates.dta", replace): regress y x'),
                (
                    "embedded-parent",
                    'statsby _b, saving("output/../../estimates.dta", replace): regress y x',
                ),
                (
                    "windows-parent",
                    'statsby _b, saving("output\\..\\..\\estimates.dta", replace): regress y x',
                ),
                (
                    "windows-unc",
                    'statsby _b, saving("\\\\server\\share\\estimates.dta", replace): regress y x',
                ),
            ):
                with self.subTest(name=name):
                    dofile = Path(directory) / f"saving-{name}.do"
                    dofile.write_text(
                        "version 17\nset more off\nset varabbrev off\n"
                        'log using "logs/test.log", replace text\n'
                        f"{command}\n",
                        encoding="utf-8",
                    )
                    report = Report()

                    _static_audit(dofile, report)

                    self.assertIn("external_write_path", {issue.code for issue in report.errors})

    def test_static_audit_blocks_working_directory_changes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            dofile = Path(directory) / "analysis.do"
            dofile.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/test.log", replace text\n'
                'quietly: cd "/Volumes/research"\n',
                encoding="utf-8",
            )
            report = Report()

            _static_audit(dofile, report)

            self.assertIn("stata_working_directory", {issue.code for issue in report.errors})

    def test_static_audit_ignores_commented_raw_data_writes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            dofile = Path(directory) / "analysis.do"
            dofile.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/test.log", replace text\n'
                '* save "data/raw/star-comment.dta", replace\n'
                '/* save "data/raw/block-comment.dta", replace */\n',
                encoding="utf-8",
            )
            report = Report()

            _static_audit(dofile, report)

            self.assertTrue(report.ok, report.to_dict())

    def test_dofile_parser_accepts_unquoted_commands_and_ignores_comments(self) -> None:
        text = (
            '* do "dofiles/commented.do"\n'
            '/* run "dofiles/block-commented.do" */\n'
            'display "dofiles/not-a-command.do"\n'
            'local stages "dofiles/01_clean/from-list.do" "dofiles/02_construct/from-list.do"\n'
            "do dofiles/03_analysis/unquoted.do\n"
            'quietly: run "dofiles/04_output/quoted.do"\n'
            "include dofiles/04_output/included\n"
        )

        self.assertEqual(
            referenced_dofiles(text),
            [
                "dofiles/01_clean/from-list.do",
                "dofiles/02_construct/from-list.do",
                "dofiles/03_analysis/unquoted.do",
                "dofiles/04_output/quoted.do",
                "dofiles/04_output/included.do",
            ],
        )

    def test_dofile_parser_accepts_no_space_prefixed_do(self) -> None:
        self.assertEqual(
            referenced_dofiles('quietly:do "dofiles/03_analysis/no-space.do"\n'),
            ["dofiles/03_analysis/no-space.do"],
        )

    def test_dofile_parser_accepts_include_abbreviations(self) -> None:
        for command in ("inc", "incl", "inclu", "includ", "include"):
            with self.subTest(command=command):
                self.assertEqual(
                    referenced_dofiles(f'{command} "dofiles/03_analysis/included.do"\n'),
                    ["dofiles/03_analysis/included.do"],
                )

    def test_dofile_parser_ignores_unused_dofile_string_macro(self) -> None:
        self.assertEqual(
            referenced_dofiles('local documentation "examples/not-executed.do"\ndisplay "ok"\n'),
            [],
        )

    def test_dofile_parser_resolves_static_macro_stage_loop(self) -> None:
        text = (
            'local stages "dofiles/01_clean/clean.do" "dofiles/03_analysis/base.do"\n'
            "foreach stage of local stages {\n"
            "    quietly: ru \"`stage'\"\n"
            "}\n"
        )

        self.assertEqual(
            referenced_dofiles(text),
            ["dofiles/01_clean/clean.do", "dofiles/03_analysis/base.do"],
        )

    def test_dofile_parser_keeps_unresolved_macro_reference_for_hard_error(self) -> None:
        self.assertEqual(referenced_dofiles('do "$UNTRUSTED_STAGE"\n'), ["$UNTRUSTED_STAGE.do"])

    def test_pipeline_audits_unquoted_referenced_stage_before_execution(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            master = project / "dofiles/00_master.do"
            stage = project / "dofiles/03_analysis/01_baseline.do"
            stage.parent.mkdir(parents=True)
            (project / "logs").mkdir()
            master.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/master.log", replace text\n'
                "do dofiles/03_analysis/01_baseline.do\nlog close\n",
                encoding="utf-8",
            )
            stage.write_text(
                "version 17\nset more off\n"
                'log using "logs/stage.log", replace text\nlog close\n',
                encoding="utf-8",
            )

            report = run_stata(project, Path("dofiles/00_master.do"), binary="/not/reached")

            self.assertIn("stata_set_varabbrev_off", {issue.code for issue in report.errors})
            self.assertEqual(report.metadata["audited_stage_dofiles"], [str(stage.resolve())])

    def test_pipeline_audits_abbreviated_run_before_execution(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            master = project / "dofiles/00_master.do"
            stage = project / "dofiles/03_analysis/01_baseline.do"
            stage.parent.mkdir(parents=True)
            (project / "logs").mkdir()
            master.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/master.log", replace text\n'
                "ru dofiles/03_analysis/01_baseline.do\nlog close\n",
                encoding="utf-8",
            )
            stage.write_text(
                "version 17\nset more off\n"
                'log using "logs/stage.log", replace text\nlog close\n',
                encoding="utf-8",
            )

            report = run_stata(project, Path("dofiles/00_master.do"), binary="/not/reached")

            self.assertIn("stata_set_varabbrev_off", {issue.code for issue in report.errors})
            self.assertEqual(report.metadata["audited_stage_dofiles"], [str(stage.resolve())])

    def test_pipeline_rejects_unresolved_dynamic_stage(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            master = project / "dofiles/00_master.do"
            master.parent.mkdir(parents=True)
            (project / "logs").mkdir()
            master.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/master.log", replace text\n'
                'do "$UNTRUSTED_STAGE"\nlog close\n',
                encoding="utf-8",
            )

            report = run_stata(project, Path("dofiles/00_master.do"), binary="/not/reached")

            self.assertIn("dynamic_stage_dofile", {issue.code for issue in report.errors})

    def test_pipeline_rejects_missing_literal_stage_before_execution(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            master = project / "dofiles/00_master.do"
            master.parent.mkdir(parents=True)
            (project / "logs").mkdir()
            master.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/master.log", replace text\n'
                'do "dofiles/03_analysis/not_created.do"\nlog close\n',
                encoding="utf-8",
            )

            report = run_stata(project, Path("dofiles/00_master.do"), binary="/not/reached")

            self.assertIn("missing_stage_dofile", {issue.code for issue in report.errors})

    def test_runtime_rejects_formal_code_modified_by_executor(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            (project / "dofiles").mkdir(parents=True)
            (project / "logs").mkdir()
            master = project / "dofiles/00_master.do"
            master.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/master.log", replace text\nlog close\n',
                encoding="utf-8",
            )
            binary = root / "stata-mp"
            binary.write_text(
                "#!/bin/sh\nprintf changed >> dofiles/00_master.do\n"
                "printf 'completed\\n' > logs/runtime.log\n",
                encoding="utf-8",
            )
            binary.chmod(0o755)

            report = run_stata(project, Path("dofiles/00_master.do"), binary=str(binary))

            self.assertIn("formal_code_changed", {issue.code for issue in report.errors})
            self.assertFalse(report.metadata["formal_code_unchanged"])

    def test_runtime_rejects_research_contract_modified_by_executor(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            (project / "dofiles").mkdir(parents=True)
            (project / "logs").mkdir()
            (project / "research.toml").write_text("[data]\nexternal_roots = []\n", encoding="utf-8")
            master = project / "dofiles/00_master.do"
            master.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/master.log", replace text\nlog close\n',
                encoding="utf-8",
            )
            binary = root / "stata-mp"
            binary.write_text(
                "#!/bin/sh\nprintf changed >> research.toml\n"
                "printf 'completed\\n' > logs/runtime.log\n",
                encoding="utf-8",
            )
            binary.chmod(0o755)

            report = run_stata(project, Path("dofiles/00_master.do"), binary=str(binary))

            self.assertIn("research_contract_changed", {issue.code for issue in report.errors})
            self.assertFalse(report.metadata["research_contracts_unchanged"])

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

    def test_static_audit_blocks_python_runtime_commands_not_just_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            dofile = Path(directory) / "analysis.do"
            dofile.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/test.log", replace text\n'
                "python query\n",
                encoding="utf-8",
            )
            report = Report()

            _static_audit(dofile, report)

            self.assertIn("stata_external_command", {issue.code for issue in report.errors})

    def test_static_audit_blocks_colon_prefixed_external_runtime(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            dofile = Path(directory) / "analysis.do"
            dofile.write_text(
                "version 17\nset more off\nset varabbrev off\n"
                'log using "logs/test.log", replace text\n'
                "qui: shell untrusted-command\n",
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
