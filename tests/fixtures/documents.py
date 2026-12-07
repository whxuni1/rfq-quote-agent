"""Deterministic PDF and XLSX writers for synthetic bid packages."""

from __future__ import annotations

import io
import zipfile
from xml.sax.saxutils import escape


def build_pdf(text: str) -> bytes:
    """Write a text PDF. Input must be Latin-1 (the lab specs are ASCII)."""
    wrapped: list[str] = []
    for line in text.splitlines():
        if line == "":
            wrapped.append("")
            continue
        rest = line
        while len(rest) > 95:
            wrapped.append(rest[:95])
            rest = rest[95:]
        wrapped.append(rest)
    if not wrapped:
        wrapped.append("")
    page_size = 55
    pages = [wrapped[index : index + page_size] for index in range(0, len(wrapped), page_size)]
    font_id = 3
    next_id = 4
    page_ids: list[int] = []
    content_ids: list[int] = []
    for _page in pages:
        page_ids.append(next_id)
        content_ids.append(next_id + 1)
        next_id += 2
    objects: dict[int, bytes] = {}
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[2] = f"<< /Type /Pages /Count {len(pages)} /Kids [{kids}] >>".encode("ascii")
    objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    for index, lines in enumerate(pages):
        commands = ["BT", "/F1 9 Tf", "48 790 Td", "12 TL"]
        for row_index, line in enumerate(lines):
            shown = _pdf_literal(line)
            if row_index == 0:
                commands.append(f"({shown}) Tj")
            else:
                commands.append(f"T* ({shown}) Tj")
        commands.append("ET")
        stream = "\n".join(commands).encode("latin-1")
        content_id = content_ids[index]
        page_id = page_ids[index]
        objects[content_id] = (
            b"<< /Length "
            + str(len(stream)).encode("ascii")
            + b" >>\nstream\n"
            + stream
            + b"\nendstream"
        )
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Contents {content_id} 0 R /Resources << /Font << /F1 {font_id} 0 R >> >> >>"
        ).encode("ascii")
    return _pdf_bytes(objects, next_id - 1)


def _pdf_literal(text: str) -> str:
    """Escape a PDF literal string. Backslash first, then both parentheses."""
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def pdf_text(data: bytes) -> str:
    """Recover parenthesized Tj strings, including escaped parentheses and backslashes."""
    raw = data.decode("latin-1")
    found: list[str] = []
    index = 0
    while index < len(raw):
        start = raw.find("(", index)
        if start < 0:
            break
        if _escaped(raw, start):
            index = start + 1
            continue
        chars: list[str] = []
        cursor = start + 1
        while cursor < len(raw):
            char = raw[cursor]
            if char == "\\" and cursor + 1 < len(raw):
                chars.append(raw[cursor + 1])
                cursor += 2
                continue
            if char == ")":
                break
            chars.append(char)
            cursor += 1
        found.append("".join(chars))
        index = cursor + 1
    return "\n".join(found)


def _escaped(raw: str, index: int) -> bool:
    count = 0
    cursor = index - 1
    while cursor >= 0 and raw[cursor] == "\\":
        count += 1
        cursor -= 1
    return count % 2 == 1


def build_xlsx(rows: list[list[str]]) -> bytes:
    """Write one worksheet. Every cell is an inline string, including numbers."""
    sheet = _worksheet(rows)
    files = {
        "[Content_Types].xml": (
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            b'<Default Extension="xml" ContentType="application/xml"/>'
            b'<Override PartName="/xl/workbook.xml" '
            b'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            b'<Override PartName="/xl/worksheets/sheet1.xml" '
            b'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            b'<Override PartName="/xl/styles.xml" '
            b'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            b"</Types>"
        ),
        "_rels/.rels": (
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            b'<Relationship Id="rId1" '
            b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            b'Target="xl/workbook.xml"/>'
            b"</Relationships>"
        ),
        "xl/workbook.xml": (
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            b'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            b'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            b'<sheets><sheet name="BOM" sheetId="1" r:id="rId1"/></sheets>'
            b"</workbook>"
        ),
        "xl/_rels/workbook.xml.rels": (
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            b'<Relationship Id="rId1" '
            b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            b'Target="worksheets/sheet1.xml"/>'
            b'<Relationship Id="rId2" '
            b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            b'Target="styles.xml"/>'
            b"</Relationships>"
        ),
        "xl/styles.xml": (
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            b'<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            b'<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
            b'<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
            b'<borders count="1"><border/></borders>'
            b'<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            b'<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
            b"</styleSheet>"
        ),
        "xl/worksheets/sheet1.xml": sheet.encode(),
    }
    return _zip_bytes(files)


def read_xlsx_rows(data: bytes) -> list[list[str]]:
    """Read inline strings back out of a workbook written by build_xlsx."""
    import xml.etree.ElementTree as ET

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        sheet = archive.read("xl/worksheets/sheet1.xml")
    root = ET.fromstring(sheet)
    namespace = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    rows: list[list[str]] = []
    for row in root.findall("m:sheetData/m:row", namespace):
        values: list[str] = []
        for cell in row.findall("m:c", namespace):
            text = cell.find("m:is/m:t", namespace)
            values.append("" if text is None or text.text is None else text.text)
        rows.append(values)
    return rows


def _worksheet(rows: list[list[str]]) -> str:
    body: list[str] = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
        "<sheetData>",
    ]
    for row_index, row in enumerate(rows, start=1):
        cells: list[str] = []
        for col_index, value in enumerate(row, start=1):
            ref = f"{_column(col_index)}{row_index}"
            cells.append(
                f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(value)}</t></is></c>'
            )
        body.append(f'<row r="{row_index}">{"".join(cells)}</row>')
    body.append("</sheetData></worksheet>")
    return "".join(body)


def _column(number: int) -> str:
    letters = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _pdf_bytes(objects: dict[int, bytes], max_id: int) -> bytes:
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj_id in range(1, max_id + 1):
        offsets.append(len(out))
        out.extend(f"{obj_id} 0 obj\n".encode("ascii"))
        out.extend(objects[obj_id])
        out.extend(b"\nendobj\n")
    xref = len(out)
    out.extend(f"xref\n0 {max_id + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for obj_id in range(1, max_id + 1):
        out.extend(f"{offsets[obj_id]:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {max_id + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _zip_bytes(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(filename=name, date_time=(2026, 1, 15, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, files[name], compresslevel=9)
    return buffer.getvalue()
