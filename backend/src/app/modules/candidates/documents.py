"""Inspect and extract CV text by real content (PDF/DOCX with text, <= 5 MiB).

Synchronous and side-effect free: the service runs it in a worker thread. The type is
detected from the bytes, never from the file name or the client's Content-Type. No OCR:
a document without extractable text is rejected. DOCX archives are checked from the
central directory before anything is decompressed (zip bomb), XML is parsed with
``defusedxml`` and any DTD/entity is refused (XXE, billion laughs). Rejection messages
never echo file content.
"""

import io
import re
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from xml.etree.ElementTree import Element

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError
from defusedxml.ElementTree import fromstring as safe_fromstring

MAX_CV_BYTES = 5 * 1024 * 1024
PDF_MIME = "application/pdf"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

MAX_PDF_PAGES = 50
MAX_TEXT_CHARS = 200_000
MAX_DOCX_MEMBERS = 1000
MAX_DOCX_TOTAL_BYTES = 30 * 1024 * 1024
MAX_DOCX_MEMBER_BYTES = 15 * 1024 * 1024
MAX_COMPRESSION_RATIO = 200

WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_ENCRYPT_MARKER = re.compile(rb"/Encrypt\s*(?:\d+\s+\d+\s+R|<<)")

MESSAGES = {
    "too_large": "Tệp CV vượt quá dung lượng tối đa 5 MB.",
    "unsupported_type": "Chỉ chấp nhận CV định dạng PDF hoặc DOCX.",
    "no_text": "CV không có lớp chữ đọc được (ví dụ bản scan ảnh). Vui lòng gửi tệp có chữ.",
    "encrypted": "CV đang được đặt mật khẩu. Vui lòng gửi tệp không mã hóa.",
    "unsafe_document": "Tệp CV có cấu trúc không an toàn nên không thể tiếp nhận.",
    "unreadable": "Không đọc được tệp CV. Vui lòng kiểm tra và gửi lại.",
}
STATUS = {"too_large": 413, "unsupported_type": 415}


class CvRejected(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        self.status_code = STATUS.get(code, 422)
        self.message = MESSAGES[code]
        super().__init__(self.message)


@dataclass(frozen=True)
class InspectedCv:
    mime_type: str
    text_length: int


@dataclass(frozen=True)
class ExtractedCv:
    mime_type: str
    text: str
    is_truncated: bool


def _check_text(text: str, mime_type: str) -> InspectedCv:
    # Chỉ từ chối khi không có ký tự nào ngoài khoảng trắng.
    if not text.strip():
        raise CvRejected("no_text")
    return InspectedCv(mime_type=mime_type, text_length=len(text.strip()))


def _bounded_text(chunks: Iterable[str], mime_type: str) -> ExtractedCv:
    parts: list[str] = []
    total = 0
    for chunk in chunks:
        part = chunk[: MAX_TEXT_CHARS - total]
        parts.append(part)
        total += len(part)
        if total >= MAX_TEXT_CHARS:
            break
    text = "".join(parts)
    _check_text(text, mime_type)
    # Hitting the limit is conservative: callers must not score incomplete text.
    return ExtractedCv(mime_type=mime_type, text=text, is_truncated=total >= MAX_TEXT_CHARS)


def _page_chunks(pages: Iterable[str]) -> Iterator[str]:
    for index, page in enumerate(pages):
        if index:
            yield "\n\n"
        yield page


def _extract_pdf(data: bytes) -> ExtractedCv:
    if _ENCRYPT_MARKER.search(data):
        raise CvRejected("encrypted")
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise CvRejected("encrypted")
        pages = reader.pages
        if len(pages) == 0:
            raise CvRejected("unreadable")
        if len(pages) > MAX_PDF_PAGES:
            raise CvRejected("unsafe_document")
        chunks = _page_chunks(page.extract_text() or "" for page in pages)
        return _bounded_text(chunks, PDF_MIME)
    except CvRejected:
        raise
    except Exception:
        # Lỗi cấu trúc PDF: không đưa thông báo của thư viện ra ngoài.
        raise CvRejected("unreadable") from None


def _document_chunks(root: Element) -> Iterator[str]:
    paragraph_seen = False
    for node in root.iter():
        if node.tag == f"{{{WORD_NS}}}p":
            if paragraph_seen:
                yield "\n\n"
            paragraph_seen = True
        elif node.tag == f"{{{WORD_NS}}}t" and node.text:
            # Runs can divide a single word; do not insert spaces between them.
            yield node.text
        elif node.tag == f"{{{WORD_NS}}}tab":
            yield "\t"
        elif node.tag in (f"{{{WORD_NS}}}br", f"{{{WORD_NS}}}cr"):
            yield "\n"


def _extract_docx(data: bytes) -> ExtractedCv:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError):
        raise CvRejected("unsupported_type") from None
    with archive:
        try:
            infos = archive.infolist()
        except Exception:
            raise CvRejected("unreadable") from None
        names = {info.filename for info in infos}
        if "word/document.xml" not in names or "[Content_Types].xml" not in names:
            raise CvRejected("unsupported_type")
        if len(infos) > MAX_DOCX_MEMBERS:
            raise CvRejected("unsafe_document")
        # Kiểm tra kích thước khai báo trước khi giải nén bất cứ thứ gì (zip bomb).
        if sum(info.file_size for info in infos) > MAX_DOCX_TOTAL_BYTES:
            raise CvRejected("unsafe_document")
        for info in infos:
            if info.flag_bits & 0x1:
                raise CvRejected("encrypted")
            if info.file_size > MAX_DOCX_MEMBER_BYTES:
                raise CvRejected("unsafe_document")
            if info.file_size > 1024 * 1024 and info.file_size > MAX_COMPRESSION_RATIO * max(
                info.compress_size, 1
            ):
                raise CvRejected("unsafe_document")
        document = archive.getinfo("word/document.xml")
        try:
            with archive.open(document) as handle:
                # Đọc có giới hạn: kích thước khai báo trong zip có thể bị làm giả.
                xml = handle.read(MAX_DOCX_MEMBER_BYTES + 1)
        except Exception:
            raise CvRejected("unreadable") from None
        if len(xml) > MAX_DOCX_MEMBER_BYTES:
            raise CvRejected("unsafe_document")
    try:
        root = safe_fromstring(xml, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except DefusedXmlException:
        raise CvRejected("unsafe_document") from None
    except (ParseError, ValueError):
        raise CvRejected("unreadable") from None
    return _bounded_text(_document_chunks(root), DOCX_MIME)


def extract_cv_text(data: bytes, filename: str) -> ExtractedCv:
    """Read bounded CV text; ``filename`` never decides the detected document type.

    Page and paragraph boundaries use blank lines. Reaching ``MAX_TEXT_CHARS``
    sets ``is_truncated``, even when the document ends exactly at that limit.
    """
    if len(data) > MAX_CV_BYTES:
        raise CvRejected("too_large")
    return extract_text(data)


def extract_text(data: bytes) -> ExtractedCv:
    """Bounded text of a PDF or DOCX detected from its content; the caller limits size."""
    if data.startswith(b"%PDF-"):
        return _extract_pdf(data)
    if data.startswith(b"PK\x03\x04"):
        return _extract_docx(data)
    raise CvRejected("unsupported_type")


def inspect_cv(data: bytes, filename: str) -> InspectedCv:
    """Validate a CV; ``filename`` is informational only and never decides the type."""
    extracted = extract_cv_text(data, filename)
    return _check_text(extracted.text, extracted.mime_type)
