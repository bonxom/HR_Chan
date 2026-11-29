# HR CV Preview Implementation Plan

**Goal:** Add a **Xem CV** button next to **Tải CV** inside `ApplicationReviewModal` (`/app/hr/applications`) supporting inline PDF rendering via authenticated `Blob URL` and inline DOCX extracted text via a new `GET /api/v1/applications/{application_id}/cv/preview` endpoint.

**Architecture:** Reuse existing `GET /api/v1/applications/{application_id}/cv` for native browser PDF `<iframe>` rendering (with a new-tab link and `URL.revokeObjectURL` lifecycle cleanup), add non-sensitive `cv_mime_type` to application detail, and add `GET /api/v1/applications/{application_id}/cv/preview` delegating to the existing hardened `extract_cv_text` helper in [documents.py](../../../backend/src/app/modules/candidates/documents.py) with `AuditAction.APPLICATION_CV_PREVIEWED`.

**Tech Stack:** FastAPI, Pydantic v2, Python 3.12 (`asyncio.to_thread`, `defusedxml`/`pypdf`), React 19, TypeScript, TanStack Query, Tailwind CSS, Vitest, Testing Library, pytest.

**Spec:** [HR CV Preview Design](../specs/2026-11-29-hr-cv-preview-design.md)
**Conventions:** [Backend](../../engineering/conventions/backend.md), [Frontend](../../engineering/conventions/frontend.md), [Testing](../../engineering/conventions/testing.md)

## Constraints and Dependencies

- Do not add npm or Python dependencies (`frontend/package.json` and `backend/pyproject.toml` remain unchanged).
- Do not modify database tables or create Alembic migrations.
- Never expose `cv_storage_key` or storage paths in API responses; include `Cache-Control: private, no-store` on both `/detail` and `/cv/preview`.
- Preserve existing `Tải CV` behavior and backward compatibility when `cv_mime_type` is absent in test fixtures.
- Do not commit or push without explicit user authorization.

---

## Task 1: Backend `cv_mime_type`, Audit Action, and `/cv/preview` Endpoint

**Files:**

- Modify: `backend/src/app/modules/audit/schemas.py`
- Modify: `backend/src/app/modules/applications/review_schemas.py`
- Modify: `backend/src/app/modules/applications/review_service.py`
- Modify: `backend/src/app/modules/applications/review_router.py`
- Test: `backend/tests/integration/test_application_review.py`

**Interfaces:**

- Adds `AuditAction.APPLICATION_CV_PREVIEWED = "application.cv_previewed"`.
- Adds Pydantic `CvPreviewOut(filename: str, mime_type: str, text: str, is_truncated: bool)`.
- Adds `ApplicationReviewService.preview_cv(actor_id, application_id, storage) -> CvPreviewOut`.
- Adds route `GET /api/v1/applications/{application_id}/cv/preview -> CvPreviewOut`.
- Extends `ApplicationReviewService.detail` dict with `"cv_mime_type": cv.cv_mime_type`.

- [x] **Step 1: Write failing backend integration tests**
- [x] **Step 2: Run targeted pytest to confirm Red**
- [x] **Step 3: Implement minimal backend support**
- [x] **Step 4: Run targeted pytest to confirm Green**

---

## Task 2: Frontend `Xem CV` Button and Inline PDF/DOCX Preview

**Files:**

- Modify: `frontend/src/features/applications/types.ts`
- Modify: `frontend/src/features/applications/api.ts`
- Modify: `frontend/src/features/applications/ApplicationReviewModal.tsx`
- Test: `frontend/src/features/applications/api.test.ts`
- Test: `frontend/src/features/applications/ApplicationReviewModal.test.tsx`

**Interfaces:**

- Extends `ApplicationDetailJson` with `cv_mime_type?: string | null` and `ApplicationDetail` with `cvMimeType?: string | null`.
- Adds `CvPreviewJson`, `CvPreview`, and `getApplicationCvPreview(accessToken, applicationId): Promise<CvPreview>`.
- Renders `Xem CV` (toggles to `Ẩn CV` when open) next to `Tải CV` inside `ApplicationReviewModal`.

- [x] **Step 1: Write failing frontend tests**

1. In `frontend/src/features/applications/api.test.ts`: test `getApplication` maps `cv_mime_type -> cvMimeType` and `getApplicationCvPreview` hits `GET /api/v1/applications/9/cv/preview` mapping `mime_type`/`is_truncated`.
2. In `frontend/src/features/applications/ApplicationReviewModal.test.tsx`:
   - PDF CV (`cv_mime_type: "application/pdf"`): clicking `Xem CV` fetches `/cv`, renders `<iframe title="Xem trước CV">` with `src="blob:..."` and `Mở tab mới` link (`href="blob:..."`, `target="_blank"`), toggles to `Ẩn CV` / `Đóng` to hide preview and revokes object URL (`revokeObjectURL`), and revokes on modal unmount.
   - DOCX CV (`cv_mime_type: "application/...wordprocessingml.document"`): clicking `Xem CV` calls `/cv/preview`, displays extracted text paragraphs and truncation notice when `is_truncated: true`, and refreshes token once on `401`.
   - Fallback when `cv_mime_type` is omitted from detail fixture: clicking `Xem CV` fetches `/cv`; if response type is DOCX, follows up with `/cv/preview`.
   - Error handling (`422 cv_unreadable` / `503 cv_unavailable`): displays notice alert cleanly.

- [x] **Step 2: Run targeted Vitest tests to confirm Red**

Run from `frontend/`:
```sh
pnpm test src/features/applications/api.test.ts src/features/applications/ApplicationReviewModal.test.tsx
```
Expected: FAIL (`getApplicationCvPreview` not exported / `Xem CV` button not found).

- [x] **Step 3: Implement minimal frontend support**

1. Add `cv_mime_type?: string | null`, `cvMimeType?: string | null`, `CvPreviewJson`, and `CvPreview` in `frontend/src/features/applications/types.ts`.
2. Map `cvMimeType` in `mapDetail` and export `getApplicationCvPreview` in `frontend/src/features/applications/api.ts`.
3. In `frontend/src/features/applications/ApplicationReviewModal.tsx`:
   - Add preview state (`{ kind: "pdf"; url: string; filename: string } | { kind: "text"; filename: string; text: string; isTruncated: boolean } | null`), `previewLoading`, and `useEffect` cleanup that revokes `blob:` URLs whenever `preview` changes or modal unmounts.
   - Place **Xem CV** (or **Ẩn CV** when open) right next to **Tải CV** inside a `flex flex-wrap justify-end gap-2` toolbar (`variant="outline"`, `size="sm"`, `Eye` / `EyeOff` icon).
   - Render the inline preview card above `DetailBody` with clear header, close (`Đóng`) button, PDF `<iframe>` + `Mở tab mới` link for PDFs, and scrollable extracted paragraph text (`whitespace-pre-wrap`) + truncation/DOCX formatting note for DOCX.

- [x] **Step 4: Run targeted Vitest tests to confirm Green**

Run the exact targeted command from Step 2 and confirm all tests pass.

---

## Final Verification and Handoff

- [x] Run backend verification from `backend/`:
  ```sh
  uv run ruff check .
  uv run ruff format --check .
  TEST_DATABASE_URL=postgresql+asyncpg://hr_chan:local_dev_only@localhost:55432/hr_chan_test uv run pytest
  ```
- [x] Run frontend verification from `frontend/`:
  ```sh
  pnpm run typecheck
  pnpm run build
  pnpm test
  ```
- [x] Run `git diff --check` and markdown relative link verification from repo root.
- [x] Verify the running backend/frontend servers serve cleanly (`GET http://127.0.0.1:8000/health`).
