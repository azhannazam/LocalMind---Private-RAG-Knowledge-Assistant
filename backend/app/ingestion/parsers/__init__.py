from app.config import Settings
from app.ingestion.blocks import Parser
from app.ingestion.parsers.docx import DocxParser
from app.ingestion.parsers.pdf import PdfParser
from app.ingestion.parsers.tabular import CsvParser, XlsxParser
from app.ingestion.parsers.text import TextParser


def build_parsers(settings: Settings) -> dict[str, Parser]:
    return {
        "PDF": PdfParser(ocr_enabled=settings.ocr_enabled, max_pages=settings.max_pdf_pages),
        "DOCX": DocxParser(),
        "XLSX": XlsxParser(max_cells=settings.max_sheet_cells),
        "CSV": CsvParser(max_cells=settings.max_sheet_cells),
        "TXT": TextParser(),
        "MD": TextParser(markdown=True),
    }
