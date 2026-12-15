# Agent tìm kiếm ngữ nghĩa trong Kho ứng viên tiềm năng — Thiết kế

## Mục tiêu
HR tìm lại nhanh ứng viên cũ phù hợp trong Talent Pool khi mở vị trí mới:
1. **Đầu vào:** HR nhập yêu cầu bằng ngôn ngữ tự nhiên **hoặc** chọn một tin đang mở (OPEN).
2. **Tìm kiếm:** Agent rewrite tiêu chí, tạo embedding, rồi semantic search trên `cv_submissions.embedding`. Chỉ xét hồ sơ có consent còn hiệu lực.
3. **Kết quả:** danh sách ứng viên kèm mức phù hợp, kỹ năng khớp, lý do và phần còn thiếu, để HR xem CV và liên hệ lại.

## Quyết định
- **Nhà cung cấp:** chat dùng DeepSeek (`BASE_URL`/`API_KEY`). Embedding dùng Cohere `embed-v4.0` qua API tương thích OpenAI (`EMBEDDING_BASE_URL`, `EMBEDDING_API_KEY`, `EMBEDDING_MODEL`).
  - Vector 1536 chiều, khớp cột `vector(1536)`.
  - Để trống `EMBEDDING_BASE_URL`/`EMBEDDING_API_KEY` thì dùng chung cấu hình chat.
- **Lập chỉ mục:** bước embedding của worker (`embed-open-jobs`) tạo thêm vector cho CV.
  - Chỉ CV gắn với consent còn hiệu lực: chưa rút, chưa hết hạn, candidate chưa ẩn danh.
  - Nguồn văn bản là `parsed_data.profile` (kỹ năng, vai trò, kinh nghiệm, học vấn, chứng chỉ), chạy lại `scrub_pii`.
  - Không dùng file CV gốc.
- **API:** `POST /api/v1/talent-pool/search` với `{query}` hoặc `{job_id}` (đúng một trong hai), chỉ HR.
  - Rate limit 20 lần/giờ/tài khoản.
  - Thiếu LLM hoặc embedding thì trả 503 `ai_not_configured`. Lỗi rewrite hoặc embedding trả 503/502.
  - Bước giải thích lỗi thì vẫn 200, các danh sách lý do để rỗng.
- **Bảo vệ dữ liệu:**
  - Truy vấn được lược PII trước khi gửi LLM.
  - LLM giải thích chỉ nhận nhãn A, B… cùng hồ sơ đã lược PII.
  - Phản hồi không chứa độ tương đồng hay ngưỡng.
  - Audit `talent_pool.searched` chỉ lưu `result_count` (và `job_id`), không lưu nội dung truy vấn.
- **Ngưỡng nội bộ** (dùng chung với gợi ý việc làm, hiệu chỉnh theo Cohere): `MIN` 0.45, `MEDIUM` 0.55, `HIGH` 0.65.
- **Migration `0015`:**
  - thêm các thao tác `cv_embedding`, `talent_query_rewrite`, `talent_match_explain` vào đo chi phí AI;
  - thêm index HNSW `cv_submissions_embedding_hnsw`.

## Giao diện
Khối *Tìm ứng viên phù hợp bằng AI* trên `/app/hr/talent-pool`:
- hai chế độ "Mô tả yêu cầu" và "Theo tin tuyển dụng" (tải tin OPEN khi chọn);
- dòng "AI hiểu yêu cầu";
- thẻ ứng viên gồm nhãn mức phù hợp, chip kỹ năng, lý do, phần còn thiếu, nút *Xem CV* và *Liên hệ* (`mailto:`);
- các trạng thái đang lập chỉ mục, lỗi, và nút xoá kết quả.
