"""Small in-memory files used across tests."""

import io
import zipfile

from docx import Document as Docx
from openpyxl import Workbook
from reportlab.pdfgen.canvas import Canvas


def pdf_bytes(*pages: str) -> bytes:
    buffer = io.BytesIO()
    canvas = Canvas(buffer)
    for text in pages or ("Hello from a PDF.",):
        y = 780
        for line in text.split("\n"):
            canvas.drawString(72, y, line)
            y -= 16
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def docx_bytes(*paragraphs: str) -> bytes:
    document = Docx()
    for text in paragraphs or ("Hello from a Word document.",):
        if text.startswith("# "):
            document.add_heading(text[2:], 1)
        else:
            document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def xlsx_bytes(rows: list[list[object]] | None = None) -> bytes:
    workbook = Workbook()
    for row in rows or [["Role", "Limit"], ["Manager", 5000]]:
        workbook.active.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def zip_with(base: bytes, extra: dict[str, bytes]) -> bytes:
    """Copy of an Office file with additional (compressed) entries."""
    buffer = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(base)) as source,
        zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as out,
    ):
        for item in source.infolist():
            out.writestr(item, source.read(item))
        for name, data in extra.items():
            out.writestr(name, data)
    return buffer.getvalue()
