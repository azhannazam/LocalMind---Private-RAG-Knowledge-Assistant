"""`location_label` is derived from chunk metadata, never stored on the chunk (TSD 9.3)."""

from typing import Protocol


class Located(Protocol):
    content_type: str
    page_start: int | None
    page_end: int | None
    section_path: str | None
    sheet_name: str | None
    row_start: int | None
    row_end: int | None


def _span(singular: str, plural: str, start: int, end: int | None) -> str:
    return f"{singular} {start}" if end in (None, start) else f"{plural} {start}–{end}"


def location_label(chunk: Located) -> str:
    if chunk.content_type in ("SHEET_ROWS", "SHEET_SUMMARY"):
        place = (
            "overview"
            if chunk.content_type == "SHEET_SUMMARY" or chunk.row_start is None
            else _span("row", "rows", chunk.row_start, chunk.row_end)
        )
        return f"Sheet '{chunk.sheet_name}', {place}" if chunk.sheet_name is not None else place
    if chunk.page_start is not None:
        label = _span("p.", "pp.", chunk.page_start, chunk.page_end)
        if chunk.section_path:
            label += f" · § {chunk.section_path.split(' > ')[-1]}"
        return label
    if chunk.section_path:
        return f"§ {chunk.section_path}"
    return _span("paragraph", "paragraphs", chunk.row_start or 1, chunk.row_end)
