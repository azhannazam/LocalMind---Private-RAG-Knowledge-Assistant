"""Upload validation: extension, magic bytes, container structure, size and ZIP-bomb limits."""

import hashlib
import re
import secrets
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from app.errors import AppError
from app.textutil import strip_invisible

MIME_TYPES = {
    "PDF": "application/pdf",
    "DOCX": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "XLSX": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "TXT": "text/plain",
    "MD": "text/markdown",
    "CSV": "text/csv",
}
_OFFICE_PART = {"DOCX": "word/document.xml", "XLSX": "xl/workbook.xml"}

MAX_ZIP_ENTRIES = 10_000
MAX_ZIP_UNCOMPRESSED = 500 * 1024 * 1024
MAX_ZIP_RATIO = 200
_ALLOWED = "Allowed: PDF, DOCX, XLSX, TXT, MD, CSV."


@dataclass(frozen=True)
class StagedFile:
    path: Path
    filename: str
    file_type: str
    size: int
    sha256: str

    @property
    def title(self) -> str:
        return Path(self.filename).stem[:200] or "Untitled"


def unsupported(message: str) -> AppError:
    return AppError(400, "UNSUPPORTED_FILE_TYPE", message)


def corrupt(message: str) -> AppError:
    return AppError(400, "CORRUPT_FILE", message)


def clean_filename(name: str | None) -> str:
    """A display name only: it is never used as a storage path."""
    base = re.split(r"[\\/]", name or "")[-1]
    base = strip_invisible(base).strip(".")
    if len(base) > 200:
        stem, dot, ext = base.rpartition(".")
        base = stem[: 199 - len(ext)] + dot + ext if dot else base[:200]
    return base or "upload"


def stage_upload(source: BinaryIO, filename: str | None, tmp_dir: Path, max_bytes: int) -> StagedFile:
    """Copy to a private temp file while hashing, then validate. Cleans up after itself on rejection."""
    name = clean_filename(filename)
    file_type = Path(name).suffix.lstrip(".").upper()
    if file_type in ("DOCM", "XLSM", "DOTM", "XLTM"):
        raise unsupported("Macro-enabled Office files are not accepted.")
    if file_type in ("DOC", "XLS"):
        raise unsupported("Legacy Office formats are not supported. Save the file as DOCX or XLSX first.")
    if file_type not in MIME_TYPES:
        raise unsupported(_ALLOWED)

    path = tmp_dir / f"{secrets.token_hex(16)}.upload"
    digest, size = hashlib.sha256(), 0
    try:
        with path.open("xb") as target:
            while block := source.read(1024 * 1024):
                size += len(block)
                if size > max_bytes:
                    raise AppError(
                        400, "FILE_TOO_LARGE", f"The file is larger than {max_bytes // (1024 * 1024)} MB."
                    )
                digest.update(block)
                target.write(block)
        if size == 0:
            raise corrupt("The file is empty.")
        validate_content(path, file_type)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return StagedFile(path, name, file_type, size, digest.hexdigest())


def validate_content(path: Path, file_type: str) -> None:
    with path.open("rb") as handle:
        head = handle.read(1024)
    if file_type == "PDF":
        if b"%PDF-" not in head:
            raise unsupported("The file content is not a PDF.")
    elif file_type in _OFFICE_PART:
        if head.startswith(b"\xd0\xcf\x11\xe0"):
            raise corrupt("The file is password-protected or in a legacy Office format.")
        if not head.startswith(b"PK"):
            raise unsupported(f"The file content does not match the .{file_type.lower()} extension.")
        _validate_office_zip(path, file_type)
    else:
        _validate_text(path, head)


def _validate_office_zip(path: Path, file_type: str) -> None:
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            total = sum(entry.file_size for entry in entries)
            packed = sum(entry.compress_size for entry in entries)
            if len(entries) > MAX_ZIP_ENTRIES or total > MAX_ZIP_UNCOMPRESSED:
                raise corrupt("The file expands to an unsafe size.")
            if total > 10 * 1024 * 1024 and total > packed * MAX_ZIP_RATIO:
                raise corrupt("The file expands to an unsafe size.")
            names = {entry.filename for entry in entries}
            if _OFFICE_PART[file_type] not in names or "[Content_Types].xml" not in names:
                raise unsupported(f"The file content does not match the .{file_type.lower()} extension.")
            # NUL bytes are dropped so that a UTF-16 part cannot hide the marker.
            content_types = archive.read("[Content_Types].xml").replace(b"\x00", b"").lower()
            if b"macroenabled" in content_types or any(n.lower().endswith("vbaproject.bin") for n in names):
                raise unsupported("Macro-enabled Office files are not accepted.")
    except AppError:
        raise
    except Exception as exc:  # zlib, lzma, zipfile and struct errors all mean the same thing
        raise corrupt("The file is damaged and cannot be opened.") from exc


def _validate_text(path: Path, head: bytes) -> None:
    utf16 = head.startswith((b"\xff\xfe", b"\xfe\xff"))
    if head.startswith((b"%PDF-", b"PK\x03\x04", b"\xd0\xcf\x11\xe0")):
        raise unsupported("The file content is not plain text.")
    with path.open("rb") as handle:
        while not utf16 and (block := handle.read(1024 * 1024)):
            if b"\x00" in block:
                raise unsupported("The file content is not plain text.")
