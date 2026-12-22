"""Probation task attachments and submission files (spec D1, approved 14/12).

Type is decided by content, never by the name: PDF, DOCX, XLSX, PPTX, PNG, JPEG, ZIP;
1 byte–10 MB; ClamAV must answer CLEAN. Files are encrypted by the probation store (its own
MinIO bucket). Content and names are never logged.
"""

import io
import logging
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from urllib.parse import quote

from app.core.body_limit import PROBATION_FILE_BYTES
from app.core.exceptions import AppError
from app.integrations.antivirus.client import ScannerUnavailableError, ScanVerdict
from app.integrations.storage.client import StorageError

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = PROBATION_FILE_BYTES
MAX_ATTACHMENTS = 5
PDF_MIME = "application/pdf"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PPTX_MIME = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
PNG_MIME = "image/png"
JPEG_MIME = "image/jpeg"
ZIP_MIME = "application/zip"
OFFICE_MAIN_PARTS = (
    ("word/document.xml", DOCX_MIME),
    ("xl/workbook.xml", XLSX_MIME),
    ("ppt/presentation.xml", PPTX_MIME),
)
UNSUPPORTED = "Chỉ nhận tệp PDF, DOCX, XLSX, PPTX, PNG, JPEG hoặc ZIP."
_UNSAFE_NAME = re.compile(r"[\x00-\x1f\x7f\"\\/:*?<>|]")


@dataclass(frozen=True)
class StoredFile:
    storage_key: str
    file_name: str
    size_bytes: int
    mime_type: str

    def as_attachment(self) -> dict:
        return {
            "storage_key": self.storage_key,
            "file_name": self.file_name,
            "size_bytes": self.size_bytes,
            "mime_type": self.mime_type,
        }


def detect_mime(data: bytes) -> str | None:
    if data.startswith(b"%PDF-"):
        return PDF_MIME
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return PNG_MIME
    if data.startswith(b"\xff\xd8\xff"):
        return JPEG_MIME
    if data.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                names = set(archive.namelist())
        except (zipfile.BadZipFile, ValueError, OSError):
            return None
        if "[Content_Types].xml" in names:
            for part, mime in OFFICE_MAIN_PARTS:
                if part in names:
                    return mime
        return ZIP_MIME
    return None


def clean_file_name(name: str | None) -> str:
    """Display name only: last path segment, no control/reserved characters, ≤ 255."""
    base = (name or "").replace("\\", "/").split("/")[-1]
    base = _UNSAFE_NAME.sub("_", unicodedata.normalize("NFC", base)).strip(" .")
    return base[-255:] or "tep"


def content_disposition(file_name: str) -> str:
    return "attachment; filename*=UTF-8''" + quote(file_name)


async def check_upload(data: bytes | None, *, scanner) -> str:
    """Size, type and malware checks of one upload; returns the detected MIME type."""
    if not data:
        raise AppError("Vui lòng chọn tệp", 422, "file_required")
    if len(data) > MAX_FILE_BYTES:
        raise AppError("Tệp vượt quá dung lượng tối đa 10 MB.", 413, "file_too_large")
    mime_type = detect_mime(data)
    if mime_type is None:
        raise AppError(UNSUPPORTED, 422, "file_unsupported_type")
    try:
        verdict = await scanner.scan(data)
    except ScannerUnavailableError:
        raise AppError(
            "Không kiểm tra được an toàn tệp lúc này. Vui lòng thử lại.", 503, "scanner_unavailable"
        ) from None
    if verdict is not ScanVerdict.CLEAN:
        raise AppError(
            "Tệp không an toàn (phát hiện mã độc) nên không được nhận.", 422, "file_infected"
        )
    return mime_type


async def store_upload(data: bytes | None, name: str | None, *, storage, scanner) -> StoredFile:
    """Check, scan and store one uploaded file; raises ``AppError`` with a Vietnamese text."""
    mime_type = await check_upload(data, scanner=scanner)
    key = await put_file(storage, data)
    return StoredFile(key, clean_file_name(name), len(data), mime_type)


async def put_file(storage, data: bytes) -> str:
    try:
        return await storage.put(data)
    except (StorageError, OSError):
        logger.error("Probation file store write failed")
        raise AppError(
            "Không lưu được tệp lúc này. Vui lòng thử lại sau.", 503, "files_unavailable"
        ) from None


async def read_file(storage, key: str) -> bytes:
    try:
        return await storage.get(key)
    except (StorageError, OSError, KeyError):
        logger.error("Probation file store read failed")
        raise AppError(
            "Không đọc được tệp lúc này. Vui lòng thử lại sau.", 503, "files_unavailable"
        ) from None


async def discard(storage, keys) -> None:
    """Best effort removal after the database change committed (or failed)."""
    for key in keys:
        try:
            await storage.delete(key)
        except Exception as exc:
            logger.warning("Probation file could not be removed (%s)", type(exc).__name__)
