from __future__ import annotations

import json
import shutil
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .common import sha256_file, write_json
from .project import init_project


RAW_EXTENSIONS = {
    ".dta",
    ".sav",
    ".sas7bdat",
    ".parquet",
    ".feather",
    ".arrow",
    ".xlsx",
    ".xls",
    ".db",
    ".sqlite",
    ".zip",
    ".7z",
    ".rar",
}

EXCLUDED_DIRS = {
    ".git",
    ".claude",
    ".codex",
    "node_modules",
    "__pycache__",
    "data",
    "raw",
    "raw_data",
    "output",
    "outputs",
    "logs",
    "tmp",
    "cache",
}

MAPPING_KEYWORDS = {
    "字典",
    "变量",
    "映射",
    "口径",
    "claim",
    "citation",
    "dictionary",
    "mapping",
    "variable",
}

ROOT_MD_NAMES = {"readme.md", "data_manifest.md", "replication_targets.md"}
ESSENTIAL_MD_KEYWORDS = {
    "数据字典",
    "变量字典",
    "变量映射",
    "数据映射",
    "研究框架",
    "识别卡",
    "data_dictionary",
    "variable_mapping",
    "research_frame",
    "identification_card",
}
ESSENTIAL_STRUCTURED_KEYWORDS = {
    "paper_spine",
    "table_profile",
    "data_manifest",
    "research_frame",
    "identification",
    "claim",
    "citation",
    "dictionary",
    "mapping",
    "变量",
    "字典",
    "映射",
}

EXPLORATORY_KEYWORDS = {"探索", "敏感性", "spec", "search", "explor", "trial", "尝试"}
GENERATED_CONTEXT_DIRS = {"drafts", "paper_rewriting_output"}


@dataclass(frozen=True)
class MigrationItem:
    source: Path
    destination: Path
    category: str
    size: int
    sha256: str

    def as_dict(self, source_root: Path, target_root: Path) -> dict[str, Any]:
        return {
            "source": str(self.source.relative_to(source_root)),
            "destination": str(self.destination.relative_to(target_root)),
            "category": self.category,
            "size": self.size,
            "sha256": self.sha256,
        }


@dataclass(frozen=True)
class MigrationDuplicate:
    source: Path
    canonical_source: Path
    size: int
    sha256: str

    def as_dict(self, source_root: Path) -> dict[str, Any]:
        return {
            "source": str(self.source.relative_to(source_root)),
            "canonical_source": str(self.canonical_source.relative_to(source_root)),
            "size": self.size,
            "sha256": self.sha256,
        }


def _deduplicate_items(
    items: list[MigrationItem],
    source_root: Path,
) -> tuple[list[MigrationItem], list[MigrationDuplicate]]:
    ranked = sorted(
        items,
        key=lambda item: (
            len(item.source.relative_to(source_root).parts),
            str(item.source.relative_to(source_root)),
        ),
    )
    canonical_by_hash: dict[str, MigrationItem] = {}
    kept: list[MigrationItem] = []
    duplicates: list[MigrationDuplicate] = []
    for item in ranked:
        canonical = canonical_by_hash.get(item.sha256)
        if canonical is None:
            canonical_by_hash[item.sha256] = item
            kept.append(item)
            continue
        duplicates.append(
            MigrationDuplicate(
                source=item.source,
                canonical_source=canonical.source,
                size=item.size,
                sha256=item.sha256,
            )
        )
    kept.sort(key=lambda item: str(item.source.relative_to(source_root)))
    duplicates.sort(key=lambda item: str(item.source.relative_to(source_root)))
    return kept, duplicates


def _is_excluded_path(relative: Path) -> bool:
    if relative.name.startswith("._") or relative.name in {"AGENTS.md", "CLAUDE.md"}:
        return True
    return any(part.lower() in EXCLUDED_DIRS or part.startswith(".") for part in relative.parts[:-1])


def _eligible(relative: Path, size: int) -> tuple[bool, str]:
    if _is_excluded_path(relative):
        return False, "excluded_path"
    suffix = relative.suffix.lower()
    if suffix in RAW_EXTENSIONS:
        return False, "raw_or_binary_data"
    if size > 5 * 1024 * 1024:
        return False, "over_size_limit"
    if suffix == ".do":
        return True, "stata_do"
    if any(part.lower() in GENERATED_CONTEXT_DIRS for part in relative.parts[:-1]):
        return False, "generated_context_tree"
    name = relative.name.lower()
    if suffix == ".md":
        root_document = len(relative.parts) == 1 and name in ROOT_MD_NAMES
        if root_document or any(keyword in name for keyword in ESSENTIAL_MD_KEYWORDS):
            return True, "project_material"
        return False, "nonessential_legacy_context"
    if suffix in {".toml", ".json"}:
        if name.endswith(".artifact.json") or any(
            token in name for token in ("hard_gate", "review_", "audit_report", "stdout")
        ):
            return False, "generated_or_review_artifact"
        if any(keyword in name for keyword in ESSENTIAL_STRUCTURED_KEYWORDS):
            return True, "project_material"
        return False, "nonessential_legacy_context"
    if suffix == ".csv" and any(keyword in relative.name.lower() for keyword in MAPPING_KEYWORDS):
        return True, "mapping_csv"
    return False, "unsupported_or_manuscript"


def _destination(relative: Path, target: Path, category: str) -> Path:
    if category == "stata_do":
        lowered = str(relative).lower()
        if any(keyword in lowered for keyword in EXPLORATORY_KEYWORDS):
            return target / "explorations" / "legacy" / relative
        if any(keyword in lowered for keyword in ("clean", "清洗")):
            stage = "01_clean"
        elif any(keyword in lowered for keyword in ("construct", "生成", "构造")):
            stage = "02_construct"
        elif any(keyword in lowered for keyword in ("output", "table", "figure", "输出", "表格", "制表")):
            stage = "04_output"
        else:
            stage = "03_analysis"
        return target / "dofiles" / stage / "legacy" / relative
    return target / "legacy-materials" / relative


def inventory_migration(
    source: Path,
    target: Path,
) -> tuple[list[MigrationItem], Counter[str], list[str], list[MigrationDuplicate]]:
    source = source.resolve()
    target = target.resolve()
    if not source.is_dir():
        raise FileNotFoundError(f"source project does not exist: {source}")
    try:
        target.relative_to(source)
    except ValueError:
        pass
    else:
        raise ValueError("target cannot be inside the source project")

    items: list[MigrationItem] = []
    excluded: Counter[str] = Counter()
    data_roots: set[str] = set()
    for path in sorted(source.rglob("*")):
        if path.is_symlink():
            excluded["symlink"] += 1
            continue
        if path.is_dir():
            if path.name.lower() in {"data", "raw", "raw_data"}:
                data_roots.add(str(path))
            continue
        if not path.is_file():
            excluded["special_file"] += 1
            continue
        relative = path.relative_to(source)
        try:
            size = path.stat().st_size
        except OSError:
            excluded["unreadable"] += 1
            continue
        eligible, category = _eligible(relative, size)
        if not eligible:
            excluded[category] += 1
            continue
        digest = sha256_file(path)
        items.append(
            MigrationItem(
                source=path,
                destination=_destination(relative, target, category),
                category=category,
                size=size,
                sha256=digest,
            )
        )
    items, duplicates = _deduplicate_items(items, source)
    if duplicates:
        excluded["duplicate_content"] += len(duplicates)
    return items, excluded, sorted(data_roots), duplicates


def migrate_project(source: Path, target: Path, apply: bool = False) -> dict[str, Any]:
    source = source.resolve()
    target = target.resolve()
    if target.exists() and any(target.iterdir()):
        raise FileExistsError(f"target is not empty: {target}")
    items, excluded, data_roots, duplicates = inventory_migration(source, target)
    report: dict[str, Any] = {
        "format_version": 2,
        "mode": "apply" if apply else "dry-run",
        "source": str(source),
        "target": str(target),
        "source_write_policy": "read_only",
        "eligible_count": len(items),
        "eligible_bytes": sum(item.size for item in items),
        "deduplicated_count": len(duplicates),
        "excluded": dict(sorted(excluded.items())),
        "external_data_roots": data_roots,
        "files": [item.as_dict(source, target) for item in items],
        "duplicates": [item.as_dict(source) for item in duplicates],
    }
    if not apply:
        return report

    if target.exists() and not target.is_dir():
        raise FileExistsError(f"target is not a directory: {target}")
    init_project(target)
    for item in items:
        if item.source.is_symlink() or not item.source.resolve().is_relative_to(source):
            raise RuntimeError(f"source path escaped during migration: {item.source}")
        item.destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item.source, item.destination)

    checked_sources = [(item.source, item.sha256) for item in items]
    checked_sources.extend((item.source, item.sha256) for item in duplicates)
    changed_sources = [
        str(path)
        for path, digest in checked_sources
        if not path.exists() or sha256_file(path) != digest
    ]
    if changed_sources:
        raise RuntimeError(f"source files changed during migration: {changed_sources[:5]}")
    report["source_hashes_unchanged"] = True

    research_path = target / "research.toml"
    with research_path.open("a", encoding="utf-8") as handle:
        handle.write("\n[migration]\n")
        handle.write(f"source_project = {json.dumps(str(source), ensure_ascii=False)}\n")
        roots = ", ".join(json.dumps(root, ensure_ascii=False) for root in data_roots)
        handle.write(f"external_data_roots = [{roots}]\n")
        handle.write("raw_data_copied = false\n")

    report_path = target / "migration-report.json"
    write_json(report_path, report)
    report["report_path"] = str(report_path)
    return report
