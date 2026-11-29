"""Shared CV extraction keeps document structure, bounds and upload rejections."""

import io
import struct
import zipfile

import pytest
from cv_samples import (
    CV_TEXT,
    PNG_BYTES,
    make_billion_laughs_docx,
    make_docx,
    make_encrypted_pdf,
    make_image_only_pdf,
    make_padded_pdf,
    make_pdf,
    make_plain_zip,
    make_xxe_docx,
    make_zip_bomb_docx,
)
from pypdf import PdfReader, PdfWriter

from app.modules.candidates import documents


def pdf_pages(*texts: str) -> bytes:
    writer = PdfWriter()
    for text in texts:
        writer.add_page(PdfReader(io.BytesIO(make_pdf(text))).pages[0])
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def docx_body(body: str) -> bytes:
    xml = f'<w:document xmlns:w="{documents.WORD_NS}"><w:body>{body}</w:body></w:document>'
    return make_docx(document=xml.encode())


def encrypted_docx() -> bytes:
    data = bytearray(make_docx())
    # Mark the ZIP members encrypted in both directory records and local headers.
    for signature, flags_offset in [(b"PK\x03\x04", 6), (b"PK\x01\x02", 8)]:
        offset = data.find(signature)
        while offset != -1:
            flags = struct.unpack_from("<H", data, offset + flags_offset)[0]
            struct.pack_into("<H", data, offset + flags_offset, flags | 1)
            offset = data.find(signature, offset + 4)
    return bytes(data)


@pytest.mark.parametrize(
    ("data", "filename", "mime_type"),
    [
        (make_pdf(), "cv.docx", documents.PDF_MIME),
        (make_docx(), "cv.pdf", documents.DOCX_MIME),
        (make_docx(), "", documents.DOCX_MIME),
    ],
    ids=["pdf-as-docx", "docx-as-pdf", "no-extension"],
)
def test_extracts_real_text_and_detects_mime_from_bytes(data, filename, mime_type) -> None:
    extracted = documents.extract_cv_text(data, filename)
    assert isinstance(extracted, documents.ExtractedCv)
    assert extracted.mime_type == mime_type
    assert extracted.text == CV_TEXT
    assert extracted.is_truncated is False
    inspected = documents.inspect_cv(data, filename)
    assert isinstance(inspected, documents.InspectedCv)
    assert inspected.mime_type == mime_type
    assert inspected.text_length == len(CV_TEXT)


def test_pdf_pages_keep_boundaries_in_reading_order() -> None:
    data = pdf_pages("Education", "", "Experience")
    extracted = documents.extract_cv_text(data, "cv.pdf")
    assert extracted.text == "Education\n\n\n\nExperience"
    assert extracted.is_truncated is False
    assert documents.inspect_cv(data, "cv.pdf").text_length == 23


def test_docx_preserves_paragraphs_tables_and_split_runs() -> None:
    data = docx_body(
        "<w:p><w:r><w:t>Back</w:t></w:r><w:r><w:t>end</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>Experience</w:t></w:r></w:p>"
        "<w:tbl><w:tr>"
        "<w:tc><w:p><w:r><w:t>Python</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>5 years</w:t></w:r></w:p></w:tc>"
        "</w:tr></w:tbl>"
        "<w:p><w:r><w:t>Certificates</w:t></w:r></w:p>"
    )
    extracted = documents.extract_cv_text(data, "cv.docx")
    assert extracted.text == "Backend\n\nExperience\n\nPython\n\n5 years\n\nCertificates"
    assert extracted.is_truncated is False
    assert documents.inspect_cv(data, "cv.docx").text_length == 50


def test_docx_preserves_explicit_tabs_and_line_breaks() -> None:
    data = docx_body(
        '<w:p><w:r><w:t xml:space="preserve">  Skills: </w:t><w:tab/>'
        "<w:t>Python</w:t><w:br/><w:t>SQL</w:t><w:cr/><w:t>Go</w:t></w:r></w:p>"
    )
    extracted = documents.extract_cv_text(data, "cv.docx")
    assert extracted.text == "  Skills: \tPython\nSQL\nGo"
    assert documents.inspect_cv(data, "cv.docx").text_length == 22


@pytest.mark.parametrize("factory", [make_pdf, make_docx], ids=["pdf", "docx"])
@pytest.mark.parametrize(
    ("text", "expected", "is_truncated"),
    [
        ("1234567", "1234567", False),
        ("12345678", "12345678", True),
        ("1234567890", "12345678", True),
    ],
    ids=["below-limit", "at-limit", "above-limit"],
)
def test_character_limit_is_bounded_and_explicit(
    monkeypatch, factory, text, expected, is_truncated
) -> None:
    monkeypatch.setattr(documents, "MAX_TEXT_CHARS", 8)
    data = factory(text)
    extracted = documents.extract_cv_text(data, "cv")
    assert extracted.text == expected
    assert extracted.is_truncated is is_truncated
    assert documents.inspect_cv(data, "cv").text_length == len(expected)


@pytest.mark.parametrize("kind", ["pdf", "docx"])
@pytest.mark.parametrize("limit", [5, 6, 8])
def test_boundaries_count_toward_the_character_budget(monkeypatch, kind, limit) -> None:
    monkeypatch.setattr(documents, "MAX_TEXT_CHARS", limit)
    data = (
        pdf_pages("ABCD", "EFGH")
        if kind == "pdf"
        else docx_body("<w:p><w:r><w:t>ABCD</w:t></w:r></w:p><w:p><w:r><w:t>EFGH</w:t></w:r></w:p>")
    )
    extracted = documents.extract_cv_text(data, "cv")
    assert extracted.text == "ABCD\n\nEFGH"[:limit]
    assert extracted.is_truncated is True


def test_character_budget_counts_unicode_characters(monkeypatch) -> None:
    monkeypatch.setattr(documents, "MAX_TEXT_CHARS", 5)
    extracted = documents.extract_cv_text(make_docx("Kỹ sư Python"), "cv.docx")
    assert extracted.text == "Kỹ sư"
    assert extracted.is_truncated is True


@pytest.mark.parametrize(
    ("data", "code", "status_code"),
    [
        (PNG_BYTES, "unsupported_type", 415),
        (make_plain_zip(), "unsupported_type", 415),
        (make_docx(include_document=False), "unsupported_type", 415),
        (b"PK\x03\x04broken", "unsupported_type", 415),
        (make_image_only_pdf(), "no_text", 422),
        (make_pdf(""), "no_text", 422),
        (make_docx(None), "no_text", 422),
        (make_docx(" \t\n "), "no_text", 422),
        (make_encrypted_pdf(), "encrypted", 422),
        (encrypted_docx(), "encrypted", 422),
        (make_xxe_docx(), "unsafe_document", 422),
        (make_billion_laughs_docx(), "unsafe_document", 422),
        (make_zip_bomb_docx(2), "unsafe_document", 422),
        (make_docx(document=b"<broken"), "unreadable", 422),
        (b"%PDF-1.4\ncorrupt", "unreadable", 422),
        (pdf_pages(), "unreadable", 422),
    ],
    ids=[
        "png",
        "plain-zip",
        "missing-document",
        "corrupt-zip",
        "image-pdf",
        "empty-pdf",
        "empty-docx",
        "whitespace",
        "encrypted-pdf",
        "encrypted-docx",
        "xxe",
        "entities",
        "compression-ratio",
        "corrupt-xml",
        "corrupt-pdf",
        "no-pages",
    ],
)
def test_extraction_and_inspection_share_safe_rejections(data, code, status_code) -> None:
    for reader in [documents.extract_cv_text, documents.inspect_cv]:
        with pytest.raises(documents.CvRejected) as error:
            reader(data, "misleading.pdf")
        assert (error.value.code, error.value.status_code) == (code, status_code)
        assert "passwd" not in str(error.value)
        assert "ENTITY" not in str(error.value)


def test_five_megabyte_input_boundary_is_shared() -> None:
    limit = documents.MAX_CV_BYTES
    assert documents.extract_cv_text(make_padded_pdf(limit), "cv").text == CV_TEXT
    data = make_padded_pdf(limit + 1)
    for reader in [documents.extract_cv_text, documents.inspect_cv]:
        with pytest.raises(documents.CvRejected) as error:
            reader(data, "cv")
        assert (error.value.code, error.value.status_code) == ("too_large", 413)


@pytest.mark.parametrize(
    ("setting", "limit"),
    [("MAX_DOCX_MEMBERS", 2), ("MAX_DOCX_TOTAL_BYTES", 100), ("MAX_DOCX_MEMBER_BYTES", 100)],
)
def test_zip_directory_limits_are_checked_before_member_reads(monkeypatch, setting, limit) -> None:
    data = make_docx()
    monkeypatch.setattr(documents, setting, limit)

    def refuse_read(*args, **kwargs):
        pytest.fail("Unsafe ZIP must be rejected before decompression")

    monkeypatch.setattr(zipfile.ZipFile, "open", refuse_read)
    for reader in [documents.extract_cv_text, documents.inspect_cv]:
        with pytest.raises(documents.CvRejected) as error:
            reader(data, "cv.docx")
        assert error.value.code == "unsafe_document"


def test_pdf_page_limit_still_rejects_instead_of_silently_truncating(monkeypatch) -> None:
    monkeypatch.setattr(documents, "MAX_PDF_PAGES", 2)
    data = pdf_pages("One", "Two", "Three")
    for reader in [documents.extract_cv_text, documents.inspect_cv]:
        with pytest.raises(documents.CvRejected) as error:
            reader(data, "cv.pdf")
        assert error.value.code == "unsafe_document"
