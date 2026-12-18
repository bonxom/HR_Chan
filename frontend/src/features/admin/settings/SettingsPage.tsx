import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { SlidersHorizontal } from "lucide-react";
import { Button } from "@/shared/components/ui/Button";
import { useAuth } from "@/features/auth/AuthProvider";
import { describeSettingsError, listSettings } from "../api";
import { EmailTemplates } from "./EmailTemplates";
import { HolidaysPanel } from "./HolidaysPanel";
import { SETTINGS_QUERY_KEY, SettingsForm, type SettingField } from "./SettingsForm";

const SCHEDULE: SettingField[] = [
  {
    key: "working_hours",
    label: "Giờ làm việc",
    hint: "Khung giờ xếp phỏng vấn, từ thứ Hai đến thứ Sáu.",
  },
  {
    key: "interview_duration_minutes",
    label: "Thời lượng phỏng vấn",
    hint: "Áp dụng cho buổi xếp mới; buổi đã xếp giữ nguyên.",
  },
  {
    key: "interview_gap_days",
    label: "Khoảng cách tối thiểu trước phỏng vấn",
    hint: "Số ngày làm việc từ lúc xếp lịch đến buổi phỏng vấn.",
  },
  {
    key: "max_reschedule_requests",
    label: "Số lần ứng viên được xin đổi lịch",
    hint: "Nhập 0 nếu không cho xin đổi lịch.",
  },
];

const DEADLINES: SettingField[] = [
  {
    key: "response_deadline_days",
    label: "Hạn ứng viên phản hồi",
    hint: "Quá hạn được xem là từ chối. Thư đã gửi giữ hạn cũ.",
  },
  {
    key: "hr_review_days",
    label: "Hạn HR xét duyệt",
    hint: "Số ngày làm việc để HR xét một hồ sơ trước khi bị nhắc.",
  },
  {
    key: "otp_ttl_minutes",
    label: "Hiệu lực mã OTP",
    hint: "Áp dụng cho mã gửi sau khi lưu.",
  },
  {
    key: "submission_ttl_hours",
    label: "Thời gian giữ CV tạm",
    hint: "Áp dụng cho CV tải lên sau khi lưu nhưng chưa nộp hồ sơ.",
  },
  {
    key: "talent_pool_months",
    label: "Thời hạn lưu trong kho ứng viên",
    hint: "Hiện trong câu đồng ý ở form nộp hồ sơ. Người đã đồng ý giữ thời hạn cũ.",
  },
  {
    key: "session_idle_minutes",
    label: "Tự đăng xuất khi không thao tác",
    hint: "Áp dụng ngay cho cả các phiên đang đăng nhập.",
  },
];

const AI_LIMITS: SettingField[] = [
  {
    key: "auto_invite_threshold",
    label: "Ngưỡng mời phỏng vấn mặc định",
    hint: "Chỉ dùng cho tin tuyển dụng tạo mới; tin đã có giữ ngưỡng riêng.",
  },
  {
    key: "job_suggestion_limit",
    label: "Số việc làm gợi ý tối đa",
    hint: "Số vị trí AI gợi ý cho ứng viên sau khi tải CV.",
  },
];

const TABS = [
  { id: "schedule", label: "Lịch làm việc", fields: SCHEDULE },
  { id: "deadlines", label: "Thời hạn", fields: DEADLINES },
  { id: "ai", label: "Ngưỡng AI", fields: AI_LIMITS },
  { id: "email", label: "Mẫu email", fields: null },
] as const;

export function SettingsPage() {
  const { authorized } = useAuth();
  const [active, setActive] = useState<(typeof TABS)[number]["id"]>("schedule");
  const settings = useQuery({
    queryKey: SETTINGS_QUERY_KEY,
    queryFn: () => authorized((token) => listSettings(token)),
  });
  const reload = async () => (await settings.refetch()).isSuccess;

  return (
    <div className="space-y-6">
      <div>
        <h2 className="flex items-center gap-2 text-xl font-extrabold text-ink">
          <SlidersHorizontal className="h-5 w-5 text-brand" />
          Cấu hình hệ thống
        </h2>
        <p className="mt-1 text-xs text-ink-muted">
          Giá trị mới có hiệu lực ngay sau khi lưu, cho các thao tác từ lúc đó trở đi.
        </p>
      </div>

      <div role="tablist" aria-label="Nhóm cấu hình" className="flex flex-wrap gap-2">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            id={`settings-tab-${tab.id}`}
            aria-selected={active === tab.id}
            aria-controls={`settings-panel-${tab.id}`}
            onClick={() => setActive(tab.id)}
            className={`cursor-pointer rounded-control px-3.5 py-2 text-xs font-semibold transition-colors ${
              active === tab.id
                ? "bg-brand text-white shadow-sm"
                : "bg-white/70 text-ink-muted hover:bg-white hover:text-ink"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Giữ cả bốn thẻ trong cây để chuyển thẻ không làm mất phần đang sửa. */}
      {TABS.map((tab) => (
        <div
          key={tab.id}
          role="tabpanel"
          id={`settings-panel-${tab.id}`}
          aria-labelledby={`settings-tab-${tab.id}`}
          hidden={active !== tab.id}
        >
          {tab.fields === null ? (
            <EmailTemplates />
          ) : (
            <div className="space-y-6">
              {settings.data ? (
                <SettingsForm fields={tab.fields} items={settings.data} onReload={reload} />
              ) : settings.isError ? (
                <div role="alert" className="flex items-center gap-3 text-sm text-danger-ink">
                  <span>{describeSettingsError(settings.error)}</span>
                  <Button size="sm" variant="outline" onClick={() => void reload()}>
                    Thử lại
                  </Button>
                </div>
              ) : (
                <p className="text-sm text-ink-muted">Đang tải…</p>
              )}
              {tab.id === "schedule" && <HolidaysPanel />}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}
