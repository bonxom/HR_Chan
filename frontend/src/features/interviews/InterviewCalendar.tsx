import { useCallback, useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { CalendarClock, CalendarX, ClipboardCheck, Eye, Sparkles } from "lucide-react";
import { useAuth } from "@/features/auth/AuthProvider";
import { describeApplicationError } from "@/features/applications/api";
import { formatCompanyDateTime } from "@/features/applications/format";
import { Badge } from "@/shared/components/ui/Badge";
import { Button } from "@/shared/components/ui/Button";
import { listInterviews } from "./api";
import { InterviewGradingModal, InterviewProfileModal, OUTCOME_LABELS } from "./InterviewerEvaluationModal";
import { CancelModal, RescheduleModal } from "./ManageInterviewModals";
import { RescheduleAssistModal } from "./RescheduleAssistModal";
import type { InterviewPage, InterviewStatus, InterviewSummary, InterviewView } from "./types";

export const PAGE_SIZE = 20;

export const STATUS_LABELS: Record<
  InterviewStatus,
  { label: string; variant: "info" | "success" | "warning" | "danger" | "neutral" }
> = {
  SCHEDULED: { label: "Chờ xác nhận", variant: "info" },
  CONFIRMED: { label: "Đã xác nhận", variant: "success" },
  RESCHEDULE_REQUESTED: { label: "Yêu cầu đổi lịch", variant: "warning" },
  CANCELLED: { label: "Đã hủy", variant: "danger" },
  COMPLETED: { label: "Đã có kết quả", variant: "neutral" },
};

const VIEW_LABELS: Record<InterviewView, string> = {
  upcoming: "Sắp tới",
  to_grade: "Chờ chấm",
  graded: "Đã chấm",
  overdue: "Quá hạn",
  reschedule: "Cần xử lý đổi lịch",
};

/** Red label for an overdue reschedule request or result, with the due time (company time). */
export function OverdueBadge({ item }: { item: InterviewSummary }) {
  if (!item.overdue) return null;
  const text = item.rescheduleDueAt
    ? `Quá hạn xếp lại lịch (hạn ${formatCompanyDateTime(item.rescheduleDueAt)})`
    : `Quá hạn nhập kết quả (hạn ${formatCompanyDateTime(item.resultDueAt)})`;
  return <span className="inline-block mt-1 font-semibold text-rose-700">{text}</span>;
}

export function StatusBadge({ status }: { status: InterviewStatus }) {
  return <Badge variant={STATUS_LABELS[status].variant}>{STATUS_LABELS[status].label}</Badge>;
}

/** Loading, error and empty states shared by the interview lists. */
export function ListState({
  query,
  empty,
  children,
}: {
  query: { isPending: boolean; isError: boolean; error: unknown; data?: InterviewPage; refetch: () => unknown };
  empty: string;
  children: (data: InterviewPage) => React.ReactNode;
}) {
  if (query.isPending) return <p className="p-6 text-sm text-slate-500">Đang tải...</p>;
  if (query.isError || !query.data)
    return (
      <div className="p-6 space-y-3">
        <p className="text-sm text-rose-600">{describeApplicationError(query.error)}</p>
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
          Thử lại
        </Button>
      </div>
    );
  if (query.data.items.length === 0) return <p className="p-6 text-sm text-slate-500">{empty}</p>;
  return <>{children(query.data)}</>;
}

/** After grading or filtering empties the current page, move back to the last page with data. */
export function useClampPage(page: number, total: number | undefined, setPage: (page: number) => void) {
  useEffect(() => {
    if (total === undefined) return;
    const last = Math.max(1, Math.ceil(total / PAGE_SIZE));
    if (page > last) setPage(last);
  }, [page, total, setPage]);
}

export function Pager({ page, total, onPage }: { page: number; total: number | undefined; onPage: (page: number) => void }) {
  const totalPages = total === undefined ? 1 : Math.max(1, Math.ceil(total / PAGE_SIZE));
  return (
    <div className="flex items-center justify-end gap-3 text-xs text-slate-600">
      <span>
        Trang {page} / {totalPages}
      </span>
      <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>
        Trang trước
      </Button>
      <Button variant="outline" size="sm" disabled={total === undefined || page >= totalPages} onClick={() => onPage(page + 1)}>
        Trang sau
      </Button>
    </div>
  );
}

/** "Chấm điểm" when gradable, "Xem kết quả" when graded, nothing otherwise. */
export function GradingAction({ item, onOpen }: { item: InterviewSummary; onOpen: () => void }) {
  if (!item.result && !item.canEnterResult) return null;
  const label = item.result ? "Xem kết quả" : "Chấm điểm";
  return (
    <Button
      variant={item.result ? "outline" : "primary"}
      size="sm"
      onClick={onOpen}
      leftIcon={<ClipboardCheck className="w-3.5 h-3.5" />}
      aria-label={`${label} ${item.candidateName}`}
    >
      {label}
    </Button>
  );
}

export function ResultCell({ item }: { item: InterviewSummary }) {
  if (item.result) return <>{OUTCOME_LABELS[item.result.outcome]}</>;
  // Không dựa vào canEnterResult: HR không chấm được nhưng vẫn cần thấy buổi nào chờ chấm.
  if (item.status === "CONFIRMED" && new Date(item.startAt).getTime() <= Date.now())
    return <span className="font-semibold text-amber-700">Chờ chấm</span>;
  return <>—</>;
}

interface Filters {
  page: number;
  dateFrom: string;
  dateTo: string;
  status: InterviewStatus | "";
  view: InterviewView | "";
}

type Open = {
  item: InterviewSummary;
  kind: "profile" | "grading" | "reschedule" | "cancel" | "assist";
} | null;

// Lịch phỏng vấn của HR: mọi buổi, lọc theo nhóm; xem hồ sơ và kết quả, không chấm thay người phỏng vấn.
export function InterviewCalendar() {
  const { authorized } = useAuth();
  const [filters, setFilters] = useState<Filters>({ page: 1, dateFrom: "", dateTo: "", status: "", view: "" });
  const [open, setOpen] = useState<Open>(null);
  const query = useQuery({
    queryKey: ["interviews", "all", filters],
    queryFn: () =>
      authorized((token) =>
        listInterviews(token, "all", {
          page: filters.page,
          pageSize: PAGE_SIZE,
          dateFrom: filters.dateFrom || undefined,
          dateTo: filters.dateTo || undefined,
          status: filters.status || undefined,
          view: filters.view || undefined,
        }),
      ),
  });
  const update = (patch: Partial<Filters>) => setFilters((current) => ({ ...current, ...patch, page: 1 }));
  const setPage = useCallback((page: number) => setFilters((current) => ({ ...current, page })), []);
  useClampPage(filters.page, query.data?.total, setPage);

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-extrabold text-slate-900">Lịch phỏng vấn</h2>
        <p className="text-xs text-slate-500 mt-1">
          Mọi buổi phỏng vấn của các tin tuyển dụng; xem hồ sơ ứng viên và kết quả chấm điểm.
        </p>
      </div>

      <div className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-wrap gap-3 items-end text-xs">
        <label className="space-y-1">
          <span className="block font-semibold text-slate-600">Từ ngày</span>
          <input
            type="date"
            value={filters.dateFrom}
            onChange={(event) => update({ dateFrom: event.target.value })}
            className="bg-white border border-slate-300 rounded-lg px-3 py-2"
          />
        </label>
        <label className="space-y-1">
          <span className="block font-semibold text-slate-600">Đến ngày</span>
          <input
            type="date"
            value={filters.dateTo}
            onChange={(event) => update({ dateTo: event.target.value })}
            className="bg-white border border-slate-300 rounded-lg px-3 py-2"
          />
        </label>
        <select
          aria-label="Nhóm"
          value={filters.view}
          onChange={(event) => update({ view: event.target.value as InterviewView | "" })}
          className="bg-white border border-slate-300 rounded-lg px-3 py-2"
        >
          <option value="">Tất cả</option>
          {(Object.keys(VIEW_LABELS) as InterviewView[]).map((view) => (
            <option key={view} value={view}>
              {VIEW_LABELS[view]}
            </option>
          ))}
        </select>
        <select
          aria-label="Trạng thái buổi"
          value={filters.status}
          onChange={(event) => update({ status: event.target.value as InterviewStatus | "" })}
          className="bg-white border border-slate-300 rounded-lg px-3 py-2"
        >
          <option value="">Tất cả trạng thái</option>
          {(Object.keys(STATUS_LABELS) as InterviewStatus[]).map((status) => (
            <option key={status} value={status}>
              {STATUS_LABELS[status].label}
            </option>
          ))}
        </select>
      </div>

      <div className="bg-white border border-slate-200 rounded-2xl overflow-hidden">
        <ListState query={query} empty="Không có buổi phỏng vấn nào.">
          {(data) => (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 border-b border-slate-200 text-slate-500 font-semibold">
                  <tr>
                    <th className="py-3 px-5">Thời gian</th>
                    <th className="py-3 px-4">Ứng viên</th>
                    <th className="py-3 px-4">Người phỏng vấn</th>
                    <th className="py-3 px-4">Trạng thái</th>
                    <th className="py-3 px-4">Kết quả</th>
                    <th className="py-3 px-5 text-right">Thao tác</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-slate-700">
                  {data.items.map((item) => (
                    <tr key={item.id}>
                      <td className="py-3 px-5 whitespace-nowrap">{formatCompanyDateTime(item.startAt)}</td>
                      <td className="py-3 px-4">
                        <div className="font-bold text-slate-900">{item.candidateName}</div>
                        <div className="text-slate-500">{item.jobTitle}</div>
                        {item.rescheduleNote && (
                          <div className="mt-1 text-amber-800">Xin đổi lịch: {item.rescheduleNote}</div>
                        )}
                      </td>
                      <td className="py-3 px-4">{item.interviewerName}</td>
                      <td className="py-3 px-4">
                        <StatusBadge status={item.status} />
                        <div>
                          <OverdueBadge item={item} />
                        </div>
                      </td>
                      <td className="py-3 px-4">
                        <ResultCell item={item} />
                      </td>
                      <td className="py-3 px-5">
                        <div className="flex justify-end gap-2">
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => setOpen({ item, kind: "profile" })}
                            leftIcon={<Eye className="w-3.5 h-3.5" />}
                            aria-label={`Xem hồ sơ ${item.candidateName}`}
                          >
                            Xem hồ sơ
                          </Button>
                          <GradingAction item={item} onOpen={() => setOpen({ item, kind: "grading" })} />
                          {item.canManage && (
                            <>
                              {item.status === "RESCHEDULE_REQUESTED" && item.rescheduleNote && (
                                <Button
                                  size="sm"
                                  onClick={() => setOpen({ item, kind: "assist" })}
                                  leftIcon={<Sparkles className="w-3.5 h-3.5" />}
                                  aria-label={`Gợi ý slot ${item.candidateName}`}
                                >
                                  Gợi ý slot
                                </Button>
                              )}
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => setOpen({ item, kind: "reschedule" })}
                                leftIcon={<CalendarClock className="w-3.5 h-3.5" />}
                                aria-label={`Xếp lại lịch ${item.candidateName}`}
                              >
                                Xếp lại lịch
                              </Button>
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => setOpen({ item, kind: "cancel" })}
                                leftIcon={<CalendarX className="w-3.5 h-3.5" />}
                                aria-label={`Hủy lịch ${item.candidateName}`}
                              >
                                Hủy lịch
                              </Button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </ListState>
      </div>

      <Pager page={filters.page} total={query.data?.total} onPage={setPage} />

      {open?.kind === "profile" && <InterviewProfileModal interviewId={open.item.id} onClose={() => setOpen(null)} />}
      {open?.kind === "grading" && <InterviewGradingModal interviewId={open.item.id} onClose={() => setOpen(null)} />}
      {open?.kind === "reschedule" && <RescheduleModal item={open.item} onClose={() => setOpen(null)} />}
      {open?.kind === "cancel" && <CancelModal item={open.item} onClose={() => setOpen(null)} />}
      {open?.kind === "assist" && (
        <RescheduleAssistModal
          item={open.item}
          onClose={() => setOpen(null)}
          onManual={() => setOpen({ item: open.item, kind: "reschedule" })}
        />
      )}
    </div>
  );
}
