import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Badge } from "@/shared/components/ui/Badge";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { ConfirmDialog } from "@/shared/components/ui/ConfirmDialog";
import { Input, Textarea } from "@/shared/components/ui/Input";
import { Modal } from "@/shared/components/ui/Modal";
import { showToast } from "@/shared/components/ui/Toast";
import { ApiError } from "@/shared/services/client";
import { useAuth } from "@/features/auth/AuthProvider";
import { formatCompanyDateTime } from "@/features/applications/format";
import {
  describeSettingsError,
  listEmailTemplates,
  previewEmailTemplate,
  resetEmailTemplate,
  sendTestEmail,
  updateEmailTemplate,
} from "../api";
import type { EmailTemplate, TemplateContent, TemplatePreview } from "../types";

const QUERY_KEY = ["admin-email-templates"];

const TEMPLATE_LABELS: Record<string, string> = {
  OTP_APPLY: "Mã xác thực nộp hồ sơ",
  REJECT_THANK_YOU: "Cảm ơn và từ chối",
  REVIEW_OVERDUE_DIGEST: "Nhắc HR hồ sơ quá hạn duyệt",
  INTERVIEW_INVITE: "Mời phỏng vấn",
  INTERVIEW_RESCHEDULED: "Đổi lịch phỏng vấn",
  INTERVIEW_CANCELLED: "Hủy phỏng vấn",
  INTERVIEW_UPDATE_INTERVIEWER: "Báo người phỏng vấn thay đổi lịch",
  INTERVIEW_OVERDUE_DIGEST: "Nhắc buổi phỏng vấn quá hạn xử lý",
  INTERVIEW_RESPONSE_HR: "Báo HR phản hồi phỏng vấn",
  RESPONSE_EXPIRED_CANDIDATE: "Báo ứng viên hết hạn phản hồi",
  RESPONSE_EXPIRED_HR: "Báo HR ứng viên hết hạn phản hồi",
  CALENDAR_SYNC_REQUIRED_HR: "Báo HR lịch cần đồng bộ",
  PROBATION_OFFER: "Lời mời thử việc",
  PROBATION_ACCEPTED_ADMIN: "Báo Admin ứng viên nhận thử việc",
  PROBATION_RESPONSE_HR: "Báo HR phản hồi lời mời thử việc",
  TRAINEE_WELCOME: "Chào mừng nhân viên thử việc",
  TRAINEE_PROVISIONED: "Báo đã cấp tài khoản thử việc",
  PROBATION_TASK_ASSIGNED: "Giao nhiệm vụ thử việc",
  PROBATION_PLAN_ASSIGNED: "Giao kế hoạch thử việc",
  PROBATION_TASK_UPDATED: "Cập nhật nhiệm vụ thử việc",
  PROBATION_TASK_SUBMITTED: "Báo quản lý có bài nộp",
  PROBATION_TASK_REVIEWED: "Kết quả đánh giá bài nộp",
  PROBATION_TASK_DUE_REMINDER: "Nhắc nhiệm vụ sắp đến hạn",
  PROBATION_CONCLUDED: "Kết luận thử việc",
  PROBATION_PASSED_ADMIN: "Báo Admin xử lý tài khoản sau thử việc",
  PROBATION_CONCLUSION_REMINDER: "Nhắc kết luận thử việc",
  PROBATION_CONCLUSION_OVERDUE: "Kết luận thử việc quá hạn",
  ACCOUNT_INVITATION: "Mời kích hoạt tài khoản",
  PASSWORD_RECOVERY: "Khôi phục mật khẩu",
  EMAIL_DELIVERY_FAILED: "Báo thư gửi không thành công",
};
const labelOf = (code: string) => TEMPLATE_LABELS[code] ?? code;

/** Giữ thời điểm đọc lúc bắt đầu sửa, để lần tải nền không che mất thay đổi của người khác. */
interface Draft extends TemplateContent {
  expectedUpdatedAt: string;
}

export function EmailTemplates() {
  const { authorized } = useAuth();
  const queryClient = useQueryClient();
  const [selectedCode, setSelectedCode] = useState<string | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [errors, setErrors] = useState<Partial<TemplateContent>>({});
  const [alert, setAlert] = useState<{ message: string; stale: boolean } | null>(null);
  const [preview, setPreview] = useState<TemplatePreview | null>(null);
  const [leavingTo, setLeavingTo] = useState<string | null>(null);
  const [confirmReset, setConfirmReset] = useState(false);

  const templates = useQuery({
    queryKey: QUERY_KEY,
    queryFn: () => authorized((token) => listEmailTemplates(token)),
  });
  const selected = templates.data?.find((item) => item.code === selectedCode);
  const content: TemplateContent = {
    subject: draft?.subject ?? selected?.subject ?? "",
    body: draft?.body ?? selected?.body ?? "",
  };
  const stamp = draft?.expectedUpdatedAt ?? selected?.updatedAt ?? "";
  const isDirty =
    selected !== undefined && (content.subject !== selected.subject || content.body !== selected.body);

  const clearMessages = () => {
    setErrors({});
    setAlert(null);
  };
  const select = (code: string) => {
    setSelectedCode(code);
    setDraft(null);
    clearMessages();
  };
  const edit = (changes: Partial<TemplateContent>) => {
    setDraft({ ...content, expectedUpdatedAt: stamp, ...changes });
    setErrors({});
  };

  const onError = (error: unknown) => {
    const found: Partial<TemplateContent> = {};
    if (error instanceof ApiError && error.status === 422) {
      for (const issue of error.validationIssues ?? []) {
        const field = issue.loc[issue.loc.length - 1];
        if (field === "subject" || field === "body") found[field] = issue.msg;
      }
    }
    setErrors(found);
    if (!found.subject && !found.body) {
      setAlert({
        message: describeSettingsError(error),
        stale: error instanceof ApiError && error.code === "stale_template",
      });
    }
  };
  const replace = (updated: EmailTemplate) => {
    queryClient.setQueryData<EmailTemplate[]>(QUERY_KEY, (items) =>
      items?.map((item) => (item.code === updated.code ? updated : item)),
    );
    setDraft(null);
  };

  const save = useMutation({
    mutationFn: (code: string) => authorized((token) => updateEmailTemplate(token, code, content, stamp)),
    onSuccess: (updated) => {
      replace(updated);
      showToast({ type: "success", message: "Đã lưu mẫu email." });
    },
    onError,
  });
  const reset = useMutation({
    mutationFn: (code: string) => authorized((token) => resetEmailTemplate(token, code, stamp)),
    onSuccess: (updated) => {
      replace(updated);
      showToast({ type: "success", message: "Đã khôi phục nội dung mặc định." });
    },
    onError,
  });
  const showPreview = useMutation({
    mutationFn: (code: string) => authorized((token) => previewEmailTemplate(token, code, content)),
    onSuccess: setPreview,
    onError,
  });
  const sendTest = useMutation({
    mutationFn: (code: string) => authorized((token) => sendTestEmail(token, code, content)),
    onSuccess: () => showToast({ type: "success", message: "Đã gửi thư thử tới email của bạn." }),
    onError,
  });
  const isBusy = save.isPending || reset.isPending || showPreview.isPending || sendTest.isPending;

  const run = (action: { mutate: (code: string) => void }) => {
    if (!selected || isBusy) return;
    clearMessages();
    action.mutate(selected.code);
  };
  const reload = async () => {
    if (!(await templates.refetch()).isSuccess) return;
    setDraft(null);
    clearMessages();
  };

  if (!templates.data) {
    return templates.isError ? (
      <div role="alert" className="flex items-center gap-3 text-sm text-danger-ink">
        <span>{describeSettingsError(templates.error)}</span>
        <Button size="sm" variant="outline" onClick={() => void templates.refetch()}>
          Thử lại
        </Button>
      </div>
    ) : (
      <p className="text-sm text-ink-muted">Đang tải…</p>
    );
  }

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[20rem_minmax(0,1fr)]">
      <Card className="p-2">
        <ul aria-label="Danh sách mẫu email" className="max-h-[36rem] overflow-y-auto">
          {templates.data.map((item) => (
            <li key={item.code}>
              <button
                type="button"
                disabled={isBusy}
                aria-current={item.code === selectedCode ? "true" : undefined}
                onClick={() => {
                  if (item.code === selectedCode) return;
                  if (isDirty) setLeavingTo(item.code);
                  else select(item.code);
                }}
                className={`flex w-full cursor-pointer items-center justify-between gap-2 rounded-control px-3 py-2 text-left text-sm disabled:cursor-not-allowed ${
                  item.code === selectedCode ? "bg-brand-soft text-brand-ink" : "text-ink hover:bg-ink/5"
                }`}
              >
                <span>{labelOf(item.code)}</span>
                {!item.isDefault && (
                  <Badge size="sm" variant="info">
                    Đã sửa
                  </Badge>
                )}
              </button>
            </li>
          ))}
        </ul>
      </Card>

      {!selected ? (
        <Card>
          <p className="text-sm text-ink-muted">Chọn một mẫu để xem và sửa nội dung.</p>
        </Card>
      ) : (
        <Card className="space-y-4">
          <div>
            <h3 className="text-base font-semibold text-ink">{labelOf(selected.code)}</h3>
            <p className="text-xs text-ink-subtle">
              {selected.updatedBy
                ? `Sửa gần nhất: ${selected.updatedBy}, ${formatCompanyDateTime(selected.updatedAt)}`
                : "Chưa có ai sửa."}
            </p>
          </div>
          <Input
            id="template-subject"
            label="Tiêu đề"
            value={content.subject}
            error={errors.subject}
            disabled={isBusy}
            onChange={(event) => edit({ subject: event.target.value })}
          />
          <Textarea
            id="template-body"
            label="Nội dung"
            rows={12}
            value={content.body}
            error={errors.body}
            disabled={isBusy}
            onChange={(event) => edit({ body: event.target.value })}
          />
          <div className="space-y-1.5 text-xs text-ink-muted">
            <p>Biến dùng trong mẫu này, hệ thống tự thay khi gửi:</p>
            <p className="flex flex-wrap gap-1.5">
              {selected.variables.map((name) => (
                <code key={name} className="rounded bg-ink/5 px-1.5 py-0.5 text-ink">
                  {`{${name}}`}
                </code>
              ))}
            </p>
            {selected.secretVariables.length > 0 && (
              <p>Không đặt ở tiêu đề: {selected.secretVariables.join(", ")}.</p>
            )}
          </div>

          {alert && (
            <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-danger-ink">
              <span>{alert.message}</span>
              {alert.stale && (
                <Button type="button" size="sm" variant="outline" onClick={() => void reload()}>
                  Tải lại
                </Button>
              )}
            </div>
          )}

          <div className="flex flex-wrap justify-end gap-2">
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="mr-auto"
              isLoading={reset.isPending}
              disabled={selected.isDefault || isBusy}
              onClick={() => setConfirmReset(true)}
            >
              Khôi phục mặc định
            </Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              isLoading={showPreview.isPending}
              disabled={isBusy}
              onClick={() => run(showPreview)}
            >
              Xem trước
            </Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              isLoading={sendTest.isPending}
              disabled={isBusy}
              onClick={() => run(sendTest)}
            >
              Gửi thử cho tôi
            </Button>
            <Button
              type="button"
              size="sm"
              isLoading={save.isPending}
              disabled={!isDirty || isBusy}
              onClick={() => run(save)}
            >
              Lưu mẫu
            </Button>
          </div>
        </Card>
      )}

      <Modal
        isOpen={preview !== null}
        onClose={() => setPreview(null)}
        title="Xem trước"
        subtitle="Dùng dữ liệu mẫu, chưa lưu."
        maxWidth="2xl"
      >
        {preview && (
          <div className="space-y-3">
            <p className="text-sm text-ink-muted">
              Tiêu đề: <span className="font-semibold text-ink">{preview.subject}</span>
            </p>
            {/* sandbox rỗng: nội dung thư không chạy được script và không chạm tới trang. */}
            <iframe
              title="Xem trước nội dung email"
              sandbox=""
              srcDoc={preview.htmlBody}
              className="h-96 w-full rounded-control border border-line bg-white"
            />
          </div>
        )}
      </Modal>
      <ConfirmDialog
        isOpen={leavingTo !== null}
        title="Bỏ thay đổi chưa lưu?"
        message="Nội dung bạn vừa sửa ở mẫu này sẽ mất nếu chuyển sang mẫu khác."
        confirmLabel="Bỏ thay đổi"
        cancelLabel="Ở lại"
        tone="danger"
        onCancel={() => setLeavingTo(null)}
        onConfirm={() => {
          if (leavingTo) select(leavingTo);
          setLeavingTo(null);
        }}
      />
      <ConfirmDialog
        isOpen={confirmReset}
        title="Khôi phục nội dung mặc định?"
        message="Nội dung hiện tại của mẫu này sẽ bị thay bằng nội dung ban đầu."
        confirmLabel="Khôi phục"
        tone="danger"
        onCancel={() => setConfirmReset(false)}
        onConfirm={() => {
          setConfirmReset(false);
          run(reset);
        }}
      />
    </div>
  );
}
