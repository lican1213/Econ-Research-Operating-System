from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape


def _run(text: str, *, bold: bool = False, size: int = 21) -> str:
    properties = (
        "<w:rPr>"
        f"<w:b w:val=\"{'1' if bold else '0'}\"/>"
        "<w:rFonts w:ascii=\"Times New Roman\" w:hAnsi=\"Times New Roman\" "
        "w:eastAsia=\"SimSun\"/>"
        f"<w:sz w:val=\"{size}\"/><w:szCs w:val=\"{size}\"/>"
        "</w:rPr>"
    )
    preserve = ' xml:space="preserve"' if text.startswith(" ") or text.endswith(" ") else ""
    return f"<w:r>{properties}<w:t{preserve}>{escape(text)}</w:t></w:r>"


def _paragraph(text: str, *, bold: bool = False, align: str = "left", size: int = 21) -> str:
    return (
        "<w:p><w:pPr>"
        f"<w:jc w:val=\"{align}\"/>"
        "<w:spacing w:before=\"0\" w:after=\"0\" w:line=\"240\" w:lineRule=\"auto\"/>"
        "</w:pPr>"
        f"{_run(text, bold=bold, size=size)}</w:p>"
    )


def _cell(text: str, *, bold: bool = False, align: str = "center", header: bool = False) -> str:
    border = ""
    if header:
        border = (
            "<w:tcBorders><w:bottom w:val=\"single\" w:sz=\"8\" "
            "w:space=\"0\" w:color=\"000000\"/></w:tcBorders>"
        )
    return f"<w:tc><w:tcPr>{border}</w:tcPr>{_paragraph(text, bold=bold, align=align)}</w:tc>"


def _table(rows: list[list[str]], header_rows: int = 1) -> str:
    if not rows:
        raise ValueError("table requires at least one row")
    column_count = len(rows[0])
    grid = "<w:tblGrid>" + "".join(
        f"<w:gridCol w:w=\"{2600 if index == 0 else 1500}\"/>" for index in range(column_count)
    ) + "</w:tblGrid>"
    borders = (
        "<w:tblBorders>"
        "<w:top w:val=\"single\" w:sz=\"12\" w:space=\"0\" w:color=\"000000\"/>"
        "<w:left w:val=\"nil\"/><w:bottom w:val=\"single\" w:sz=\"12\" "
        "w:space=\"0\" w:color=\"000000\"/><w:right w:val=\"nil\"/>"
        "<w:insideH w:val=\"nil\"/><w:insideV w:val=\"nil\"/>"
        "</w:tblBorders>"
    )
    table_rows: list[str] = []
    for row_index, row in enumerate(rows):
        if len(row) != column_count:
            raise ValueError("all table rows must have equal width")
        cells = "".join(
            _cell(
                value,
                bold=row_index < header_rows,
                align=("left" if column_index == 0 else "center" if row_index < header_rows else "right"),
                header=row_index == header_rows - 1,
            )
            for column_index, value in enumerate(row)
        )
        table_rows.append(f"<w:tr>{cells}</w:tr>")
    return (
        "<w:tbl><w:tblPr><w:tblW w:w=\"0\" w:type=\"auto\"/>"
        "<w:tblLayout w:type=\"fixed\"/>"
        f"{borders}</w:tblPr>{grid}{''.join(table_rows)}</w:tbl>"
    )


def _document_xml(title: str, rows: list[list[str]], notes: list[str], header_rows: int) -> str:
    note_xml = "".join(_paragraph(note, size=18) for note in notes)
    return (
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
        "<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\" "
        "xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\">"
        "<w:body>"
        f"{_paragraph(title, bold=True, align='center', size=24)}{_table(rows, header_rows)}{note_xml}"
        "<w:sectPr><w:pgSz w:w=\"11906\" w:h=\"16838\"/>"
        "<w:pgMar w:top=\"1440\" w:right=\"1080\" w:bottom=\"1440\" w:left=\"1080\"/>"
        "</w:sectPr></w:body></w:document>"
    )


CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
  <Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
  <Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>
"""

ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>
"""

DOCUMENT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>
"""

STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">
    <w:name w:val="Normal"/>
    <w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="SimSun"/><w:sz w:val="21"/><w:szCs w:val="21"/></w:rPr>
  </w:style>
</w:styles>
"""

APP_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
  <Application>Econ Research OS</Application>
</Properties>
"""


DOCX_TIMESTAMP = "2000-01-01T00:00:00Z"
ZIP_TIMESTAMP = (2000, 1, 1, 0, 0, 0)


def _write_part(archive: zipfile.ZipFile, name: str, content: str) -> None:
    info = zipfile.ZipInfo(name, ZIP_TIMESTAMP)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = 0o644 << 16
    archive.writestr(info, content.encode("utf-8"))


def create_docx(
    path: Path,
    title: str,
    rows: list[list[str]],
    notes: list[str],
    *,
    header_rows: int = 1,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    core = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <dc:title>{escape(title)}</dc:title><dc:creator>Econ Research OS</dc:creator>
  <dcterms:created xsi:type="dcterms:W3CDTF">{DOCX_TIMESTAMP}</dcterms:created>
</cp:coreProperties>
"""
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            _write_part(archive, "[Content_Types].xml", CONTENT_TYPES)
            _write_part(archive, "_rels/.rels", ROOT_RELS)
            _write_part(archive, "word/document.xml", _document_xml(title, rows, notes, header_rows))
            _write_part(archive, "word/_rels/document.xml.rels", DOCUMENT_RELS)
            _write_part(archive, "word/styles.xml", STYLES)
            _write_part(archive, "docProps/core.xml", core)
            _write_part(archive, "docProps/app.xml", APP_XML)
        temporary.replace(path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
