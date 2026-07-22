from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from .common import Report, load_csv, load_jsonl, load_toml
from .provenance import verify_results_manifest


DEFAULT_STYLE: dict[str, Any] = {
    "stance": "confident_calibrated",
    "max_structure_markers_per_subsection": 3,
    "stacked_hedges": "block",
    "limitations": "concentrated",
    "repeated_connector_warning_threshold": 4,
    "structure_markers": [
        "首先",
        "其次",
        "再次",
        "最后",
        "第一",
        "第二",
        "第三",
        "其一",
        "其二",
        "其三",
        "一是",
        "二是",
        "三是",
        "一方面",
        "另一方面",
    ],
    "logic_connectors": ["因此", "然而", "同时", "此外"],
    "hedges": ["可能", "或许", "似乎", "也许", "大概", "一定程度上", "某种程度上", "不排除"],
}

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{W_NS}}}"
MAX_DOCX_ENTRIES = 2048
MAX_DOCX_TOTAL_UNCOMPRESSED = 50 * 1024 * 1024
MAX_DOCX_DOCUMENT_XML = 10 * 1024 * 1024
MAX_DOCX_STYLES_XML = 5 * 1024 * 1024
MAX_TEXT_MANUSCRIPT = 25 * 1024 * 1024

DIRECT_CLAIM_PATTERN = re.compile(
    r"(?:结果表明|结果显示|本文发现|研究发现|经验证据支持|"
    r"\bresults?\s+(?:show|indicate|demonstrate)\b|\bwe\s+find\b|\bevidence\s+supports?\b)",
    re.IGNORECASE,
)
DIRECT_EFFECT_PATTERN = re.compile(
    r"(?:显著|提高|提升|降低|促进|推动|抑制|增加|减少|增强|强化|减弱|削弱|缓解|加剧|"
    r"正相关|负相关|正向影响|负向影响|支持(?:了)?(?:研究)?假说|"
    r"\b(?:increases?|decreases?|promotes?|reduces?|improves?|boosts?|strengthens?|weakens?|mitigates?|exacerbates?)\b|"
    r"\b(?:positive|negative)\s+effect\b|"
    r"\bsupports?\s+(?:the\s+)?hypothesis\b)",
    re.IGNORECASE,
)
NULL_RESULT_PATTERN = re.compile(
    r"(?:未发现.{0,20}统计支持|未获.{0,20}统计支持|没有.{0,20}统计支持|无统计支持|未发现显著|不显著|"
    r"\bno\s+statistical\s+support\b|\bnot\s+statistically\s+significant\b|"
    r"\bstatistically\s+indistinguishable\s+from\s+zero\b)",
    re.IGNORECASE,
)
POSITIVE_EFFECT_PATTERN = re.compile(
    r"(?:提高|提升|促进|推动|增加|增强|强化|扩大|加剧|正相关|正向影响|显著(?:为|地)?正|呈显著正|"
    r"\b(?:increases?|promotes?|boosts?|strengthens?|exacerbates?)\b|\bpositive\s+(?:association|effect)\b)",
    re.IGNORECASE,
)
NEGATIVE_EFFECT_PATTERN = re.compile(
    r"(?:降低|抑制|减少|缩小|减弱|削弱|缓解|负相关|负向影响|显著(?:为|地)?负|呈显著负|"
    r"\b(?:decreases?|reduces?|weakens?|mitigates?|curbs?)\b|\bnegative\s+(?:association|effect)\b)",
    re.IGNORECASE,
)
SUGGESTIVE_PATTERN = re.compile(
    r"(?:结果提示|证据提示|初步证据|可能(?!性)|或许|似乎|也许|"
    r"\b(?:suggests?|suggestive|may|might|could)\b)",
    re.IGNORECASE,
)
EMPIRICAL_ASSERTION_PATTERN = re.compile(
    r"(?:结果表明|结果显示|本文发现|本研究发现|研究发现|经验证据(?:支持|表明|显示|揭示)|"
    r"未发现.{0,20}统计支持|未获.{0,20}统计支持|没有.{0,20}统计支持|无统计支持|未发现显著|不显著|"
    r"(?:系数|影响|效应|关系|相关性|结果).{0,12}显著|"
    r"显著(?:为|地)?(?:正|负|提高|提升|降低|促进|推动|抑制|增加|减少|增强|削弱)|呈显著(?:正|负)|"
    r"揭示(?:了)?.{0,12}机制|"
    r"正相关|负相关|正向影响|负向影响|支持(?:了)?(?:研究)?假说|"
    r"\bwe\s+find\b|\bour\s+results?\b|\bresults?\s+(?:show|indicate|demonstrate)\b|"
    r"\bevidence\s+supports?\b|\bstatistically\s+significant\b|"
    r"\b(?:positive|negative)\s+(?:association|effect)\b|\bno\s+statistical\s+support\b|"
    r"\bnot\s+statistically\s+significant\b)",
    re.IGNORECASE,
)
AUTHORIAL_FINDING_PATTERN = re.compile(
    r"(?:本文发现|本研究发现|我们的结果|\bwe\s+find\b|\bour\s+results?\b)",
    re.IGNORECASE,
)
STRONG_CAUSAL_PATTERN = re.compile(
    r"(?<!未)(?:导致|引致|造成|(?:显著)?(?:促进|推动|抑制|提高|提升|降低|改善|增强|强化|减弱|削弱|缓解|加剧)(?:了)?|"
    r"正向影响|负向影响|产生(?:了)?.{0,8}影响|发挥(?:了)?.{0,8}作用|"
    r"产生(?:了)?因果效应|具有因果效应|\bcauses?\b|\bleads?\s+to\b|"
    r"\bresults?\s+in\b|\bcausal\s+effects?\b|"
    r"\b(?:increases?|decreases?|promotes?|reduces?|improves?|boosts?|strengthens?|weakens?|mitigates?|exacerbates?|curbs?)\b|"
    r"\b(?:positive|negative)\s+effects?\b)",
    re.IGNORECASE,
)
FIXED_STRUCTURE_PREFIX = re.compile(
    r"^(?:第[一二三](?:产业|季度|阶段|时期|年度|年|月|日|天|次|届|版|章|节)|"
    r"最后(?:期限|通牒|阶段|时期|一天|一公里))"
)


@dataclass(frozen=True)
class Section:
    title: str
    text: str
    start_line: int


def _clean_markdown_lines(lines: list[str]) -> list[str]:
    cleaned: list[str] = []
    in_fence = False
    in_references = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            cleaned.append("")
            continue
        if in_fence:
            cleaned.append("")
            continue
        heading = re.match(r"^(#{1,6})\s+(.+?)\s*$", stripped)
        if heading:
            title = heading.group(2).strip().lower()
            in_references = title in {"参考文献", "references", "bibliography"}
            cleaned.append(line)
            continue
        if in_references or stripped.startswith(">") or stripped.startswith("|"):
            cleaned.append("")
            continue
        if re.match(r"^(注|资料来源|source|note)s?\s*[：:]", stripped, re.IGNORECASE):
            cleaned.append("")
            continue
        cleaned.append(line)
    return cleaned


def _sections_from_lines(lines: list[str]) -> list[Section]:
    headings: list[tuple[int, int, str]] = []
    for index, line in enumerate(lines):
        match = re.match(r"^\s*(#{1,6})\s+(.+?)\s*$", line)
        if match:
            headings.append((index, len(match.group(1)), match.group(2).strip()))

    boundaries = [item for item in headings if item[1] in {1, 2, 3}]
    if not boundaries:
        return [Section("Document", "\n".join(lines), 1)]

    sections: list[Section] = []
    if boundaries[0][0] > 0:
        preamble = "\n".join(lines[: boundaries[0][0]])
        if preamble.strip():
            sections.append(Section("Preamble", preamble, 1))
    for position, (index, _level, title) in enumerate(boundaries):
        end = boundaries[position + 1][0] if position + 1 < len(boundaries) else len(lines)
        sections.append(Section(title, "\n".join(lines[index + 1 : end]), index + 2))
    return sections


def _extract_markdown(path: Path) -> list[Section]:
    lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    return _sections_from_lines(_clean_markdown_lines(lines))


def _read_docx_part(archive: zipfile.ZipFile, name: str, maximum_size: int) -> bytes:
    try:
        info = archive.getinfo(name)
    except KeyError as exc:
        raise ValueError(f"DOCX is missing required part: {name}") from exc
    if info.file_size > maximum_size:
        raise ValueError(f"DOCX part exceeds the safe size limit: {name}")
    return archive.read(info)


def _read_optional_docx_part(
    archive: zipfile.ZipFile,
    name: str,
    maximum_size: int,
) -> bytes | None:
    try:
        info = archive.getinfo(name)
    except KeyError:
        return None
    if info.file_size > maximum_size:
        raise ValueError(f"DOCX part exceeds the safe size limit: {name}")
    return archive.read(info)


def _parse_docx_xml(content: bytes, name: str) -> ET.Element:
    lowered = content.lower()
    if b"<!doctype" in lowered or b"<!entity" in lowered:
        raise ValueError(f"DOCX XML declarations are not allowed: {name}")
    return ET.fromstring(content)


def _docx_style_map(archive: zipfile.ZipFile) -> tuple[dict[str, int], set[str]]:
    heading_levels: dict[str, int] = {}
    excluded: set[str] = set()
    content = _read_optional_docx_part(archive, "word/styles.xml", MAX_DOCX_STYLES_XML)
    if content is None:
        return heading_levels, excluded
    root = _parse_docx_xml(content, "word/styles.xml")
    for style in root.findall(f".//{W}style"):
        style_id = style.attrib.get(f"{W}styleId", "")
        name_node = style.find(f"{W}name")
        name = name_node.attrib.get(f"{W}val", "") if name_node is not None else ""
        normalized = f"{style_id} {name}".lower().replace(" ", "")
        match = re.search(r"(?:heading|标题)([123])", normalized)
        if match:
            heading_levels[style_id] = int(match.group(1))
        if any(token in normalized for token in ("caption", "题注", "quote", "引文", "bibliography", "参考文献")):
            excluded.add(style_id)
    return heading_levels, excluded


def _extract_docx(path: Path) -> list[Section]:
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_DOCX_ENTRIES:
            raise ValueError("DOCX contains too many archive entries")
        if sum(entry.file_size for entry in entries) > MAX_DOCX_TOTAL_UNCOMPRESSED:
            raise ValueError("DOCX exceeds the safe uncompressed size limit")
        root = _parse_docx_xml(
            _read_docx_part(archive, "word/document.xml", MAX_DOCX_DOCUMENT_XML),
            "word/document.xml",
        )
        heading_levels, excluded_styles = _docx_style_map(archive)
    body = root.find(f"{W}body")
    if body is None:
        return [Section("Document", "", 1)]

    paragraphs: list[tuple[str, int | None]] = []
    for child in body:
        if child.tag != f"{W}p":
            continue
        style_node = child.find(f"./{W}pPr/{W}pStyle")
        style_id = style_node.attrib.get(f"{W}val", "") if style_node is not None else ""
        if style_id in excluded_styles:
            continue
        text = "".join(node.text or "" for node in child.findall(f".//{W}t"))
        paragraphs.append((text, heading_levels.get(style_id)))

    sections: list[Section] = []
    current_title = "Document"
    current_lines: list[str] = []
    start_line = 1
    for index, (text, level) in enumerate(paragraphs, 1):
        if level in {1, 2, 3}:
            if current_lines or current_title != "Document":
                sections.append(Section(current_title, "\n".join(current_lines), start_line))
            current_title = text or f"Subsection {index}"
            current_lines = []
            start_line = index + 1
        else:
            current_lines.append(text)
    if current_lines or not sections:
        sections.append(Section(current_title, "\n".join(current_lines), start_line))
    return sections


def extract_sections(path: Path) -> list[Section]:
    suffix = path.suffix.lower()
    if suffix == ".docx":
        return _extract_docx(path)
    if suffix in {".md", ".markdown"}:
        return _extract_markdown(path)
    return [Section("Document", path.read_text(encoding="utf-8-sig", errors="replace"), 1)]


def _style_for(project: Path | None) -> dict[str, Any]:
    style = dict(DEFAULT_STYLE)
    if project is not None:
        path = project / "writing-style.toml"
        if path.exists():
            document = load_toml(path)
            if document.get("format_version") != 1:
                raise ValueError("writing-style.toml must use format_version=1")
            configured = document.get("style", {})
            if not isinstance(configured, dict):
                raise ValueError("writing-style.toml [style] must be a TOML table")
            style.update(configured)
    return style


def _marker_matches(text: str, markers: list[str]) -> list[tuple[str, int]]:
    alternatives = "|".join(re.escape(marker) for marker in sorted(markers, key=len, reverse=True))
    pattern = re.compile(
        rf"(?:^|[。！？!?；;\n])\s*(?P<marker>{alternatives})",
        re.MULTILINE,
    )
    matches: list[tuple[str, int]] = []
    for match in pattern.finditer(text):
        marker = match.group("marker")
        remainder = text[match.start("marker") :].lstrip()
        if FIXED_STRUCTURE_PREFIX.match(remainder):
            continue
        matches.append((marker, match.start("marker")))
    return matches


def _sentences(text: str) -> list[tuple[str, int]]:
    sentences: list[tuple[str, int]] = []
    start = 0
    for match in re.finditer(r"[。！？!?；;\n]+", text):
        sentence = text[start : match.start()].strip()
        if sentence:
            sentences.append((sentence, start))
        start = match.end()
    tail = text[start:].strip()
    if tail:
        sentences.append((tail, start))
    return sentences


def _line_for(section: Section, offset: int) -> int:
    return section.start_line + section.text[:offset].count("\n")


def _normalize_claim_text(text: str) -> str:
    return re.sub(r"[\s，,。！？!?；;：:、‘’“”\"'（）()\[\]{}]+", "", text)


def _claim_matches_sentence(claim_text: str, sentence: str) -> bool:
    claim = _normalize_claim_text(claim_text)
    candidate = _normalize_claim_text(sentence)
    if len(claim) < 8 or len(candidate) < 8:
        return False
    shorter, longer = (claim, candidate) if len(claim) <= len(candidate) else (candidate, claim)
    return shorter in longer and len(shorter) / len(longer) >= 0.6


def _audit_claim_language(
    path: Path,
    project: Path,
    sections: list[Section],
    full_text: str,
    report: Report,
) -> None:
    claims_path = project / "artifacts/writing/claims.jsonl"
    identification_path = project / "artifacts/research/identification-card.toml"
    try:
        claims = load_jsonl(claims_path)
    except Exception as exc:  # validation reports the detailed parse error
        report.add("error", "claim_audit_unavailable", str(exc), claims_path)
        return
    try:
        identification = load_toml(identification_path) if identification_path.exists() else {}
    except (OSError, ValueError) as exc:
        report.add("error", "identification_audit_unavailable", str(exc), identification_path)
        return
    causal_allowed = identification.get("causal_language_allowed") is True
    final_project = False
    try:
        research = load_toml(project / "research.toml")
        project_block = research.get("project", {})
        final_project = isinstance(project_block, dict) and project_block.get("status") == "formal"
    except (OSError, ValueError):
        pass
    try:
        results = load_csv(project / "artifacts/empirical/results.csv")
    except (OSError, UnicodeError, ValueError) as exc:
        report.add("error", "result_audit_unavailable", str(exc), project / "artifacts/empirical/results.csv")
        results = []
    result_by_id = {row.get("result_id", ""): row for row in results}
    provenance_report = verify_results_manifest(project, rows=results, required=True)
    report.issues.extend(provenance_report.issues)
    report.metadata["results_provenance"] = provenance_report.to_dict()

    if not claims:
        report.add("warning", "claim_map_empty", "Claim-evidence audit skipped because claims.jsonl is empty.", claims_path)
    manuscript_sentences = [
        sentence
        for section in sections
        for sentence, _offset in _sentences(section.text)
    ]
    for claim in claims:
        text = str(claim.get("text", "")).strip()
        if not text:
            continue
        appears = text in full_text or any(
            _claim_matches_sentence(text, sentence) for sentence in manuscript_sentences
        )
        if not appears:
            if claim.get("status") in {"supported", "suggestive"}:
                report.add(
                    "error" if final_project else "warning",
                    "claim_missing_from_manuscript",
                    f"Claim map entry does not appear in the manuscript: {text}",
                    claims_path,
                    claim.get("__line__"),
                )
            continue
        if claim.get("status") == "unsupported":
            report.add("error", "unsupported_claim_in_text", f"Unsupported claim appears in manuscript: {text}", path)
        if claim.get("status") == "external_pending":
            report.add(
                "error",
                "external_pending_claim_in_text",
                f"External-pending claim appears in manuscript: {text}",
                path,
            )
        if claim.get("strength") == "causal" and not causal_allowed:
            report.add("error", "causal_claim_in_text", f"Causal claim is not permitted: {text}", path)
    for section in sections:
        for sentence, offset in _sentences(section.text):
            empirical_assertion = EMPIRICAL_ASSERTION_PATTERN.search(sentence)
            causal_assertion = STRONG_CAUSAL_PATTERN.search(sentence)
            if not empirical_assertion and not causal_assertion:
                continue
            matching_claims = [
                claim
                for claim in claims
                if _claim_matches_sentence(str(claim.get("text", "")), sentence)
            ]
            if not matching_claims:
                report.add(
                    "error",
                    "unmapped_strong_claim",
                    f"Direct finding has no claims.jsonl evidence mapping: {sentence[:120]}",
                    path,
                    _line_for(section, offset),
                )
                continue

            if causal_assertion:
                causal_claims = [
                    claim
                    for claim in matching_claims
                    if claim.get("strength") == "causal"
                    and claim.get("status") in {"supported", "suggestive"}
                ]
                if not causal_claims:
                    report.add(
                        "error",
                        "causal_claim_mapping",
                        f"Causal wording is mapped only to non-causal or unsupported claims: {sentence[:120]}",
                        path,
                        _line_for(section, offset),
                    )
                else:
                    causal_formal_rows: list[dict[str, str]] = []
                    for causal_claim in causal_claims:
                        result_ids = causal_claim.get("result_ids", [])
                        if not isinstance(result_ids, list):
                            continue
                        causal_formal_rows.extend(
                            result_by_id[result_id]
                            for result_id in result_ids
                            if isinstance(result_id, str)
                            and result_id in result_by_id
                            and result_by_id[result_id].get("status") == "formal"
                        )
                    if not causal_formal_rows:
                        report.add(
                            "error",
                            "causal_result_evidence",
                            f"Causal wording lacks a linked formal result: {sentence[:120]}",
                            path,
                            _line_for(section, offset),
                        )

            for claim in matching_claims:
                claim_text = str(claim.get("text", "")).strip() or sentence
                status = claim.get("status")
                if status == "unsupported":
                    report.add(
                        "error",
                        "unsupported_claim_in_text",
                        f"Unsupported claim appears in manuscript: {claim_text}",
                        path,
                        _line_for(section, offset),
                    )
                if status == "external_pending":
                    report.add(
                        "error",
                        "external_pending_claim_in_text",
                        f"External-pending claim appears in manuscript: {claim_text}",
                        path,
                        _line_for(section, offset),
                    )

                linked_result_ids = claim.get("result_ids", [])
                if not isinstance(linked_result_ids, list):
                    report.add(
                        "error",
                        "claim_links",
                        f"Claim result_ids must be an array: {claim_text}",
                        claims_path,
                    )
                    linked_result_ids = []
                elif any(not isinstance(result_id, str) for result_id in linked_result_ids):
                    report.add(
                        "error",
                        "claim_links",
                        f"Claim result_ids must contain strings only: {claim_text}",
                        claims_path,
                    )
                    linked_result_ids = []
                linked_rows = [
                    result_by_id[result_id]
                    for result_id in linked_result_ids
                    if result_id in result_by_id
                ]
                formal_rows = [row for row in linked_rows if row.get("status") == "formal"]
                if status in {"supported", "suggestive"} and any(
                    row.get("status") != "formal" for row in linked_rows
                ):
                    report.add(
                        "error",
                        "nonformal_claim_in_text",
                        f"Empirical manuscript claim links a non-formal result: {claim_text}",
                        path,
                        _line_for(section, offset),
                    )
                p_values: list[float] = []
                coefficients: list[float] = []
                for row in formal_rows:
                    try:
                        p_values.append(float(row.get("p_value", "")))
                    except (TypeError, ValueError):
                        pass
                    try:
                        coefficients.append(float(row.get("coefficient", "")))
                    except (TypeError, ValueError):
                        pass
                null_wording = NULL_RESULT_PATTERN.search(sentence)
                if status in {"supported", "suggestive"} and formal_rows and null_wording:
                    if p_values and any(value <= 0.10 for value in p_values):
                        report.add(
                            "error",
                            "null_result_mismatch",
                            f"Null-result wording conflicts with a linked statistically supported result: {claim_text}",
                            path,
                            _line_for(section, offset),
                        )
                if (
                    status == "supported"
                    and formal_rows
                    and DIRECT_EFFECT_PATTERN.search(sentence)
                    and not null_wording
                ):
                    if p_values and all(value > 0.10 for value in p_values):
                        report.add(
                            "error",
                            "result_strength_mismatch",
                            f"Direct effect claim exceeds the precision of its linked formal results: {claim_text}",
                            path,
                            _line_for(section, offset),
                        )
                positive_wording = POSITIVE_EFFECT_PATTERN.search(sentence)
                negative_wording = NEGATIVE_EFFECT_PATTERN.search(sentence)
                if formal_rows and coefficients and bool(positive_wording) != bool(negative_wording):
                    wrong_direction = (
                        positive_wording is not None and all(value <= 0 for value in coefficients)
                    ) or (
                        negative_wording is not None and all(value >= 0 for value in coefficients)
                    )
                    if wrong_direction:
                        report.add(
                            "error",
                            "result_direction_mismatch",
                            f"Claim direction conflicts with every linked formal coefficient: {claim_text}",
                            path,
                            _line_for(section, offset),
                        )
                if status == "suggestive":
                    qualifier_count = sum(1 for _match in SUGGESTIVE_PATTERN.finditer(sentence))
                    if qualifier_count == 0:
                        report.add(
                            "error",
                            "suggestive_overstatement",
                            f"Suggestive evidence lacks a single calibrated qualifier: {claim_text}",
                            path,
                            _line_for(section, offset),
                        )
                    elif qualifier_count > 1:
                        report.add(
                            "error",
                            "suggestive_stacked_qualifiers",
                            f"Suggestive evidence uses more than one qualifier: {claim_text}",
                            path,
                            _line_for(section, offset),
                        )
                if status == "supported" and formal_rows and SUGGESTIVE_PATTERN.search(sentence):
                    report.add(
                        "error",
                        "supported_claim_hedged",
                        f"Supported empirical evidence should be stated directly without a suggestive qualifier: {claim_text}",
                        path,
                        _line_for(section, offset),
                    )
                if status == "supported" and AUTHORIAL_FINDING_PATTERN.search(sentence):
                    if not formal_rows:
                        report.add(
                            "error",
                            "direct_finding_without_result",
                            f"Authorial finding lacks a linked formal result: {claim_text}",
                            path,
                            _line_for(section, offset),
                        )

    if not causal_allowed:
        for section in sections:
            match = STRONG_CAUSAL_PATTERN.search(section.text)
            if match:
                report.add(
                    "error",
                    "unmapped_causal_language",
                    f"Strong causal wording appears while causal language is disabled: {match.group(0)}",
                    path,
                    _line_for(section, match.start()),
                )


def lint_writing(path: Path, project: Path | None = None) -> Report:
    path = path.resolve()
    project = project.resolve() if project else None
    report = Report(metadata={"file": str(path), "project": str(project) if project else None})
    if not path.is_file():
        report.add("error", "missing_manuscript", "Manuscript file does not exist.", path)
        return report
    if path.suffix.lower() not in {".md", ".markdown", ".txt", ".docx"}:
        report.add("error", "unsupported_manuscript", "Supported formats are .md, .txt, and .docx.", path)
        return report
    if path.suffix.lower() != ".docx" and path.stat().st_size > MAX_TEXT_MANUSCRIPT:
        report.add("error", "manuscript_size", "Text manuscript exceeds the 25 MiB safety limit.", path)
        return report

    try:
        sections = extract_sections(path)
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, ET.ParseError) as exc:
        report.add("error", "manuscript_parse", str(exc), path)
        return report
    try:
        style = _style_for(project)
    except (OSError, TypeError, ValueError) as exc:
        report.add(
            "error",
            "writing_style",
            str(exc),
            project / "writing-style.toml" if project else path,
        )
        return report

    try:
        marker_values = style.get("structure_markers", [])
        hedge_values = style.get("hedges", [])
        connector_values = style.get("logic_connectors", [])
        if not all(isinstance(values, list) for values in (marker_values, hedge_values, connector_values)):
            raise ValueError("structure_markers, hedges, and logic_connectors must be arrays")
        if any(not isinstance(item, str) or not item.strip() for values in (marker_values, hedge_values, connector_values) for item in values):
            raise ValueError("writing-style word lists must contain non-empty strings")
        markers = [str(item).strip() for item in marker_values]
        hedges = [str(item).strip() for item in hedge_values]
        connectors = [str(item).strip() for item in connector_values]
        if any(len(values) != len(set(values)) for values in (markers, hedges, connectors)):
            raise ValueError("writing-style word lists must not contain duplicates")
        for field, configured, required in (
            ("structure_markers", markers, DEFAULT_STYLE["structure_markers"]),
            ("hedges", hedges, DEFAULT_STYLE["hedges"]),
            ("logic_connectors", connectors, DEFAULT_STYLE["logic_connectors"]),
        ):
            missing = sorted(set(required) - set(configured))
            if missing:
                raise ValueError(f"{field} cannot remove required entries: {', '.join(missing)}")
        raw_max_markers = style.get("max_structure_markers_per_subsection", 3)
        raw_connector_threshold = style.get("repeated_connector_warning_threshold", 4)
        if (
            not isinstance(raw_max_markers, int)
            or isinstance(raw_max_markers, bool)
            or not isinstance(raw_connector_threshold, int)
            or isinstance(raw_connector_threshold, bool)
        ):
            raise ValueError("writing-style numeric limits must be integers")
        max_markers = raw_max_markers
        connector_threshold = raw_connector_threshold
        if max_markers != 3 or connector_threshold < 1:
            raise ValueError("writing-style numeric limits are outside their valid ranges")
        if style.get("stance") != "confident_calibrated":
            raise ValueError("writing stance cannot weaken confident_calibrated")
        if style.get("stacked_hedges") != "block":
            raise ValueError("stacked_hedges must remain blocked")
        if style.get("limitations") != "concentrated":
            raise ValueError("limitations must remain concentrated")
    except (TypeError, ValueError) as exc:
        report.add("error", "writing_style", str(exc), project / "writing-style.toml" if project else path)
        return report
    marker_total = 0

    for section in sections:
        matches = _marker_matches(section.text, markers)
        marker_total += len(matches)
        if len(matches) > max_markers:
            for position, (marker, offset) in enumerate(matches, 1):
                status = "over limit" if position > max_markers else "counted"
                report.add(
                    "error",
                    "structure_marker_limit",
                    f"Subsection '{section.title}' marker {position}/{len(matches)} is {status}: {marker}",
                    path,
                    _line_for(section, offset),
                )

        for sentence, offset in _sentences(section.text):
            occurrences: list[str] = []
            for hedge in hedges:
                pattern = re.escape(hedge)
                if hedge == "可能":
                    pattern += r"(?!性)"
                occurrences.extend([hedge] * len(re.findall(pattern, sentence)))
            if len(occurrences) >= 2:
                severity = "error" if style.get("stacked_hedges") == "block" else "warning"
                report.add(
                    severity,
                    "stacked_hedges",
                    f"Sentence stacks uncertainty markers ({', '.join(occurrences)}): {sentence[:120]}",
                    path,
                    _line_for(section, offset),
                )

        for connector in connectors:
            count = section.text.count(connector)
            if count >= connector_threshold:
                report.add(
                    "warning",
                    "repeated_connector",
                    f"Subsection '{section.title}' repeats '{connector}' {count} times.",
                    path,
                    section.start_line,
                )

    full_text = "\n".join(section.text for section in sections)
    if project is not None:
        _audit_claim_language(path, project, sections, full_text, report)
    report.metadata.update(
        {
            "subsection_count": len(sections),
            "structure_marker_count": marker_total,
            "max_structure_markers_per_subsection": max_markers,
        }
    )
    return report
