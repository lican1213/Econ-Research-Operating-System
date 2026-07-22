from __future__ import annotations

import csv
from pathlib import Path

from econos.project import init_project
from econos.provenance import seal_results_manifest


def initialized_project(root: Path) -> Path:
    project = root / "paper"
    init_project(project)
    return project


def complete_research_contract(project: Path, causal: bool = False) -> None:
    research_path = project / "research.toml"
    text = research_path.read_text(encoding="utf-8")
    replacements = {
        'title = ""': 'title = "Fixture paper"',
        'target_venue = ""': 'target_venue = "Fixture journal"',
        'question = ""': 'question = "Does x affect y?"',
        'contribution = ""': 'contribution = "A bounded empirical contribution"',
        'theory_support = ""': 'theory_support = "verified literature"',
        'estimand = ""': 'estimand = "ATE"',
        'treatment = ""': 'treatment = "x"',
        'outcome = ""': 'outcome = "y"',
        'unit = ""': 'unit = "firm-year"',
        'period = ""': 'period = "2010-2020"',
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    research_path.write_text(text, encoding="utf-8")

    card_path = project / "artifacts/research/identification-card.toml"
    card = card_path.read_text(encoding="utf-8")
    replacements = {
        'status = "draft"': 'status = "ready"',
        'design = ""': 'design = "firm fixed effects"',
        'estimand = ""': 'estimand = "ATE"',
        'treatment = ""': 'treatment = "x"',
        'outcome = ""': 'outcome = "y"',
        'comparison = ""': 'comparison = "within firm"',
        'estimator = ""': 'estimator = "FE"',
        'vcov = ""': 'vcov = "cluster firm"',
        "causal_language_allowed = false": f"causal_language_allowed = {'true' if causal else 'false'}",
        "assumptions = []": 'assumptions = ["conditional parallel counterfactual"]' if causal else "assumptions = []",
    }
    for old, new in replacements.items():
        card = card.replace(old, new)
    card_path.write_text(card, encoding="utf-8")

    readiness_path = project / "artifacts/research/data-readiness.toml"
    readiness = readiness_path.read_text(encoding="utf-8")
    replacements = {
        'status = "draft"': 'status = "ready"',
        "sources = []": 'sources = ["fixture source"]',
        "access_confirmed = false": "access_confirmed = true",
        'unit_of_observation = ""': 'unit_of_observation = "firm-year"',
        'sample_period = ""': 'sample_period = "2010-2020"',
        'variable_dictionary = ""': 'variable_dictionary = "fixture dictionary"',
        'sample_construction = ""': 'sample_construction = "documented fixture sample"',
        'missing_value_policy = ""': 'missing_value_policy = "documented complete-case rule"',
        'outlier_policy = ""': 'outlier_policy = "documented winsorization rule"',
        'data_version = ""': 'data_version = "fixture-v1"',
        'data_fingerprint = ""': 'data_fingerprint = "sha256:test-data"',
    }
    for old, new in replacements.items():
        readiness = readiness.replace(old, new)
    readiness_path.write_text(readiness, encoding="utf-8")


def add_formal_result(
    project: Path,
    *,
    p_value: float = 0.04,
    sealed: bool = True,
) -> None:
    do_path = project / "dofiles/03_analysis/01_baseline.do"
    log_path = project / "logs/01_baseline.log"
    do_path.write_text("* deterministic test fixture\n", encoding="utf-8")
    log_path.write_text("fixture log\n", encoding="utf-8")
    results_path = project / "artifacts/empirical/results.csv"
    with results_path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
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
                str(p_value),
                "0.027",
                "0.223",
                "1200",
                "A one-unit increase in x is associated with 0.125 units higher y",
                "outcome units per x unit",
                "",
                "dofiles/03_analysis/01_baseline.do",
                "logs/01_baseline.log",
                "sha256:test-data",
                "formal",
            ]
        )

    profile_path = project / "tables/table-profile.toml"
    profile = profile_path.read_text(encoding="utf-8")
    profile = profile.replace('coefficient_terms = ["treatment"]', 'coefficient_terms = ["x"]')
    profile = profile.replace('treatment = "Core explanatory variable"', 'x = "Core explanatory variable"')
    profile_path.write_text(profile, encoding="utf-8")

    if sealed:
        binary = project / ".fixture-stata"
        binary.write_text("fixture Stata binary\n", encoding="utf-8")
        seal_results_manifest(
            project,
            entry_dofile=project / "dofiles/00_master.do",
            audited_dofiles=[do_path],
            fresh_logs=[log_path],
            stata_binary=binary,
            command_arguments=["-b", "do", "dofiles/00_master.do"],
            allow_external_commands=False,
            ledger_rewritten_during_run=True,
            raw_data_unchanged=True,
            external_data_unchanged=True,
            formal_code_unchanged=True,
            research_contracts_unchanged=True,
        )
