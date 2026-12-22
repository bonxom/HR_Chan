import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { ConfirmDialog } from "@/shared/components/ui/ConfirmDialog";
import { Input } from "@/shared/components/ui/Input";
import { showToast } from "@/shared/components/ui/Toast";
import { ApiError } from "@/shared/services/client";
import { useAuth } from "@/features/auth/AuthProvider";
import { COMPANY_TIME_ZONE, formatCompanyTime } from "@/features/applications/format";
import { createHoliday, deleteHoliday, describeSettingsError, listHolidays } from "../api";
import type { Holiday, HolidayCreated } from "../types";

/** "2026-12-15" theo giờ công ty. */
const companyToday = () => new Date().toLocaleDateString("en-CA", { timeZone: COMPANY_TIME_ZONE });
const plainDate = (iso: string) => iso.split("-").reverse().join("/");

export function HolidaysPanel() {
  const { authorized } = useAuth();
  const queryClient = useQueryClient();
  const [year, setYear] = useState(() => Number(companyToday().slice(0, 4)));
  const [draft, setDraft] = useState<Holiday>({ date: "", name: "" });
  const [errors, setErrors] = useState<{ date?: string; name?: string }>({});
  const [alert, setAlert] = useState<string | null>(null);
  const [affected, setAffected] = useState<HolidayCreated | null>(null);
  const [deleting, setDeleting] = useState<Holiday | null>(null);

  const holidays = useQuery({
    queryKey: ["admin-holidays", year],
    queryFn: () => authorized((token) => listHolidays(token, year)),
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["admin-holidays"] });

  const create = useMutation({
    mutationFn: (holiday: Holiday) => authorized((token) => createHoliday(token, holiday)),
    onSuccess: (created) => {
      setDraft({ date: "", name: "" });
      setYear(Number(created.date.slice(0, 4)));
      setAffected(created.affectedCount > 0 ? created : null);
      void refresh();
      showToast({ type: "success", message: `Đã thêm ngày nghỉ ${plainDate(created.date)}.` });
    },
    onError: (error) => {
      const found: { date?: string; name?: string } = {};
      if (error instanceof ApiError && error.status === 422) {
        for (const issue of error.validationIssues ?? []) {
          const field = issue.loc[issue.loc.length - 1];
          if (field === "date" || field === "name") found[field] = issue.msg;
        }
      }
      setErrors(found);
      if (!found.date && !found.name) setAlert(describeSettingsError(error));
    },
  });
  const remove = useMutation({
    mutationFn: (holiday: Holiday) => authorized((token) => deleteHoliday(token, holiday.date)),
    onSuccess: (_result, holiday) => {
      if (affected?.date === holiday.date) setAffected(null);
      showToast({ type: "success", message: `Đã xóa ngày nghỉ ${plainDate(holiday.date)}.` });
    },
    onError: (error) => setAlert(describeSettingsError(error)),
    onSettled: () => void refresh(),
  });

  const submit = () => {
    if (create.isPending) return;
    const name = draft.name.trim();
    const found = {
      date: draft.date ? undefined : "Vui lòng chọn ngày.",
      name: name ? undefined : "Vui lòng nhập tên ngày nghỉ.",
    };
    setErrors(found);
    setAlert(null);
    if (!found.date && !found.name) create.mutate({ date: draft.date, name });
  };

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-ink">Ngày nghỉ của công ty</h3>
          <p className="text-xs text-ink-muted">Không xếp phỏng vấn và không tính vào hạn theo ngày làm việc.</p>
        </div>
        <div className="flex items-center gap-2">
          <Button type="button" size="sm" variant="ghost" aria-label="Năm trước" onClick={() => setYear(year - 1)}>
            <ChevronLeft className="h-4 w-4" />
          </Button>
          <span className="text-sm font-semibold text-ink">{year}</span>
          <Button type="button" size="sm" variant="ghost" aria-label="Năm sau" onClick={() => setYear(year + 1)}>
            <ChevronRight className="h-4 w-4" />
          </Button>
        </div>
      </div>

      <form
        noValidate
        className="grid items-start gap-3 sm:grid-cols-[11rem_minmax(0,1fr)_auto]"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <Input
          id="holiday-date"
          type="date"
          label="Ngày nghỉ"
          min={companyToday()}
          value={draft.date}
          error={errors.date}
          onChange={(event) => setDraft({ ...draft, date: event.target.value })}
        />
        <Input
          id="holiday-name"
          label="Tên ngày nghỉ"
          maxLength={150}
          value={draft.name}
          error={errors.name}
          onChange={(event) => setDraft({ ...draft, name: event.target.value })}
        />
        <Button type="submit" className="sm:mt-[26px]" isLoading={create.isPending}>
          Thêm ngày nghỉ
        </Button>
      </form>

      {alert && (
        <p role="alert" className="text-sm text-danger-ink">
          {alert}
        </p>
      )}
      {affected && (
        <p role="status" className="rounded-control bg-warning-soft px-3 py-2 text-sm text-warning-ink">
          Ngày {plainDate(affected.date)} đang có {affected.affectedCount} buổi phỏng vấn, bắt đầu lúc{" "}
          {affected.affectedStartTimes.map(formatCompanyTime).join(", ")}. Các buổi này được giữ nguyên; hãy báo HR
          xếp lại nếu cần.
        </p>
      )}

      {holidays.isLoading && <p className="text-sm text-ink-muted">Đang tải…</p>}
      {holidays.isError && (
        <p role="alert" className="text-sm text-danger-ink">
          {describeSettingsError(holidays.error)}
        </p>
      )}
      {holidays.data?.length === 0 && <p className="text-sm text-ink-muted">Chưa có ngày nghỉ nào.</p>}
      {holidays.data && holidays.data.length > 0 && (
        <ul className="divide-y divide-line/80">
          {holidays.data.map((holiday) => (
            <li key={holiday.date} className="flex items-center justify-between gap-3 py-2 text-sm">
              <span className="w-24 shrink-0 font-semibold text-ink">{plainDate(holiday.date)}</span>
              <span className="min-w-0 flex-1 break-words text-ink-muted">{holiday.name}</span>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                aria-label={`Xóa ngày nghỉ ${plainDate(holiday.date)}`}
                disabled={remove.isPending}
                onClick={() => setDeleting(holiday)}
              >
                Xóa
              </Button>
            </li>
          ))}
        </ul>
      )}

      <ConfirmDialog
        isOpen={deleting !== null}
        title="Xóa ngày nghỉ"
        message={deleting ? `Xóa ${deleting.name} (${plainDate(deleting.date)}) khỏi danh sách?` : ""}
        confirmLabel="Xóa"
        tone="danger"
        onCancel={() => setDeleting(null)}
        onConfirm={() => {
          if (deleting) {
            setAlert(null);
            remove.mutate(deleting);
          }
          setDeleting(null);
        }}
      />
    </Card>
  );
}
