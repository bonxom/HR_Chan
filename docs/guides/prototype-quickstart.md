# Hướng dẫn nhanh Prototype

Cách chạy và trải nghiệm HR_Chan ở trạng thái hiện tại: backend FastAPI và frontend
React đã nối API thật cho xác thực, quản trị tài khoản, nhật ký kiểm toán, tin
tuyển dụng & tiêu chí, nộp CV/OTP, trích xuất & chấm điểm CV qua LLM trong worker,
xét duyệt & mời phỏng vấn HR, trang phản hồi `/r/{token}` và xem lịch phỏng vấn HR;
các màn hình người phỏng vấn, thử việc và báo cáo vẫn dùng dữ liệu minh họa.

Tài liệu chi tiết: [xác thực](authentication.md),
[phát triển cục bộ](local-development.md), [kiến trúc](../architecture/overview.md),
[hướng dẫn khởi động nhanh gốc](../../README.md#quick-start).

## Yêu cầu

Python 3.12+ với `uv`, Node.js 22.12+ với `pnpm`, Docker và `openssl`.

## 1. Khởi động database và hộp thư

Từ thư mục gốc của repository:

```sh
POSTGRES_PORT=55432 docker compose up -d --wait db
docker compose --profile mail --profile scan up -d
```

Dùng cổng 55432 khi 5432 đã bị chiếm; nếu không thì bỏ `POSTGRES_PORT`.
Mailpit bắt toàn bộ email của hệ thống ngay trên máy; ClamAV (`--profile scan`)
cần có khi thử nộp CV trên cổng ứng viên (lần đầu tải chữ ký có thể mất vài phút).

| URL | Mục đích |
| --- | --- |
| `http://localhost:5173` | Ứng dụng web (cổng ứng viên `/`, workspace `/app`) |
| `http://localhost:8000/docs` | Tài liệu API |
| `http://localhost:8000/health` | Kiểm tra sống (không cần database hay secret) |
| `http://127.0.0.1:8025` | Hộp thư Mailpit (link lời mời, khôi phục, đặt lại) |

## 2. Cấu hình backend

Tạo `backend/.env` từ `backend/.env.example`, đặt `DATABASE_URL` khớp cổng Compose
rồi sinh các secret bắt buộc và thư mục lưu CV theo
[README](../../README.md#1-services-and-configuration) (tối thiểu `JWT_SECRET` và
`LIMITER_SECRET` cho xác thực; bổ sung `OUTBOX_ENCRYPTION_KEY`, `CV_ENCRYPTION_KEY`,
`SUBMISSION_TOKEN_SECRET`, `OTP_SECRET`, `CV_STORAGE_DIR` và khóa test Turnstile
nếu thử luồng ứng tuyển CV):

```sh
cd backend
for name in JWT_SECRET LIMITER_SECRET OUTBOX_ENCRYPTION_KEY CV_ENCRYPTION_KEY \
  SUBMISSION_TOKEN_SECRET OTP_SECRET; do
  printf '%s=%s\n' "$name" "$(openssl rand -base64 48)" >> .env
done
mkdir -p .local/cv
printf 'CV_STORAGE_DIR=%s\n' "$(cd .local/cv && (pwd -W 2>/dev/null || pwd))" >> .env
```

Các cờ phục vụ prototype (giữ `false` khi có dữ liệu thật):

```dotenv
DATABASE_URL=postgresql+asyncpg://hr_chan:local_dev_only@127.0.0.1:55432/hr_chan
FRONTEND_URL=http://localhost:5173
TRUSTED_ORIGINS=["http://localhost:5173"]
CORS_ORIGINS=["http://localhost:5173"]
DEV_SEED_ENABLED=true
DEV_LOGIN_ENABLED=true
SMTP_HOST=localhost
SMTP_PORT=1025
```

API đọc `backend/.env` bất kể thư mục làm việc hiện tại, và chỉ nạp lại khi tiến
trình khởi động lại.

## 3. Chuẩn bị database và tài khoản demo

```sh
cd backend
uv sync --frozen
uv run alembic upgrade head
uv run python -m app.cli seed-email-templates
uv run python -m app.cli seed-dev-accounts
```

`seed-email-templates` nạp mẫu email nghiệp vụ (nên chạy trước khi tạo Admin/gửi
mail). `seed-dev-accounts` tạo (hoặc khôi phục) năm tài khoản `dev.*` với mật khẩu
dùng chung `dev-only-password`, trạng thái `ACTIVE`, kèm phòng ban demo và ngày lễ mẫu.

## 4. Chạy các tiến trình

```sh
# terminal 1 (API)
cd backend && uv run uvicorn app.main:app --reload

# terminal 2 (worker: email outbox, chấm điểm CV, đóng tin, hết hạn link)
cd backend && uv run python -m app.worker

# terminal 3 (Frontend)
cd frontend && pnpm install --frozen-lockfile && pnpm run dev
```

Mở `http://localhost:5173/login`. Nếu cổng 8000/5173 đã bị chiếm, chạy backend với
`--port 8001`, frontend bằng `VITE_PROXY_TARGET=http://127.0.0.1:8001 pnpm dev
--port 5174`, và trỏ `FRONTEND_URL`/`TRUSTED_ORIGINS` sang cổng frontend mới.

## 5. Đăng nhập

Trang đăng nhập hiển thị khối **Đăng nhập nhanh (chỉ môi trường dev)**. Các nút mở
session thật qua `/auth/dev-login` mà không cần mật khẩu, nên đổi mật khẩu tài
khoản fixture cũng không làm hỏng nút.

| Nút | Tài khoản | Đi tới |
| --- | --- | --- |
| Admin | `dev.admin@sis.hust.edu.vn` | `/app/admin/users` |
| HR | `dev.hr@sis.hust.edu.vn` | `/app/hr` |
| Interviewer | `dev.interviewer@sis.hust.edu.vn` | `/app/interviewer` |
| Manager | `dev.manager@sis.hust.edu.vn` | `/app/manager` |
| Trainee | `dev.trainee@sis.hust.edu.vn` | `/app/trainee` |

Vẫn đăng nhập bằng email/mật khẩu được: thử `dev.hr@sis.hust.edu.vn` /
`dev-only-password`, hoặc tự tạo Admin bằng
`uv run python -m app.cli bootstrap-admin --email admin@sis.hust.edu.vn --name 'Initial Administrator'`
rồi hoàn tất lời mời trong Mailpit.

## 6. Những luồng nên thử

- **Phiên đăng nhập:** đăng nhập, mở tab thứ hai, reload cả hai, rồi đăng xuất ở một
  tab — tab còn lại quay về `/login`. Access token chỉ nằm trong bộ nhớ.
- **Phân quyền theo vai trò:** đăng nhập Trainee hoặc Interviewer rồi mở `/app/hr`
  bằng URL; workspace hiển thị bảng từ chối truy cập thay vì nội dung mục đó.
- **Quản trị tài khoản:** với Admin, tạo nhân viên, thay thế toàn bộ vai trò, khóa
  kèm lý do, mở khóa, vô hiệu hóa. Nút tự khóa/tự vô hiệu hóa bị vô hiệu trong UI.
  Khi gửi email thất bại, chỉ tài khoản `PENDING_SETUP`/chờ đặt lại mới có nút gửi lại.
- **Vòng đời mật khẩu:** yêu cầu khôi phục ở `/forgot-password`, mở email mới nhất
  trong Mailpit, đặt mật khẩu mới ở `/set-password`, rồi đăng nhập lại. Tài khoản
  đang khóa phải mở khóa trước; link đã dùng hoặc hết hạn báo lỗi an toàn.
- **Đổi mật khẩu:** `/app/account` chỉ giữ phiên hiện tại và thu hồi các thiết bị khác.
- **Nhật ký kiểm toán:** `/app/admin/logs` liệt kê metadata thật (`auth.login.*`,
  `account.*`, `auth.dev_login`, ...) với bộ lọc hành động/actor/đối tượng và phân
  trang bằng cursor. Không có nội dung CV hay đánh giá.

## 7. Kiểm chứng prototype

### CV Screening and HR Review

Prepare the private CV store, its encryption/signing keys, email templates,
ClamAV and Turnstile using the
[candidate application setup](local-development.md#candidate-applications-and-email-outbox).
Review the target database and apply the additive `application_screening`
migration before starting the API and worker.

Configure the screening provider in `backend/.env` and restart the worker.

```dotenv
BASE_URL=
API_KEY=
MODEL=
SCREENING_INTERVAL_SECONDS=15
SCREENING_BATCH_SIZE=5
LLM_TIMEOUT_SECONDS=10
```

Use a Chat Completions-compatible API root, including its `/v1` path when required.
The worker appends `/chat/completions`. Parser and Scorer share the configured
model. Start the worker from `backend/` with `uv run python -m app.worker`.
See [screening operations](local-development.md#cv-screening-worker) for retry,
lease recovery and missing-configuration behavior.

As HR, create a job at `/app/hr/jobs`, configure criterion weights and per-criterion
`Ngưỡng đạt`, and publish it. A blank mandatory threshold requires manual HR
assessment. Submit a PDF/DOCX through the candidate portal and verify its email
OTP. The new application starts in `SCORING` and enters `PENDING_HR_REVIEW` after
screening, including provider failures.

Open `/app/hr/applications` as HR. Search for the synthetic applicant and open
the review detail. Check the saved criteria version, total against the aggregate
threshold, recommendation, individual scores, weights, mandatory outcomes and
verified CV quotes. Real decision controls show the deferred-workflow message.

### Quality Checks

```sh
cd backend
uv run ruff check .
uv run ruff format --check .
TEST_DATABASE_URL=postgresql+asyncpg://hr_chan:local_dev_only@127.0.0.1:55432/hr_chan_test uv run pytest

cd ../frontend
pnpm run typecheck
pnpm test
pnpm run build
```

Test trình duyệt là tùy chọn, cần backend đang chạy, Mailpit và database riêng; xem
[mục kiểm chứng trong hướng dẫn xác thực](authentication.md#verification).

## Giới hạn

- Các màn hình còn gắn nhãn `MOCK` (Người phỏng vấn, Quản lý bộ phận, Thử việc,
  Báo cáo) vẫn dùng dữ liệu minh họa đóng gói trong ứng dụng, không phải bản ghi
  được API bảo vệ; các luồng Admin, HR tuyển dụng/hồ sơ/lịch phỏng vấn (chỉ đọc),
  cổng ứng viên và `/r/{token}` đã gọi API thật.
- Chấm điểm CV trong worker dùng adapter OpenAI-compatible khi cấu hình
  `BASE_URL`/`API_KEY`/`MODEL` (nếu bỏ trống sẽ đánh dấu `llm_not_configured`
  để HR xét duyệt thủ công), còn lịch Google dùng `SqliteFakeGoogleWorkspace` lưu
  cục bộ; đổi/hủy lịch, chấm kết quả phỏng vấn và thử việc chưa triển khai.
- Các màn hình bàn giao công việc và cấu hình hệ thống cố ý không được định tuyến.
- Đăng nhập nhanh chỉ dành cho dev: khối nút không có trong bản build production và
  route backend trả `404` nếu `DEV_LOGIN_ENABLED` không bật.
- Không có đăng ký công khai, đổi email/loại tài khoản, phục hồi tài khoản đã vô hiệu
  hóa, MFA/SSO, hay kết nối Google Workspace thật.

## Admin: theo dõi AI và ngân sách chung

- Sau migration `0012`, Admin mở **AI Usage** tại `/app/admin/ai-usage`.
- Ngân sách mặc định **100 USD/tháng**, dùng chung cho API và worker; đơn giá ban
  đầu theo DeepSeek Flash. Admin sửa được hạn mức và giá, còn lịch sử giữ nguyên
  đơn giá tại lúc gọi. Đây là chi phí nội bộ, không phải hóa đơn provider.
- Xem input/output token, cache, chi phí đã biết, chi phí tạm tính, tiền đang giữ
  và lịch sử từng lượt. Bộ lọc báo cáo không thay đổi thẻ ngân sách toàn hệ thống.
- Operator cần xác minh cấu hình `LLM_BUDGET_PROFILE` theo
  [hướng dẫn vận hành](local-development.md#ai-usage-and-budget). Mặc định chưa xác
  minh sẽ chặn gọi AI; không tự đổi provider/model đang cấu hình.
- Khi không đủ ngân sách, thao tác AI báo rõ lý do; HR vẫn tạo tin/xếp lịch thủ
  công. Worker giữ hồ sơ pending và chạy tiếp ở lượt quét sau khi có ngân sách.
- Timeout hoặc thiếu usage được hiển thị tạm tính, vẫn chiếm ngân sách. Không xóa
  lịch sử hoặc tự coi chi phí chưa xác định bằng 0. Sang tháng mới tính kỳ mới theo
  UTC+7; lượt đang chạy quyết toán vào tháng ban đầu.

Thông số model trong **Admin → AI Usage** tự lấy từ provider/proxy và chỉ xem;
Admin chỉ sửa ngân sách và đơn giá, không cần khai báo `LLM_BUDGET_*` trong env.
Với hồ sơ AI thất bại còn chờ HR duyệt, mở chi tiết và chọn **Chấm lại bằng AI**.
Điểm tự cập nhật sau khi worker chạy; ghi chú HR và hạn duyệt được giữ nguyên.
