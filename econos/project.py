from __future__ import annotations

import shutil
from pathlib import Path


REQUIRED_EMPTY_FILES = (
    "artifacts/writing/claims.jsonl",
    "artifacts/writing/citations.jsonl",
    "artifacts/writing/references.bib",
    "artifacts/writing/review-findings.jsonl",
)

REQUIRED_DIRECTORIES = (
    "logs",
    "output/formal",
    "output/exploratory",
    "output/tables",
    "handoff",
    "artifacts/system/route-history",
    "artifacts/theory",
    "legacy-materials",
    "data/raw",
    "data/derived",
    "dofiles/01_clean",
    "dofiles/02_construct",
    "dofiles/03_analysis",
    "dofiles/04_output",
    "dofiles/_utils",
    "explorations",
)


def template_root() -> Path:
    return Path(__file__).resolve().parent / "templates" / "project"


def init_project(target: Path) -> list[Path]:
    target = target.resolve()
    if target.exists() and any(target.iterdir()):
        raise FileExistsError(f"target is not empty: {target}")

    target.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []
    source = template_root()
    if not source.is_dir():
        raise FileNotFoundError(f"packaged project template is missing: {source}")

    for item in sorted(source.rglob("*")):
        relative = item.relative_to(source)
        destination = target / relative
        if item.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, destination)
            created.append(destination)

    for required_directory in REQUIRED_DIRECTORIES:
        (target / required_directory).mkdir(parents=True, exist_ok=True)
    for required_file in REQUIRED_EMPTY_FILES:
        path = target / required_file
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.touch()
            created.append(path)

    return created
