# Agent tìm kiếm ngữ nghĩa trong Talent Pool — Kế hoạch

Thiết kế: [spec](../specs/2026-12-14-talent-pool-semantic-search-design.md). Nhánh tách từ `feat/semantic-job-recommendations` (PR #18) để dùng lại adapter embedding và đo chi phí.

1. **Cấu hình:** `embedding_base_url` và `embedding_api_key` (mặc định dùng chung cấu hình chat), sửa `build_embedding_client`. Test trong `test_screening_settings.py`.
2. **Ngưỡng:** đổi trong `job_matching/rules.py` và cập nhật test `fit_level`.
3. **Migration `0015_talent_search`:** CHECK `operation` và index HNSW. Đi kèm `Operation`, model `AiUsageCall`, nhãn admin trên frontend, audit `TALENT_POOL_SEARCHED` và khoá metadata `result_count`.
4. **`talent_pool/search_rules.py`:** `cv_text`, `profile_summary`, `parse_talent_query`, `talent_query_text`, `normalize_talent_explanations`. Test trong `test_talent_search_rules.py`.
5. **Adapter LLM:** `rewrite_talent_query`, `explain_talent_matches`, phiên bản prompt `talent-query-rewrite-v1` và `talent-match-explain-v1`. Test trong `test_screening_adapter.py`.
6. **Repository:** `unindexed_talent_cvs`, `store_cv_embedding`, `has_indexed_talent`, `semantic_search_talent` (mỗi ứng viên một dòng, kèm lần ứng tuyển gần nhất), cùng `job_matching.repository.open_job`.
7. **Worker:** `talent_pool/indexing.index_talent_cvs`, gọi trong `_JobEmbedder._sweep`.
8. **Service và router:** `TalentSearchService.search` và `POST /talent-pool/search`. Test trong `test_talent_search_api.py`, gồm lập chỉ mục, lọc consent, PII, đầu vào là tin tuyển dụng, lỗi, rate limit và audit.
9. **Frontend:** `TalentSearchPanel`, `searchTalentPool`, kiểu dữ liệu, `TalentCvTarget` cho modal. Test Vitest trong `TalentPoolPage.test.tsx`.
10. **Tài liệu:** README, `architecture/overview.md`, `TIEN_DO_DU_AN.md`, `.env.example`.
11. **Kiểm tra:**
    - backend: pytest toàn bộ, `ruff check`, `ruff format --check`;
    - frontend: vitest, `tsc`, `vite build`;
    - chạy thật với DeepSeek và Cohere.
