# Gửi email thật cho demo HR-Chan

## Ba hộp thư và tài khoản trên HR-Chan

| Hộp thư | Cách sử dụng |
| --- | --- |
| `sender.demo@gmail.com` | Chủ sở hữu token OAuth duy nhất, tên hiển thị **HR-Chan**. |
| `company.demo@gmail.com` | Hộp thư chung nhận thư gửi tới các bí danh nội bộ. |
| `candidate@example.com` | Nhập ở form ứng tuyển khi demo. Ứng viên khác vẫn dùng email cá nhân của họ. |

Các địa chỉ `company.demo+admin@gmail.com`, `+hr`, `+interviewer`, `+manager` và `+nv001` trên cùng hộp thư tương ứng với Admin, HR, người phỏng vấn, quản lý phòng ban và nhân viên thử việc. Đăng nhập HR-Chan bằng **toàn bộ địa chỉ kèm dấu +** và mật khẩu của từng tài khoản. Vai trò và quyền nằm trong database. Chủ hộp thư chung có thể đọc thư đặt mật khẩu của tất cả các bí danh, nên chỉ dùng mô hình này trên môi trường demo có kiểm soát.

| Địa chỉ đăng nhập | Quyền trong database | Cách tạo |
| --- | --- | --- |
| `company.demo+admin@gmail.com` | `ADMIN` | Lệnh bootstrap, thiết lập mật khẩu bằng liên kết mời |
| `company.demo+hr@gmail.com` | `EMPLOYEE / HR` | Seed demo hoặc Admin |
| `company.demo+manager@gmail.com` | `EMPLOYEE / DEPT_MANAGER` | Seed demo hoặc Admin |
| `company.demo+interviewer@gmail.com` | `EMPLOYEE / INTERVIEWER` | Seed demo hoặc Admin |
| `company.demo+nv001@gmail.com` | `EMPLOYEE / PROBATION` | Seed demo tạo tài khoản mẫu |
| `company.demo+nvNNN@gmail.com` | `EMPLOYEE / PROBATION` | Tự động khi ứng viên chấp nhận lời mời thử việc |

Đợt thử việc có hồ sơ, quản lý và thời hạn được tạo qua luồng chấp nhận lời mời. Tài khoản thử việc do seed tạo phục vụ kiểm tra đăng nhập. Có thể thêm HR thứ hai bằng địa chỉ `company.demo+hr02@gmail.com` qua màn hình Admin và chọn vai trò HR.

## Tạo quyền gửi Gmail một lần

1. Trong Google Cloud Console, chọn hoặc tạo project cho demo. Vào **APIs & Services → Library**, bật **Gmail API** và **Google Calendar API**.
2. Trong **Google Auth Platform**, khai báo tên ứng dụng, email hỗ trợ và email liên hệ. Ở **Audience**, chọn **External** cho Gmail cá nhân. Khi ứng dụng ở **Testing**, thêm tài khoản gửi vào **Test users**.
3. Ở **Data Access**, thêm `https://www.googleapis.com/auth/gmail.send` và `https://www.googleapis.com/auth/calendar.events`. Ở **Clients**, tạo OAuth client loại **Web application** và thêm chính xác redirect URI `https://developers.google.com/oauthplayground`. Lưu Client ID và Client Secret trong kho bí mật. Nếu token cũ chỉ có quyền Gmail, cần cấp quyền lại với cả hai scope.
4. Mở OAuth Playground chính thức của Google. Trong bánh răng, chọn **Server-side**, **Offline**, **Consent Screen**, bật **Use your own OAuth credentials** rồi nhập client vừa tạo. Cách này dùng callback của Playground cho lần cấp quyền ban đầu.
5. Nhập scope ở bước 3, chọn **Authorize APIs** và đăng nhập đúng **sender.demo@gmail.com**. Chọn **Exchange authorization code for tokens**. Lưu giá trị **Refresh token** cho backend. Hộp thư công ty và ứng viên chỉ nhận thư, không cần cấp quyền.
6. Với consent **External / Testing**, refresh token có scope Gmail thường hết hạn sau **7 ngày**. Nếu gặp `invalid_grant`, kiểm tra tài khoản và client, cấp quyền lại, thay refresh token ở cả API và worker rồi khởi động lại. Nếu vận hành lâu dài, xem yêu cầu xác minh của Google trước khi chuyển ứng dụng sang **In production**. Người dùng vẫn có thể thu hồi quyền sau đó.

Tham khảo [OAuth Playground](https://developers.google.com/oauthplayground/), [vòng đời refresh token](https://developers.google.com/identity/protocols/oauth2#expiration) và [Gmail API gửi thư](https://developers.google.com/workspace/gmail/api/guides/sending).

## Cấu hình localhost

Giữ nguyên các khóa đang dùng trong `backend/.env`. Tạo file từ `.env.example` nếu đây là cài đặt mới. Cập nhật các mục sau. Ba giá trị OAuth trong ví dụ cần thay bằng thông tin vừa lấy.

```dotenv
EMAIL_PROVIDER=gmail-api
MAIL_FROM_ADDRESS=sender.demo@gmail.com
MAIL_FROM_NAME="HR-Chan"
GOOGLE_CLIENT_ID=<client-id>
GOOGLE_CLIENT_SECRET=<client-secret>
GOOGLE_REFRESH_TOKEN=<refresh-token>
CALENDAR_PROVIDER=google
GOOGLE_CALENDAR_ID=<id-lich-chinh-cua-tai-khoan-to-chuc>
EMAIL_PROVISIONING_MODE=gmail-alias
COMPANY_EMAIL_BASE=company.demo@gmail.com
FRONTEND_URL=http://localhost:5173
PUBLIC_BASE_URL=http://localhost:5173
DEV_LOGIN_ENABLED=false
```

`PUBLIC_BASE_URL` là địa chỉ công khai mà người nhận mở trong trình duyệt để phản hồi thư mời. Các đường dẫn đăng nhập và đặt mật khẩu dùng `FRONTEND_URL`. Giữ riêng các bí mật phía backend, bao gồm `OUTBOX_ENCRYPTION_KEY`, `OTP_SECRET`, `LIMITER_SECRET` và `JWT_SECRET`. Kiểm tra PostgreSQL, MinIO, ClamAV, Turnstile và các khóa còn lại theo [hướng dẫn cài đặt của dự án](../README.md).

Các tên biến trên khớp với source hiện tại. `MAIL_FROM_ADDRESS` và `MAIL_FROM_NAME` cấu hình người gửi. `EMAIL_PROVIDER` chọn dịch vụ gửi, `EMAIL_PROVISIONING_MODE` chọn quy tắc email nội bộ. Email ứng viên được nhập tại form ứng tuyển. Backend mặc định chạy cổng 8000, frontend chạy cổng 5173. Cấu hình website khác origin dùng `VITE_API_BASE_URL` ở frontend cùng `CORS_ORIGINS` và `TRUSTED_ORIGINS` ở backend.

Dùng database demo riêng nếu muốn toàn bộ thông báo chỉ đến ba hộp thư đã chọn. Với database hiện có, các tài khoản HR và người nhận cũ vẫn có thể nhận thông báo nghiệp vụ. Seed alias giữ nguyên ID, quyền, trạng thái và mật khẩu của những tài khoản đó.

Trong thư mục `backend`, kiểm tra `DATABASE_URL` trỏ đúng database demo, sau đó chạy:

```sh
uv sync --frozen
uv run alembic upgrade head
uv run python -m app.cli seed-email-templates
```

Trên database demo mới, chạy `uv run python -m app.cli bootstrap-admin --email company.demo+admin@gmail.com --name "Demo Admin"` sau khi seed mẫu thư. Bật worker, mở thư mời trong hộp thư công ty rồi dùng liên kết để đặt mật khẩu Admin. Nếu database đã có Admin, dùng tài khoản Admin hiện có.

Tiếp theo bật tạm `DEV_SEED_ENABLED=true`, chạy `uv run python -m app.cli seed-dev-accounts` rồi tắt lại. Seed yêu cầu Admin đã tồn tại và tạo các alias nhân viên còn thiếu. Dùng **Quên mật khẩu** cho từng alias nhân viên để đặt mật khẩu riêng. Admin cũng có thể tạo nhân sự và gán vai trò qua màn hình quản trị.

Chạy `uv run uvicorn app.main:app --reload` và `uv run python -m app.worker` trong hai terminal tại `backend`. Trong `frontend`, chạy `pnpm install --frozen-lockfile` rồi `pnpm run dev`. Worker xử lý thư đã xếp hàng. Trước khi bật gửi thật trên bản sao database, kiểm tra người nhận của các thư đang chờ và các thông báo định kỳ.

## Gửi thử có chủ đích

Chỉ chạy lệnh này khi muốn thực sự gửi một thư đến hộp thư demo. Mẫu thư có dữ liệu minh họa. Để xác thực OTP, phải yêu cầu một mã mới từ chính luồng nghiệp vụ.

```sh
uv run python -m app.cli send-test-email --to company.demo+hr@gmail.com --template APPLICATION_RECEIVED
```

Kiểm tra CLI trả về `sent` cùng `simulated: false`. Mở Gmail công ty, kiểm tra cả Spam, đối chiếu **From**, địa chỉ **To** đầy đủ và tiếng Việt. Gmail API chấp nhận yêu cầu gửi và thư thực sự xuất hiện ở hộp thư nhận là hai mốc cần kiểm tra riêng.

## Chạy thử một vòng tuyển dụng

1. Đăng nhập bằng alias HR, tạo tin tuyển dụng thuộc phòng có quản lý. Mở cổng ứng viên trong cửa sổ riêng, nộp CV bằng email trường. Đọc mã trực tiếp từ hộp thư ứng viên rồi nhập vào form. Thử lại với mã sai hoặc hết hạn để kiểm tra việc từ chối.
2. Theo dõi trạng thái hồ sơ sau khi worker xử lý. HR mời phỏng vấn, ứng viên mở link trong thư và xác nhận. Kiểm tra sự kiện xuất hiện trên lịch tài khoản tổ chức và link Meet trong thư mở đúng phòng. Người tổ chức cần tham gia để kiểm tra việc nhận người ngoài vào phòng. Với hồ sơ thử riêng, kiểm tra đổi lịch tạo phòng mới, sự kiện cũ được hủy, rồi kiểm tra hủy lịch. Lỗi Google không được trả link minh họa.
3. Người phỏng vấn ghi kết quả đạt. HR gửi lời mời thử việc, chọn quản lý và ngày bắt đầu. Ứng viên đồng ý qua link. Kiểm tra thư gửi tới địa chỉ cá nhân có họ tên, alias được cấp, phòng, vị trí, ngày bắt đầu và hai đường dẫn.
4. Mở lại link vừa dùng. Kiểm tra vẫn chỉ có một tài khoản và một đợt thử việc. Hậu tố `nvNNN` đến từ sequence PostgreSQL và có thể có khoảng trống. Nếu seed đã chiếm `nv001`, hệ thống cấp số trống tiếp theo.
5. Mở **Quên mật khẩu**, nhập đầy đủ alias mới. Đọc OTP trong hộp thư công ty và kiểm tra trường **To**. Đặt mật khẩu, đăng nhập bằng alias vừa cấp rồi kiểm tra chỉ thấy quyền nhân viên thử việc. Dùng tài khoản quản lý giao task, cập nhật task và đánh giá kết quả; đối chiếu thư của từng vai trò.
6. Để chạy tự động, dùng database test riêng đã migrate, đặt `TEST_DATABASE_URL` cho terminal test và dùng `uv run pytest`. Test database dọn dữ liệu giữa các ca. Không trỏ biến này tới database demo chứa hồ sơ cần giữ. Unit test Gmail dùng HTTP mô phỏng.

OTP đặt mật khẩu dùng thời hạn `otp_ttl_minutes` trong cấu hình hệ thống. Gửi lại tuân theo `EMAIL_MIN_INTERVAL_SECONDS` và `EMAIL_HOURLY_LIMIT`. Sau năm lần nhập sai, mã bị vô hiệu. Mã được gắn với tài khoản, mục đích, trạng thái thông tin đăng nhập và bản ghi gửi thư. Khi thư vẫn chờ hoặc gửi lỗi, mã chưa thể dùng. Gửi lại tạo mã mới, vì vậy hãy dùng thư mới nhất trong hộp thư chung.

## Database và quay lại phiên bản trước

Migration `0021` thêm sequence `trainee_alias_number`. Migration `0022` thêm cột nullable `otp_codes.delivery_id` liên kết với `email_outbox`. Các tài khoản và mã OTP cũ được giữ lại. Mẫu `APPLICATION_RECEIVED`, `TRAINEE_ALIAS_CREATED` và `OTP_PASSWORD` được thêm qua seed mẫu thư, giữ nội dung mẫu đã chỉnh sửa.

Nếu cần quay lại phiên bản trước, dừng API và worker, sao lưu database cùng các khóa cấu hình, rồi dùng bản code còn chứa hai migration để chạy `uv run alembic downgrade 0020` trên đúng database cần rollback. Lệnh này bỏ cột theo dõi gửi OTP và sequence mới. Sau đó khôi phục image/code và cấu hình tương thích. Tài khoản, hồ sơ và đợt thử việc đã tạo vẫn được giữ lại. Admin có thể khóa các tài khoản demo qua giao diện nếu cần ngừng sử dụng. Thư đã gửi vẫn nằm trong hộp thư người nhận.

## Phạm vi kiểm thử

| Trường hợp yêu cầu | Bộ test bảo vệ hành vi |
| --- | --- |
| TC01–TC03, OTP ứng viên và mã sai/hết hạn | `test_apply_otp.py`, `test_applications_submit.py` |
| TC04–TC05, mời phỏng vấn và thử việc | `test_interview_invitation.py`, `test_probation_offer.py` |
| TC06–TC08, sinh alias và xác nhận lặp | `test_demo_alias_allocation.py`, `test_probation_offer.py` |
| TC09–TC11, OTP alias, đặt mật khẩu và đăng nhập | `test_alias_password_otp.py`, `pages.test.tsx` |
| TC12, phân quyền theo database | `test_account_admin.py`, `test_auth_http.py`, `guards.test.tsx` |
| TC13–TC14, lỗi Gmail và refresh token | `test_gmail_api.py`, `test_notification_service.py` |
| TC15, URL email trên môi trường triển khai | `test_notification_cli.py`, `test_probation_offer.py` |
| TC16–TC18, giữ dấu +, cách ly OTP và BR39 | `test_demo_company_alias.py`, `test_alias_password_otp.py` |
| TC19, quyết định đã ghi khi gửi lỗi | Các test outbox trong `test_notification_service.py`, `test_account_outbox.py` |
| TC20, đồng thời cấp email và chấp nhận lời mời | `test_probation_offer.py` |

`test_email_demo_migrations.py` kiểm tra dữ liệu cũ qua upgrade/downgrade. `test_password_otp_contract.py` kiểm tra response lỗi không trả lại mã và mật khẩu đã nhập.

## Deploy và xử lý sự cố

- Theo [hướng dẫn deploy](guides/deployment.md), cấu hình biến backend cho cả service `backend` và `worker`. Trong cấu hình Compose của repo, cả hai đọc `<DEPLOY_PATH>/backend/.env`. Dùng kho secrets của nền tảng nếu deploy theo cách khác. Duy trì worker chạy thường trực và cho phép kết nối HTTPS ra Google.
- Đặt `FRONTEND_URL` và `PUBLIC_BASE_URL` thành **origin HTTPS công khai của frontend**. Cập nhật `TRUSTED_ORIGINS`, `CORS_ORIGINS` và `COOKIE_SECURE=true` theo cấu hình triển khai. Callback Playground chỉ dùng khi cấp lại quyền; backend sử dụng refresh token khi chạy trên cloud.
- Sao lưu database, kiểm tra đúng môi trường, chạy migration và seed mẫu thư rồi tạo lại API và worker để nạp secrets mới. Giữ phiên bản code, cấu hình và database tương thích khi rollback. Tắt alias bằng `EMAIL_PROVISIONING_MODE=domain` sẽ ảnh hưởng các lần cấp tài khoản tiếp theo; tài khoản, lịch sử và email đã gửi vẫn tồn tại.
- Thiếu thông tin OAuth hoặc sai Client ID/Client Secret thì sửa cấu hình. Nếu API báo thiếu quyền, kiểm tra Gmail API đã bật và token được cấp đúng scope. Khi gặp quota, chờ hạn mức phục hồi và kiểm tra trạng thái hàng đợi trước khi gửi thử lại. Khi timeout sau lúc gửi, kiểm tra hộp thư nhận trước để hạn chế gửi trùng. Xem [các lỗi Gmail API](https://developers.google.com/workspace/gmail/api/guides/handle-errors).
- Khi chuyển sang Google Workspace, dùng `EMAIL_PROVISIONING_MODE=domain` với `ALLOWED_EMAIL_DOMAINS` chứa tên miền doanh nghiệp. Quy trình Admin hiện có nhận địa chỉ thật để cấp tài khoản HR-Chan. Việc tạo mailbox Workspace thực tế cần quy trình quản trị Workspace riêng hoặc tích hợp Directory API và cấp license. Calendar/Meet dùng một tài khoản tổ chức có quyền tạo phòng; mỗi alias demo vẫn là danh tính HR-Chan, không có lịch Google độc lập.

Các mã lỗi như `gmail_400`, `gmail_401` hoặc `gmail_403` cần kiểm tra credentials và quyền. `gmail_quota`, `gmail_429`, `gmail_5xx`, `gmail_timeout` và `gmail_connection` được đưa về cơ chế retry hữu hạn của outbox. `gmail_5xx` ở đây chỉ nhóm mã, ví dụ mã thực tế `gmail_503`. Google có thể đã nhận thư ngay trước một timeout, nên vẫn có khả năng gửi trùng khi retry. Message-ID ổn định hỗ trợ đối soát.

## Báo cáo thay đổi mã nguồn

### Kết quả kiểm thử ngày 27/12/2026

| Kiểm tra đã chạy | Kết quả thực tế |
| --- | --- |
| Lượt đầy đủ backend trên PostgreSQL riêng | 1.818 đạt, 3 lỗi, 5 bỏ qua |
| Chạy lại API/schema, migration và các luồng liên quan sau sửa | 95 đạt |
| Hai test CV migration chạy trong Linux cô lập mạng | 2 đạt |
| Toàn bộ frontend Vitest | 448 đạt, 60 file test |
| Chạy lại giao diện xác thực sau chỉnh sửa cuối | 17 đạt |
| Ruff lint và format | Đạt |
| Build gói backend và frontend production | Đạt |

Ba lỗi trong lượt backend đầy đủ gồm hai kỳ vọng API/schema cũ và một test cần quyền symbolic link mà Windows hiện tại thiếu. Hai kỳ vọng đã được cập nhật cho endpoint OTP và cột mới, rồi kiểm tra lại trong nhóm 95 ca đạt. Test symbolic link đã đạt trên Linux. Năm ca bỏ qua cần các dịch vụ Mailpit/MinIO thật. Các lần chạy sau tập trung vào những lỗi đã sửa và phần thay đổi cuối.

Frontend build còn cảnh báo bundle lớn hơn 500 kB. Bộ test backend hiện có cảnh báo deprecation từ thư viện và cảnh báo khóa ngắn trong một test chủ đích kiểm tra thuật toán bị từ chối.

Gmail và Calendar/Meet có test HTTP mô phỏng. Việc cấp quyền OAuth, gửi/nhận thư thật, mở Meet và hoạt động trên cloud cần xác nhận sau khi chủ tài khoản nhập credentials. Migration `0023` cần được áp dụng trên đúng database sau khi sao lưu và kiểm tra; không suy ra migration mới đã chạy từ các kết quả kiểm thử phiên bản trước.

## Calendar/Meet thật và lịch mô phỏng cũ

Trong Google Calendar của tài khoản cấp OAuth, mở **Settings → Settings for my calendars → Integrate calendar** và sao chép **Calendar ID** của lịch chính vào `GOOGLE_CALENDAR_ID`. Không dùng chữ `primary`: hệ thống lưu ID cụ thể để tác vụ phục hồi không trỏ nhầm lịch nếu đổi tài khoản OAuth. API và worker phải dùng cùng cấu hình.

Mỗi cuộc phỏng vấn có sự kiện và Meet riêng. Sự kiện do HR-Chan tạo chỉ chặn giờ của interviewer được phân công; sự kiện bận khác trên lịch tổ chức chặn tất cả interviewer. Hệ thống không đọc lịch cá nhân của từng alias. Thư mời và phản hồi do HR-Chan gửi; phiên bản này không thêm Google attendees hoặc tự đưa sự kiện vào lịch Google của ứng viên.

`CALENDAR_PROVIDER=disabled` là mặc định và trả lỗi khi cần truy cập lịch. `fake` chỉ dùng cho phát triển có chủ đích. Dữ liệu cũ được migration đánh dấu mô phỏng, giữ nguyên để đối chiếu và ẩn nút Meet giả. HR có thể đổi lịch một cuộc phỏng vấn còn hợp lệ để tạo sự kiện thật. Không tự chuyển lịch cũ, gửi lại thư hoặc xóa file SQLite khi khởi động.

Khi tạo phòng chưa xong hoặc Google lỗi, lời mời không được ghi nhận thành công. Bảng `calendar_operations` giữ dấu vết tạo và hủy để worker kiểm tra lại sau lỗi mạng/khởi động lại. Không đổi tài khoản tổ chức khi còn tác vụ chờ; khôi phục cấu hình đúng lịch nếu gặp lỗi quyền hoặc sai lịch. Thư đã gửi trước đây không thể tự đổi link: cần gửi lịch mới qua thao tác HR.

Tham khảo API [đọc sự kiện](https://developers.google.com/workspace/calendar/api/v3/reference/events/list) và [tạo sự kiện/Meet](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert). Chỉ coi demo hoàn tất khi đã kiểm tra thư nhận, vào phòng Meet, đổi lịch và hủy sự kiện trên tài khoản thật.

Trước thay đổi, dịch vụ gửi thư hỗ trợ SMTP và mô phỏng. Cấp tài khoản thử việc được Admin thực hiện với địa chỉ công ty nhập thủ công. Khôi phục mật khẩu nhân viên dùng liên kết trong email.

Sau thay đổi, Gmail API trở thành provider HTTPS dùng chung cho các luồng gửi hiện có. Chế độ Gmail Alias tự cấp tài khoản khi chấp nhận lời mời, gửi thông tin đến email cá nhân và cho nhân viên đặt mật khẩu qua OTP gửi đến alias. Hàng đợi vẫn ghi trạng thái PENDING, SENT hoặc FAILED cùng số lần thử và mã lỗi.

### File mới

- `backend/alembic/versions/0023_trainee_alias_number.py`
- `backend/alembic/versions/0024_password_otp_delivery.py`
- `backend/src/app/integrations/email/gmail.py`
- `backend/src/app/modules/auth/recovery_otp.py`
- `backend/tests/integration/test_alias_password_otp.py`
- `backend/tests/integration/test_email_demo_migrations.py`
- `backend/tests/unit/test_demo_alias_allocation.py`
- `backend/tests/unit/test_demo_company_alias.py`
- `backend/tests/unit/test_gmail_api.py`
- `backend/tests/unit/test_password_otp_contract.py`
- `docs/EMAIL_DEMO_SETUP.md`
- `docs/superpowers/plans/2026-12-25-email-demo.md`
- `docs/superpowers/specs/2026-12-25-email-demo-design.md`

### File đã sửa

- `.gitignore`
- `README.md`
- `backend/.env.example`
- `backend/src/app/cli.py`
- `backend/src/app/core/config.py`
- `backend/src/app/core/exceptions.py`
- `backend/src/app/core/otp/models.py`
- `backend/src/app/integrations/email/client.py`
- `backend/src/app/integrations/email/message.py`
- `backend/src/app/integrations/email/service.py`
- `backend/src/app/modules/accounts/rules.py`
- `backend/src/app/modules/accounts/service.py`
- `backend/src/app/modules/applications/service.py`
- `backend/src/app/modules/auth/router.py`
- `backend/src/app/modules/auth/schemas.py`
- `backend/src/app/modules/auth/service.py`
- `backend/src/app/modules/notifications/samples.py`
- `backend/src/app/modules/notifications/schemas.py`
- `backend/src/app/modules/notifications/seeds.py`
- `backend/src/app/modules/probation/provisioning_service.py`
- `backend/src/app/modules/responses/probation_handler.py`
- `backend/tests/integration/test_api.py`
- `backend/tests/integration/test_applications_schema.py`
- `backend/tests/integration/test_applications_submit.py`
- `backend/tests/integration/test_apply_mailpit.py`
- `backend/tests/integration/test_dev_seed.py`
- `backend/tests/integration/test_notification_cli.py`
- `backend/tests/integration/test_notification_service.py`
- `backend/tests/integration/test_probation_offer.py`
- `docs/README.md`
- `docs/architecture/overview.md`
- `docs/guides/authentication.md`
- `frontend/src/features/admin/UserManagement.tsx`
- `frontend/src/features/auth/LoginPage.tsx`
- `frontend/src/features/auth/RecoveryPage.tsx`
- `frontend/src/features/auth/api.ts`
- `frontend/src/features/auth/guards.test.tsx`
- `frontend/src/features/auth/pages.test.tsx`
