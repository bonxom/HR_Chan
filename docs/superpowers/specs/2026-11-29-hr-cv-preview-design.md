# HR CV Preview Design (`/app/hr/applications`)

## Goal and Context

On `/app/hr/applications` (`ApplicationPipeline`), HR opens an application in `ApplicationReviewModal`, which currently provides only a **Tải CV** button calling `GET /api/v1/applications/{application_id}/cv` (`Content-Disposition: attachment`). Because the platform accepts both PDF (`application/pdf`) and DOCX (`application/vnd.openxmlformats-officedocument.wordprocessingml.document`) uploads, HR wants a **Xem CV** button right next to **Tải CV** that lets them inspect either format directly without first saving a local copy.

Actors: authenticated HR users (`HrPrincipal`). Candidate upload, AI screening, and the Interviewer mock review modal are unchanged.

## Scope

Included:

- Backend endpoint `GET /api/v1/applications/{application_id}/cv/preview` restricted to `HrPrincipal`, returning extracted, bounded document text and filename/MIME metadata using the existing CV storage and document extractor (`extract_cv_text`).
- Adding non-sensitive `cv_mime_type` to `GET /api/v1/applications/{application_id}` (`ApplicationReviewService.detail`) while continuing to omit storage keys.
- Adding `AuditAction.APPLICATION_CV_PREVIEWED` (`"application.cv_previewed"`) recorded on successful preview reads.
- Frontend **Xem CV** button placed next to **Tải CV** in `ApplicationReviewModal`, supporting inline PDF preview (via `Blob URL` + `<iframe>` plus an option to open in a new browser tab) and inline DOCX extracted-text preview.
- Automated backend integration/unit tests and frontend Vitest + Testing Library behavioral tests.

Excluded:

- Installing new third-party DOCX/PDF rendering npm packages (`mammoth`, `docx-preview`, `pdfjs-dist`).
- OCR for scanned/image-only PDFs (upload already rejects files without extractable text).
- Adding preview/download buttons directly onto the pipeline table rows (table continues linking via **Xem chi tiết**).
- Changes to the Interviewer mock modal (`InterviewerDashboard`) or public candidate endpoints.

## Requirements and Expected Behavior

1. **Button placement & toggle behavior**:
   - Inside `ApplicationReviewModal`, **Xem CV** appears directly beside **Tải CV** in the action toolbar above `DetailBody`.
   - Clicking **Xem CV** loads and opens an inline CV preview panel above `DetailBody`; clicking again (button label switches to **Ẩn CV** while open) or clicking **Đóng** inside the preview header closes the panel cleanly.
2. **PDF CVs (`application/pdf`)**:
   - Fetches binary CV via `GET /api/v1/applications/{application_id}/cv` using `authorized(...)` (preserving Bearer auth and single-retry 401 refresh).
   - Creates a `Blob` object URL and renders an inline `<iframe title="Xem trước CV" src={objectUrl} ... />`, alongside a **Mở tab mới** link (`target="_blank" rel="noopener noreferrer"`) so HR can view full-screen if needed.
   - Revokes the created object URL when the preview is closed, replaced, or when the modal unmounts.
3. **DOCX CVs (`application/vnd.openxmlformats-officedocument.wordprocessingml.document`)**:
   - Calls `GET /api/v1/applications/{application_id}/cv/preview` using `authorized(...)`.
   - Renders the extracted paragraph-separated plain text in a scrollable monospace/sans preview container (`whitespace-pre-wrap`), displays the original filename and a clear note explaining that plain extracted text is shown and **Tải CV** preserves full formatting, and displays a truncation notice when `isTruncated` is `true`.
4. **Backward-compatible MIME fallback**:
   - Real backend `detail` responses include `cv_mime_type`. If a client/test fixture omits `cvMimeType`, clicking **Xem CV** falls back to fetching `/cv`: if `blob.type` is `application/pdf`, it shows the PDF iframe; otherwise it requests `/cv/preview` for extracted text.
5. **Errors & security**:
   - Loading state disables duplicate concurrent preview requests on the button (`isLoading`).
   - Backend failures (`404`, `422 cv_unreadable`, `503 cv_unavailable`, `403`, `429`) surface through `describeApplicationError` in the modal `notice` banner without crashing the modal.

## Design and Alternatives

- **Chosen approach**: Reuse native browser PDF rendering on authenticated `Blob URL`s from `GET /api/v1/applications/{id}/cv` for PDF, paired with a dedicated authenticated backend preview endpoint (`GET /api/v1/applications/{id}/cv/preview`) that calls the existing hardened `extract_cv_text` helper in [documents.py](../../../backend/src/app/modules/candidates/documents.py) (which enforces `defusedxml` safe XML parsing, DTD/entity bans, and zip-bomb size/ratio limits) for DOCX.
  - Layer flow: `review_router.cv_preview` -> `ApplicationReviewService.preview_cv` -> `review_repository.joined_application` + `cv_storage.get` + `unpack` + `asyncio.to_thread(extract_cv_text, ...)` + `audit_access(..., AuditAction.APPLICATION_CV_PREVIEWED, application_id)`.
- **Alternative A — Client-side DOCX parser (`mammoth` / `docx-preview`)**: Renders richer DOCX styling in the browser, but adds an unvetted XML/ZIP parser dependency to the frontend bundle. Rejected per [general conventions](../../engineering/conventions/general.md) against adding dependencies when server-side safe extraction already exists.
- **Alternative B — Convert DOCX to PDF on the backend (`libreoffice`)**: Preserves visual layout, but introduces heavy OS binary dependencies into backend containers and runtime latency. Rejected as out of scope.

## API Contract and Errors

1. **`GET /api/v1/applications/{application_id}`** (extension to existing dict response):
   - Adds `"cv_mime_type": cv.cv_mime_type` to the response payload (`string`). Continues omitting `cv_storage_key` and internal paths.
2. **`GET /api/v1/applications/{application_id}/cv/preview`**:
   - Auth: `HrPrincipal` (`401` unauthenticated, `403` non-HR).
   - Headers: `Cache-Control: private, no-store`.
   - Response `200 OK` (`CvPreviewOut` Pydantic model in `review_schemas.py`):
     ```json
     {
       "filename": "cv.docx",
       "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
       "text": "...",
       "is_truncated": false
     }
     ```
   - Error responses (`AppError` schema `{ error: { code, message } }`):
     - `404` `application_not_found`: Application ID does not exist.
     - `503` `cv_unavailable`: Storage not configured or fails to read/unpack blob.
     - `422` `cv_unreadable`: `extract_cv_text` raises `CvRejected` (uses `exc.message`, mapped to code `"cv_unreadable"`).

## Storage and Migration

No database tables, columns, or Alembic migrations are required. `audit_events.action` is `String(64)` and accepts `"application.cv_previewed"` (`24` characters) without migration.

## Acceptance Criteria and Verification

1. **Backend**:
   - `GET /api/v1/applications/{id}` returns `cv_mime_type` without exposing storage keys.
   - `GET /api/v1/applications/{id}/cv/preview` returns `200` with extracted text for DOCX (and PDF), `422 cv_unreadable` on corrupt CV bytes, `503 cv_unavailable` on missing storage, `403` for non-HR, sets `Cache-Control: private, no-store`, and records `application.cv_previewed` audit event.
   - Verified via new integration tests in `backend/tests/integration/test_application_review.py` plus full `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pytest` from `backend/`.
2. **Frontend**:
   - **Xem CV** renders next to **Tải CV** in `ApplicationReviewModal`.
   - Clicking **Xem CV** on a PDF application fetches `/cv`, displays `<iframe title="Xem trước CV">` with a **Mở tab mới** link, allows closing via **Ẩn CV** / **Đóng**, and revokes the object URL cleanly.
   - Clicking **Xem CV** on a DOCX application fetches `/cv/preview` and renders extracted text (plus truncation notice when `isTruncated=true`).
   - API failures show Vietnamese error notices cleanly in the modal alert region; `401` triggers one token refresh.
   - Verified via Vitest behavioral tests in `frontend/src/features/applications/ApplicationReviewModal.test.tsx`, `frontend/src/features/applications/api.test.ts`, plus `pnpm run typecheck`, `pnpm run build`, and `pnpm test` from `frontend/`.
