# Tiến độ dự án HR_Chan

> Tài liệu tổng hợp trạng thái triển khai thực tế, đối chiếu với code trên nhánh
> `feat/job-recommendations-main` (commit `223eda3`, gồm phỏng vấn từ `vinh-interviews`
> và gợi ý việc làm `UC2.03`; cập nhật ngày `2026-12-01`). Để xem đặc tả chi tiết, đối chiếu
> [business workflows](business/README.md) và [architecture overview](architecture/overview.md).

## Quy ước trạng thái

| Nhãn | Ý nghĩa |
| --- | --- |
| **Hoàn thành (Real API)** | Đã có schema DB (Alembic), API backend, xử lý nghiệp vụ và UI nối API thật (nếu có giao diện). |
| **Hoàn thành một phần / Giả lập** | Luồng chính đã chạy đầu cuối nhưng dùng adapter giả lập (`FakeAIAgent`, `SqliteFakeGoogleWorkspace`) hoặc mới hoàn thiện một phần thao tác (ví dụ chỉ đọc). |
| **Mock UI** | Mới có giao diện minh họa dùng `mockStore` hoặc dữ liệu tĩnh, chưa có API và lưu trữ backend. |
| **Chưa làm** | Chưa triển khai cả backend lẫn frontend (hoặc mới chỉ có bảng/router khung rỗng). |

---

## Tổng quan theo phân hệ

| Phân hệ | Trạng thái tổng quát | Ghi chú chính |
| --- | --- | --- |
| **Xác thực & Phân quyền (`auth`)** | Hoàn thành (Real API) | JWT in-memory, refresh rotation cookie, CSRF, đổi/quên mật khẩu qua link email, RBAC backend. |
| **Nhóm 1 — Tuyển dụng & Xét duyệt** | Hoàn thành (Real API) | Tin tuyển dụng, tiêu chí (`min_score`), pipeline, chi tiết điểm, tải CV, mời/từ chối và **Báo cáo AI / Phễu tuyển dụng / Hiệu quả thử việc / Xuất Excel & PDF** chạy thật. |
| **Nhóm 2 — Ứng tuyển & Chấm điểm AI** | Hoàn thành phần lớn | Nộp CV (ClamAV + Turnstile + mã hóa), OTP, trích xuất & chấm điểm CV qua LLM thật (`OpenAICompatibleScreeningLLM`), phản hồi `/r/{token}` chạy thật; gợi ý việc làm (`UC2.03`) ngay trong form tải CV, dùng Agent Rewrite + embedding + tìm kiếm ngữ nghĩa pgvector; thiếu tự động mời (`UC2.09`). |
| **Nhóm 3 — Phỏng vấn** | Hoàn thành phần lớn | Lịch HR, xếp lại/hủy lịch, lịch cá nhân và chấm kết quả của Người phỏng vấn, tự chuyển *Chờ kết quả*, nhắc quá hạn đều chạy thật; lịch/Meet vẫn qua `SqliteFakeGoogleWorkspace`. |
| **Nhóm 4 — Thử việc & Onboarding** | Hoàn thành (Real API) | Gửi lời mời thử việc, ứng viên phản hồi, Admin cấp tài khoản thử việc và tạo đợt thử việc (đợt C, 06/12); giao task, nộp bài, đánh giá, tổng hợp và kết luận (đợt D1, 14/12); xử lý tài khoản sau kết luận và nhắc hạn hằng ngày (đợt D2, 14/12). |
| **Nhóm 5 — Quản trị hệ thống** | Hoàn thành tài khoản & audit | Quản lý tài khoản (kể cả sửa họ tên/email/phòng ban), role, phòng ban (thêm/đổi tên), nhật ký kiểm toán và xuất Excel/PDF chạy thật; cấu hình hệ thống, ngày nghỉ và mẫu email chạy thật; chưa mở route/API cho Bàn giao công việc. |
| **Tích hợp ngoài** | Email/AV/Captcha/LLM thật; Google Calendar qua MCP | SMTP/Mailpit (`email_outbox`), ClamAV, Turnstile và adapter LLM OpenAI-compatible thật; Google Calendar/Meet thật qua MCP server của Google (`McpGoogleWorkspace`) khi cấu hình tài khoản tổ chức, không cấu hình thì dùng `SqliteFakeGoogleWorkspace`. |

---

## Chi tiết tiến độ từng hạng mục & Use Case

### 1. Xác thực & Bảo mật nền tảng (`auth`)

| Hạng mục | Trạng thái | Chi tiết triển khai hiện có |
| --- | --- | --- |
| Đăng nhập, phiên làm việc, đa tab (`login`, `refresh`, `logout`, `me`, `activity`) | Hoàn thành (Real API) | `modules/auth/*`, Web Locks + `BroadcastChannel`, `dev-login` khi bật cờ dev. |
| Thiết lập & khôi phục mật khẩu qua email | Hoàn thành (Real API) | Token dùng 1 lần gửi qua SMTP (`/forgot-password`, `/set-password`). |
| Đổi mật khẩu khi đang đăng nhập | Hoàn thành (Real API) | `/app/account` (`POST /api/v1/auth/password/change`), thu hồi các phiên khác. |
| Phân quyền theo vai trò trên server | Hoàn thành (Real API) | `HrPrincipal`, `AdminPrincipal`, `require_resource`; màn hình Admin bị chặn truy cập dữ liệu CV/điểm ứng viên. |

---

### 2. Nhóm 1 — Quản lý tuyển dụng (`UC1.01`–`UC1.15`)

| Mã / Hạng mục | Trạng thái | Chi tiết triển khai hiện có |
| --- | --- | --- |
| `UC1.01`–`UC1.04` Quản lý tin tuyển dụng (`DRAFT`, `OPEN`, `CLOSED`, xóa `DRAFT`, tự đóng/thanh lọc tin hết hạn) | Hoàn thành (Real API) | `/api/v1/jobs`, `/app/hr/jobs`, worker tự đóng tin quá hạn và dọn tin đã đóng sau 2 năm. Admin thêm/đổi tên phòng ban tại `/app/admin/departments` (15/12). |
| `UC1.05` Bộ tiêu chí chấm điểm theo phiên bản + điểm sàn (`min_score`) | Hoàn thành (Real API) | Bảng bất biến `criteria_sets` & `criteria`, trọng số tổng 100, bắt buộc `min_score` (0–100) với tiêu chí bắt buộc. |
| Sinh nháp JD & bộ tiêu chí bằng AI | Hoàn thành (Real API) | `POST /api/v1/jobs/draft` (chỉ HR, 20 lượt/giờ, không lưu DB): HR nhập vị trí, cấp bậc, kỹ năng, phòng ban, hình thức → LLM OpenAI-compatible (dùng chung `BASE_URL`/`API_KEY`/`MODEL`) sinh mô tả, yêu cầu, quyền lợi và 3–8 tiêu chí; server chuẩn hóa trọng số về 100 và điểm sàn. Panel *Sinh nháp bằng AI* trong `JobFormModal` (chỉ khi tạo tin) điền sẵn form và `CriteriaEditor`, hỏi trước khi ghi đè; HR tự lưu/đăng. Xem [spec](superpowers/specs/2026-12-01-ai-job-draft-design.md). |
| `UC1.06`–`UC1.08` Pipeline hồ sơ, đếm trạng thái, chi tiết điểm, xem trước & tải CV | Hoàn thành (Real API) | `/api/v1/applications` (`list`, `counts`, `detail`, `cv`, `cv/preview`), `/app/hr/applications`, `/app/hr`. Đã expose `Content-Disposition` trong CORS để tải đúng tên file khi chạy khác origin. |
| Agent so sánh & xếp hạng ngắn ứng viên | Hoàn thành (Real API) | `POST /api/v1/applications/compare` (chỉ HR, 10 lượt/giờ, không lưu DB): HR chọn 2–5 hồ sơ `PENDING_HR_REVIEW` đã chấm của cùng một tin trong `/app/hr/applications` (có bộ lọc theo tin) rồi bấm *So sánh*. AI nhận CV đã trích xuất và bảng điểm tiêu chí với nhãn ẩn danh A–E (lược bỏ tên, email, SĐT của cả nhóm), trả điểm mạnh/yếu, nhận định tiêu chí bắt buộc và thứ tự ưu tiên mời phỏng vấn kèm lý do; mức đạt tiêu chí bắt buộc lấy từ dữ liệu đã lưu. HR vẫn tự mời/từ chối qua *Mở hồ sơ*. Xem [spec](superpowers/specs/2026-12-02-candidate-comparison-agent-design.md). |
| `UC1.09` Mời phỏng vấn thủ công & gợi ý khung giờ | Hoàn thành một phần / Giả lập | Luồng HR chọn slot, tạo lịch, ghi `response_links` & xếp hàng email hoạt động thật; phần kiểm tra lịch rảnh & tạo Google Meet dùng `SqliteFakeGoogleWorkspace`. |
| `UC1.10` Từ chối hồ sơ & gửi thư cảm ơn | Hoàn thành (Real API) | `POST /api/v1/applications/{id}/reject`, lưu lý do nội bộ và gửi thư cảm ơn thuần túy (`REJECT_THANK_YOU`) qua `email_outbox` (không còn phát hành link hỏi lại). |
| Kho ứng viên tiềm năng (HR) | Hoàn thành (Real API) | `/api/v1/talent-pool` (`list`, `cv`, `cv/preview`), trang `/app/hr/talent-pool` với thẻ thống kê, tìm kiếm, lọc hạn lưu trữ, xem trước/tải CV (chặn truy cập khi hết hạn lưu trữ). |
| Agent tìm kiếm ngữ nghĩa trong Talent Pool (HR) | Hoàn thành (Real API) | Khối *Tìm ứng viên phù hợp bằng AI* trên `/app/hr/talent-pool`: HR mô tả yêu cầu hoặc chọn tin đang mở → Agent rewrite tiêu chí (DeepSeek) → embedding (Cohere `embed-v4.0` qua `EMBEDDING_BASE_URL`) → pgvector trên `cv_submissions.embedding`, **chỉ hồ sơ còn consent** → mức phù hợp, kỹ năng khớp, lý do, còn thiếu; xem CV / liên hệ. Worker vector hoá CV từ hồ sơ đã phân tích (không có tên, email, SĐT); LLM giải thích chỉ thấy nhãn A, B…; audit `talent_pool.searched` không lưu nội dung truy vấn. |
| `UC1.11`–`UC1.13`, `UC1.15` Bộ lọc báo cáo, Phễu tuyển dụng, Hiệu quả chấm điểm AI & Xuất Excel/PDF có kiểm toán | Hoàn thành (Real API) | `/api/v1/reports/*` (`filters`, `ai-screening`, `funnel`, `{report_type}/export`, chỉ HR, snapshot `REPEATABLE READ, READ ONLY`, không PII, `rate_samples`, migration `0013`, audit `report.exported`); giao diện `/app/hr/reports` 3 tab (AI + Phễu dùng API thật, gỡ badge `MOCK` trên sidebar). Xem [spec](superpowers/specs/2026-12-10-hr-reports-ai-funnel-design.md). |
| `UC1.14` Báo cáo hiệu quả thử việc | Hoàn thành (Real API) | `GET /api/v1/reports/probation` (chỉ HR), tab *Hiệu quả thử việc* trong `/app/hr/reports` (`ProbationReportView.tsx`): đợt thử việc lọc theo ngày kết thúc, phòng ban, tin; số đợt, Đạt/Không đạt, tỷ lệ Đạt, quá hạn chưa kết luận, thời gian trung bình, số liệu task (đúng hạn, muộn, chưa nộp, tỷ lệ Đạt), bảng theo phòng ban; xuất Excel/PDF có ghi nhật ký (`/reports/probation/export`). |

---

### 3. Nhóm 2 — Ứng tuyển & Gợi ý việc làm (`UC2.01`–`UC2.13`)

| Mã / Hạng mục | Trạng thái | Chi tiết triển khai hiện có |
| --- | --- | --- |
| `UC2.01` Nộp CV, kiểm tra định dạng thật, quét virus & CAPTCHA | Hoàn thành (Real API) | `POST /api/v1/candidates/submissions` kiểm tra PDF/DOCX (`pypdf`, `defusedxml`), ClamAV, Turnstile, mã hóa AES-GCM (`HRCV1`) lưu trên MinIO (`cgr.dev/chainguard/minio:latest`); worker dọn CV tạm quá 24h. |
| `UC2.02` Trích xuất dữ liệu có cấu trúc từ CV | Hoàn thành (Real API) | `extract_cv_text` (PDF/DOCX) + LLM parser (`ParsedProfile` cache trong `cv_submissions.parsed_data`). |
| `UC2.03` Gợi ý việc làm phù hợp cho ứng viên | Hoàn thành (Real API) | Trong form *Tải CV lên* trên trang Cơ hội việc làm: ứng viên điền thông tin cá nhân, tải CV (kiểm tra PDF/DOCX ≤ 5 MB, quét ClamAV, Turnstile), nhập mong muốn công việc (tuỳ chọn) rồi bấm **Việc làm phù hợp**. `POST /api/v1/public/job-matches` (capability của CV vừa tải, 20 lượt/giờ/IP) đọc CV từ kho mã hoá trong bộ nhớ, hợp nhất với mong muốn, lược bỏ PII (họ tên/email/SĐT đã nhập, dòng thông tin cá nhân, ngày sinh), Agent Rewrite chuẩn hoá truy vấn, embedding 1536 chiều, tìm top-K tin `OPEN` còn hạn bằng HNSW cosine, một lần gọi LLM giải thích *Vì sao phù hợp* / *Cần bổ sung*; chỉ trả mức phù hợp, không lộ điểm hay ngưỡng. AI/ngân sách lỗi hoặc chưa cấu hình `EMBEDDING_MODEL` thì trả danh sách tin đang mở. Chọn vị trí rồi *Gửi mã xác thực* để ứng tuyển chính thức (`UC2.05`). Worker `embed-open-jobs` tạo embedding cho tin; sửa nội dung hoặc tiêu chí thì xoá vector cũ. Lời gọi AI đi qua đo chi phí (nguồn `PUBLIC`, migration `0014`). Xem [spec](superpowers/specs/2026-12-13-semantic-job-recommendations-design.md). |
| `UC2.04` Xem danh sách & chi tiết tin công khai | Hoàn thành (Real API) | `GET /api/v1/public/jobs`, `JobBoard.tsx`, `JobDetail.tsx`. |
| `UC2.05`–`UC2.07` Tạo hồ sơ ứng tuyển & xác thực/gửi lại OTP email | Hoàn thành (Real API) | `POST /api/v1/applications/otp`, `POST /api/v1/applications`, `ApplyModal.tsx`, `OtpModal.tsx`. |
| `UC2.08` Chấm điểm CV tự động trong worker | Hoàn thành (Real API) | Worker (`screening_service.py`) dùng `OpenAICompatibleScreeningLLM`, đối chiếu `evidence_quote`, durable claim/retry 3 lần, lưu `ai_result` + `application_scores` + `review_due_at` và nhắc HR quá hạn (`reminders.py`). Nếu chưa cấu hình `BASE_URL`/`API_KEY`/`MODEL`, chuyển HR duyệt tay với mã `llm_not_configured`. |
| `UC2.09` Tự động mời phỏng vấn khi đạt ngưỡng | Chưa làm | Hiện hồ sơ đạt ngưỡng được gắn `hr_note = "Đạt ngưỡng – cần mời thủ công"` và chuyển vào `PENDING_HR_REVIEW` để HR mời thủ công. |
| `UC2.10` Phản hồi lời mời phỏng vấn qua email | Hoàn thành (Real API) | Trang `/r/{token}` (`ResponsePage.tsx`) và `POST /api/v1/responses/resolve`, `/submit`: ứng viên xác nhận, từ chối hoặc yêu cầu đổi lịch (`RESCHEDULE_REQUESTED`); worker tự xử lý link hết hạn và thử lại hủy lịch trên fake Google Calendar. |
| `UC2.13` Đồng ý lưu hồ sơ vào kho ứng viên tiềm năng | Hoàn thành (Real API) | Gộp vào 1 checkbox bắt buộc trên `ApplyModal` (lưu 12 tháng theo NĐ 13/2023/NĐ-CP), tự động ghi `talent_pool_consents` (`SUBMISSION_FORM`) khi xác thực OTP thành công; vẫn tương thích ngược `/r/{token}` cũ. Chưa có chức năng rút lại đồng ý và tự động xóa/ẩn danh khi hết hạn lưu trữ. |
| `UC2.11`–`UC2.12` Phản hồi thư mời thử việc & cấp tài khoản thử việc | Hoàn thành (Real API) | `/r/{token}` mục đích `PROBATION_OFFER` (`ProbationOfferResponseHandler`): đồng ý → `AWAITING_ACCOUNT` + email Admin `PROBATION_ACCEPTED_ADMIN` (không CV/điểm); từ chối (lý do không bắt buộc) hoặc quá hạn (tác vụ quá hạn sẵn có) → `PROBATION_DECLINED`. Admin nhập email công ty tại `/app/admin/trainee-provisioning` (`/api/v1/admin/trainee-provisioning`): tạo tài khoản `PROBATION` chờ thiết lập, link đặt mật khẩu (`TRAINEE_WELCOME`), bảng `probations` (migration `0016`), hồ sơ → `ON_PROBATION`, báo HR và quản lý (`TRAINEE_PROVISIONED`). Không tự tạo hộp thư Google. |

---

### 4. Nhóm 3 — Phỏng vấn

| Hạng mục | Trạng thái | Chi tiết triển khai hiện có |
| --- | --- | --- |
| HR xem lịch phỏng vấn & yêu cầu đổi lịch | Hoàn thành (Real API) | `GET /api/v1/interviews`, `GET /api/v1/interviews/{id}`, trang `/app/hr/interviews` (`InterviewCalendar.tsx`: lọc ngày/trạng thái/nhóm *sắp tới, chờ chấm, đã chấm, quá hạn*, xem hồ sơ, nhãn quá hạn) và khung *Phỏng vấn sắp tới* trên `/app/hr`. |
| `UC3.04`–`UC3.05` HR xếp lại lịch hoặc hủy buổi phỏng vấn | Hoàn thành một phần / Giả lập | `GET /interviews/{id}/slots`, `POST /interviews/{id}/reschedule` (sự kiện lịch mới, link xác nhận mới, email `INTERVIEW_RESCHEDULED`) và `POST /interviews/{id}/cancel` (lý do nội bộ, hồ sơ về `PENDING_HR_REVIEW`, email `INTERVIEW_CANCELLED`); báo người phỏng vấn qua `INTERVIEW_UPDATE_INTERVIEWER` (`manage_service.py`, `ManageInterviewModals.tsx`). Lịch/Meet dùng `SqliteFakeGoogleWorkspace`. |
| Người phỏng vấn xem lịch cá nhân (`/app/interviewer`) | Hoàn thành (Real API) | `GET /api/v1/interviews/mine`, `InterviewerDashboard.tsx`: link Meet, xem hồ sơ, tải CV (`/interviews/{id}/cv`) chỉ với buổi được giao, cảnh báo buổi quá hạn. |
| Nhập kết quả phỏng vấn (`/app/interviewer/evaluations`) | Hoàn thành (Real API) | `POST /api/v1/interviews/{id}/result` (Đạt / Không đạt / Vắng mặt, phiếu chấm theo tiêu chí; bảng `interview_results`, migration `0009`); hồ sơ sang `INTERVIEW_PASSED`/`INTERVIEW_FAILED`, gửi `THANK_YOU` khi không đạt. UI `InterviewerEvaluations.tsx` + `InterviewerEvaluationModal.tsx`; chỉ người phỏng vấn được giao chấm được (07/12), HR chỉ xem kết quả ở lịch HR. |
| Tự chuyển *Chờ kết quả phỏng vấn* & nhắc quá hạn | Hoàn thành (Real API) | Worker `advance_started_interviews` chuyển buổi đã xác nhận qua giờ bắt đầu sang `AWAITING_INTERVIEW_RESULT`; `interviews/reminders.py` gửi email tổng hợp hằng ngày (`INTERVIEW_OVERDUE_DIGEST`) cho HR và người phỏng vấn khi quá hạn xử lý yêu cầu đổi lịch hoặc nhập kết quả. |
| Agent gợi ý câu hỏi phỏng vấn cá nhân hóa | Hoàn thành (Real API) | `GET/POST/PUT /api/v1/interviews/{id}/prep*`, bảng `interview_preps` (migration `0010`). Người phỏng vấn được giao bấm *Gợi ý câu hỏi bằng AI* trong hồ sơ buổi phỏng vấn: LLM sinh 3 nhóm câu hỏi (xác minh dự án, kỹ năng còn thiếu, tình huống) kèm *cần quan sát*, dựa trên CV đã trích xuất, JD và tiêu chí điểm thấp/thiếu bằng chứng; tên, email, SĐT ứng viên được lược bỏ trước khi gửi AI. Lưu ghi chú (khóa lạc quan theo `version`), tạo lại giữ ghi chú; HR chỉ xem. Xem [spec](superpowers/specs/2026-12-02-interview-question-agent-design.md). |
| Agent trích xuất yêu cầu đổi lịch & đề xuất slot | Hoàn thành (Real API) | `POST /api/v1/interviews/{id}/reschedule-suggestions` (chỉ HR, 20 lượt/giờ, không lưu DB): nhóm *Cần xử lý đổi lịch* (`view=reschedule`) trên `/app/hr/interviews`, nút *Gợi ý slot* mở cửa sổ gợi ý. AI đọc `reschedule_note` (đã lược bỏ PII) thành các khung rảnh/bận theo ngày cụ thể và viết nháp lời nhắn; hệ thống quét giờ trống thật của người phỏng vấn (`InterviewScheduler.free_slots`) theo từng ngày ứng viên rảnh rồi xếp top 3 (khớp yêu cầu → giờ trống gần nhất). HR sửa lời nhắn và *Xác nhận đổi lịch* 1 lần bấm; lời nhắn được gửi kèm email `INTERVIEW_RESCHEDULED` (biến `{hr_message}`, migration `0011`). Xem [spec](superpowers/specs/2026-12-02-reschedule-assistant-agent-design.md). |
| Chọn lịch phỏng vấn bằng lịch tháng | Hoàn thành (Real API) | `GET /api/v1/interviews/schedule/month` và `/schedule/day` (chỉ HR, chỉ đọc). Khi *Mời phỏng vấn* và *Xếp lại lịch*, HR thấy lịch tháng của người phỏng vấn: ngày đã có buổi phỏng vấn hoặc lịch bận Google có chấm đỏ (kèm số lịch), ngày cuối tuần/ngày lễ/trước ngày sớm nhất bị làm mờ; bấm một ngày để xem lịch cụ thể (giờ, ứng viên, vị trí, trạng thái) và chọn giờ trống của cả ngày. Việc mời/xếp lịch vẫn qua API cũ (kiểm tra trùng giờ, version). Xem [spec](superpowers/specs/2026-12-02-interview-schedule-calendar-design.md). |

---

### 5. Nhóm 4 — Onboarding & Thử việc

| Hạng mục | Trạng thái | Chi tiết triển khai hiện có |
| --- | --- | --- |
| `UC3.09` HR gửi lời mời thử việc | Hoàn thành (Real API) | `POST /api/v1/applications/{id}/probation-offer` và `/options` (chỉ HR): hồ sơ `INTERVIEW_PASSED`, ngày bắt đầu là ngày làm việc sau hạn phản hồi, 1–180 ngày, địa điểm, quản lý là Trưởng bộ phận cùng phòng ban với tin; link phản hồi + email `PROBATION_OFFER` cùng giao dịch. Khung *Gửi lời mời thử việc* trong chi tiết hồ sơ (`ProbationOfferPanel.tsx`). |
| Quản lý bộ phận: quản lý đợt thử việc, giao task & đánh giá (`/app/manager*`) | Hoàn thành (Real API) | `/api/v1/manager/probations*`, `/api/v1/manager/probation-tasks*` (`task_router.py`): giao/sửa/xóa task (xóa cần lý do), đính kèm tối đa 5 tệp (PDF, DOCX, XLSX, PPTX, PNG, JPEG, ZIP; ≤ 10 MB; quét virus; MinIO bucket riêng `MINIO_PROBATION_BUCKET`), đánh giá Đạt/Không đạt một lần, tổng hợp kết quả, kết luận thử việc từ 5 ngày làm việc trước ngày kết thúc khi không còn bài chờ đánh giá → hồ sơ `PROBATION_PASSED`/`PROBATION_FAILED`, email nhân viên và HR. Bảng `probation_tasks`, `task_submissions` (migration `0017`). |
| Nhân viên thử việc: xem nhiệm vụ & kết quả đánh giá (`/app/trainee*`) | Hoàn thành (Real API) | `/api/v1/trainee/probation`, `PUT /api/v1/trainee/probation-tasks/{id}/submission`: nộp link và/hoặc tệp, cập nhật cho tới khi được đánh giá, đánh dấu nộp muộn, chỉ xem sau khi kết luận. |
| Tài khoản sau kết luận (BR44) | Hoàn thành (Real API) | Đạt → "Chờ Admin xử lý" (suy ra: đợt `PASSED`, tài khoản còn vai trò `PROBATION`, chưa khóa), email Admin `PROBATION_PASSED_ADMIN`; trang `/app/admin/probation-accounts` (`/api/v1/admin/probation-accounts*`): gán vai trò nghiệp vụ mới hoặc khóa với lý do "Hoàn thành thử việc". Không đạt → worker tự khóa sau ngày kết thúc (lý do "Không đạt thử việc"). `POST /api/v1/accounts` và `PUT /api/v1/accounts/{id}/roles` không còn tạo, cấp hay đổi vai trò `PROBATION` (409 `probation_role_managed`); trang Quản lý người dùng bỏ ô vai trò Thử việc. |
| Nhắc hạn hằng ngày (BR60, BR62) | Hoàn thành | Worker (`probation/reminders.py`, mỗi 60 giây, chỉ ngày làm việc sau giờ bắt đầu): quản lý từ 3 ngày làm việc trước ngày kết thúc tới khi kết luận, HR khi quá ngày kết thúc, nhân viên 1 ngày làm việc trước hạn nộp; tối đa một email mỗi loại mỗi người mỗi ngày. |

---

### 6. Nhóm 5 — Quản trị hệ thống (`UC5.01`–`UC5.18`)

| Mã / Hạng mục | Trạng thái | Chi tiết triển khai hiện có |
| --- | --- | --- |
| `UC5.01`–`UC5.03`, `UC5.05`–`UC5.06`, `UC5.08` Quản lý tài khoản, khóa/mở/vô hiệu hóa, gán lại toàn bộ role, gửi lại lời mời | Hoàn thành (Real API) | `/api/v1/accounts*`, `/app/admin/users` (`UserManagement.tsx`). |
| `UC5.04` Cập nhật thông tin tài khoản / phòng ban | Hoàn thành (Real API) | `PATCH /api/v1/accounts/{id}` (chỉ tài khoản nhân viên chưa vô hiệu hóa, khóa lạc quan `expected_updated_at` → 409 `stale_account`), nút *Sửa* trên `/app/admin/users`. Email đúng tên miền, không trùng; đổi email thu hồi mọi phiên, gửi link đặt mật khẩu (hoặc thư mời nếu chưa thiết lập) tới email mới; đổi phòng ban bị chặn khi còn đợt thử việc `ONGOING` (409 `probation_in_progress`). Nhật ký `account.updated` chỉ ghi tên trường đổi và phòng ban trước/sau. Phòng ban: `/api/v1/admin/departments` thêm/đổi tên (không xóa/tắt), trang `/app/admin/departments`. |
| `UC5.07` Cửa sổ đặt lại mật khẩu riêng cho Admin | Chưa làm | Tài khoản Admin do hệ thống công ty quản lý, ngoài phạm vi dự án; Quên mật khẩu không gửi gì cho Admin (vẫn trả lời chung). |
| `UC5.09` Bàn giao công việc chưa hoàn thành khi khóa/đổi role | Chưa làm | Component `WorkHandover.tsx` chưa gắn route và chưa có API bàn giao. |
| `UC5.10` Xem nhật ký kiểm toán | Hoàn thành (Real API) | `GET /api/v1/audit-events`, `/app/admin/logs` (`AuditLogs.tsx`). |
| `UC5.11` Xuất nhật ký kiểm toán (Excel/PDF) | Hoàn thành (Real API) | `GET /api/v1/audit-events/export?format=xlsx\|pdf` theo đúng bộ lọc danh sách; đầu tệp ghi bộ lọc, người xuất, thời điểm; ẩn metadata nghiệp vụ như màn hình; rỗng → 404, quá 50.000 dòng → 422; ghi `audit.exported`. Nút *Xuất Excel/PDF* trên `/app/admin/logs`. |
| `UC5.12`–`UC5.16` Giao diện cấu hình hệ thống (giờ làm việc, ngày lễ, mẫu email, hạn xử lý, ngưỡng AI) | Hoàn thành (Real API) | Trang `/app/admin/settings` (4 thẻ). `GET/PATCH /api/v1/admin/settings`: 12 tham số, khoảng cho phép lấy từ CSDL, khóa lạc quan (409 `stale_settings`), có hiệu lực ngay cho thao tác sau khi lưu. `/api/v1/admin/holidays`: xem theo năm, thêm, xóa; báo số buổi phỏng vấn trùng ngày, không nêu tên ứng viên. `/api/v1/admin/email-templates`: sửa, xem trước, gửi thử cho chính Admin, khôi phục mặc định. Mọi thay đổi ghi nhật ký. Migration `0018` thêm 6 tham số. `GET /api/v1/public/application-policy` cho form nộp hồ sơ biết số tháng lưu; `POST /api/v1/applications` cần `retention_months`, khác cấu hình → 409 `consent_changed`. |
| `UC5.17`–`UC5.18` Đổi mật khẩu & khôi phục mật khẩu | Hoàn thành (Real API) | Đã chạy thật qua link email (thay cho OTP ở `UC5.18` bản gốc). |

---

## Các đầu việc ưu tiên tiếp theo (Gợi ý lộ trình)

1. **Nhóm 4 đã xong (đợt C, D1, D2)**; phễu tuyển dụng vẫn chưa có các mốc thử việc (`probation_stage_available = false`).
2. **Google Calendar thật & hiệu chỉnh Gợi ý việc làm**: đã có adapter MCP (27/12, xem [spec](superpowers/specs/2026-12-27-google-calendar-mcp-design.md)) cho lịch phỏng vấn, link Meet và lịch task thử việc; cần chạy thử với tài khoản Google thật. Chạy thử `UC2.03` với model embedding thật và hiệu chỉnh ngưỡng mức phù hợp.
3. **Hoàn thiện Quản trị & Báo cáo + Dọn kỹ thuật nhỏ**: mở route/API cho `WorkHandover`; bổ sung `expose_headers=["Content-Disposition"]` vào CORS và thống nhất bỏ prefix `/api` trùng lặp ở `backend/src/app/main.py`.

## Bổ sung ngày 2026-12-09: AI Usage cho Admin

- Đã thêm trang `/app/admin/ai-usage` dùng API thật: lịch sử từng lần gọi, token,
  cache, báo cáo theo ngày/tính năng/model/người khởi tạo và cấu hình bảng giá.
- Một ngân sách chung mặc định **100 USD/tháng** theo UTC+7; giữ tiền trước khi
  gọi, quyết toán sau phản hồi, tự chặn khi không đủ ngân sách. Các thay đổi giá
  không tính lại lịch sử; chi phí tạm tính được phân biệt với usage đã biết.
- Worker chờ ngân sách vẫn giữ pending/profile đã đọc, không hao lượt retry do
  chờ và tự tiếp tục khi có ngân sách. Admin không được xem CV/prompt/response
  hoặc kết quả nghiệp vụ qua trang usage.
- Cần migration `0012` và cấu hình capability đã xác minh để bật gọi AI. Xem
  [hướng dẫn vận hành](guides/local-development.md#ai-usage-and-budget).

### Cập nhật 10/12/2026: thông số AI chỉ xem và chấm lại

- Tự đọc giới hạn token từ model provider/proxy, hiển thị nguồn, thời điểm và
  trạng thái trong Admin AI Usage; bỏ các tham số `LLM_BUDGET_*` khỏi cấu hình env.
- HR có thể yêu cầu chấm lại hồ sơ AI thất bại đang chờ duyệt; kiểm tra ngân sách,
  khóa version chống gửi trùng, ghi audit và cập nhật điểm qua worker.
- Giữ lại CV đã parse, ghi chú HR và hạn duyệt hiện có khi chấm lại.
