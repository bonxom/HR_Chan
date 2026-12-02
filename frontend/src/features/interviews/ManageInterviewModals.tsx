import { useId, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useAuth } from "@/features/auth/AuthProvider";
import { describeApplicationError } from "@/features/applications/api";
import { addDays, companyToday, formatCompanyDateTime } from "@/features/applications/format";
import { slotLabel } from "@/features/applications/InvitePanel";
import { ApiError } from "@/shared/services/client";
import { Button } from "@/shared/components/ui/Button";
import { Modal } from "@/shared/components/ui/Modal";
import { showToast } from "@/shared/components/ui/Toast";
import { cancelInterview, getRescheduleSlots, rescheduleInterview } from "./api";
import type { InterviewSummary } from "./types";

const REASON_MAX = 500;
const DEFAULT_RANGE_DAYS = 7;

/** After a change (or a 409 meaning the data is stale) every view of this interview reloads. */
function useRefreshAll(item: InterviewSummary) {
  const queryClient = useQueryClient();
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["interviews"] }),
      queryClient.invalidateQueries({ queryKey: ["interview", item.id] }),
      queryClient.invalidateQueries({ queryKey: ["applications"] }),
      queryClient.invalidateQueries({ queryKey: ["application", item.applicationId] }),
    ]);
}

/** A 409 other than a taken slot means the row is stale: close, report and reload. */
function isStale(error: unknown) {
  return error instanceof ApiError && error.status === 409 && error.code !== "slot_conflict";
}

function Notice({ text }: { text: string | null }) {
  if (!text) return null;
  return (
    <p role="alert" className="p-3 text-sm text-rose-700 bg-rose-50 border border-rose-200 rounded-xl">
      {text}
    </p>
  );
}

function RequestNote({ item }: { item: InterviewSummary }) {
  return (
    <div className="p-3 bg-slate-50 border border-slate-200 rounded-xl space-y-1">
      <p>
        Lịch hiện tại: <span className="font-semibold">{formatCompanyDateTime(item.startAt)}</span> với{" "}
        {item.interviewerName}
      </p>
      {item.rescheduleNote && (
        <p className="text-amber-800">
          Ứng viên xin đổi lịch: <span className="italic">{item.rescheduleNote}</span>
        </p>
      )}
    </div>
  );
}

// Xếp lại lịch: cùng người phỏng vấn, chọn trong khung giờ backend gợi ý; ứng viên xác nhận lại qua link mới.
export function RescheduleModal({ item, onClose }: { item: InterviewSummary; onClose: () => void }) {
  const { authorized } = useAuth();
  const refreshAll = useRefreshAll(item);
  const today = companyToday();
  const [dateFrom, setDateFrom] = useState(today);
  const [dateTo, setDateTo] = useState(addDays(today, DEFAULT_RANGE_DAYS));
  const [range, setRange] = useState<{ dateFrom: string; dateTo: string } | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const messageId = useId();
  const rangeValid = Boolean(dateFrom && dateTo && dateFrom <= dateTo);

  const slotsQuery = useQuery({
    queryKey: ["interview", item.id, "slots", range],
    queryFn: () => authorized((token) => getRescheduleSlots(token, item.id, range!)),
    enabled: range !== null,
    staleTime: 0,
  });

  const mutation = useMutation({
    mutationFn: (startAt: string) =>
      authorized((token) => rescheduleInterview(token, item.id, { startAt, version: item.applicationVersion, message })),
    retry: false,
    onSuccess: () => {
      showToast({ type: "success", message: "Đã xếp lại lịch phỏng vấn." });
      void refreshAll();
      onClose();
    },
    onError: (error) => {
      if (isStale(error)) {
        showToast({ type: "error", message: describeApplicationError(error) });
        void refreshAll();
        onClose();
        return;
      }
      setNotice(describeApplicationError(error));
      if (error instanceof ApiError && error.code === "slot_conflict") {
        setSelected(null);
        void slotsQuery.refetch();
      }
    },
  });

  const findSlots = () => {
    setSelected(null);
    setNotice(null);
    if (range && range.dateFrom === dateFrom && range.dateTo === dateTo) void slotsQuery.refetch();
    else setRange({ dateFrom, dateTo });
  };
  const resetSlots = () => {
    setRange(null);
    setSelected(null);
  };
  const refreshing = slotsQuery.isFetching;
  const canConfirm =
    selected !== null && slotsQuery.isSuccess && !refreshing && slotsQuery.data.some((slot) => slot.startAt === selected);

  return (
    <Modal
      isOpen
      onClose={() => !mutation.isPending && onClose()}
      title={`Xếp lại lịch: ${item.candidateName}`}
      subtitle={item.jobTitle}
      maxWidth="lg"
    >
      <div className="space-y-3 text-xs">
        <Notice text={notice} />
        <RequestNote item={item} />
        <div className="grid grid-cols-2 gap-3">
          <label className="space-y-1">
            <span className="block font-semibold text-slate-700">Từ ngày</span>
            <input
              type="date"
              value={dateFrom}
              onChange={(event) => {
                setDateFrom(event.target.value);
                resetSlots();
              }}
              className="w-full bg-white border border-slate-300 rounded-lg p-2"
            />
          </label>
          <label className="space-y-1">
            <span className="block font-semibold text-slate-700">Đến ngày</span>
            <input
              type="date"
              value={dateTo}
              onChange={(event) => {
                setDateTo(event.target.value);
                resetSlots();
              }}
              className="w-full bg-white border border-slate-300 rounded-lg p-2"
            />
          </label>
        </div>
        {!rangeValid && <p className="text-rose-600">Khoảng ngày không hợp lệ.</p>}
        <Button
          variant="outline"
          size="sm"
          onClick={findSlots}
          disabled={!rangeValid || mutation.isPending}
          leftIcon={<Search className="w-3.5 h-3.5" />}
        >
          Tìm khung giờ
        </Button>

        {range && (
          <div className="space-y-2">
            {slotsQuery.isPending ? (
              <p className="text-slate-500">Đang tìm khung giờ trống...</p>
            ) : slotsQuery.isError ? (
              <p role="alert" className="text-rose-600">
                {describeApplicationError(slotsQuery.error)}
              </p>
            ) : slotsQuery.data.length === 0 ? (
              <p className="text-slate-600">Không có khung giờ trống</p>
            ) : (
              <fieldset className="space-y-1.5">
                <legend className="font-semibold text-slate-700 mb-1">Khung giờ gợi ý (giờ Việt Nam)</legend>
                {refreshing && <p className="text-slate-500">Đang tải lại khung giờ...</p>}
                {slotsQuery.data.map((slot) => (
                  <label key={slot.startAt} className="flex items-center gap-2 cursor-pointer">
                    <input
                      type="radio"
                      name={`reschedule-${item.id}`}
                      value={slot.startAt}
                      checked={selected === slot.startAt}
                      disabled={refreshing || mutation.isPending}
                      onChange={() => setSelected(slot.startAt)}
                    />
                    <span>{slotLabel(slot.startAt, slot.endAt)}</span>
                  </label>
                ))}
              </fieldset>
            )}
          </div>
        )}

        <div className="space-y-1">
          <label htmlFor={messageId} className="block font-semibold text-slate-700">
            Lời nhắn gửi ứng viên (tuỳ chọn)
          </label>
          <textarea
            id={messageId}
            rows={2}
            maxLength={REASON_MAX}
            value={message}
            onChange={(event) => setMessage(event.target.value)}
            className="w-full bg-white border border-slate-300 rounded-lg p-2"
          />
        </div>
        <p className="text-slate-500">
          Ứng viên sẽ nhận email lịch mới kèm link xác nhận mới; link cũ hết hiệu lực.
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose} disabled={mutation.isPending}>
            Đóng
          </Button>
          <Button
            size="sm"
            onClick={() => canConfirm && selected && mutation.mutate(selected)}
            disabled={!canConfirm || mutation.isPending}
            isLoading={mutation.isPending}
          >
            Xác nhận xếp lại
          </Button>
        </div>
      </div>
    </Modal>
  );
}

// Hủy lịch: lý do bắt buộc, chỉ lưu nội bộ; hồ sơ về Chờ HR duyệt.
export function CancelModal({ item, onClose }: { item: InterviewSummary; onClose: () => void }) {
  const { authorized } = useAuth();
  const refreshAll = useRefreshAll(item);
  const [reason, setReason] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const trimmed = reason.trim();
  const valid = trimmed.length > 0 && trimmed.length <= REASON_MAX;

  const mutation = useMutation({
    mutationFn: () =>
      authorized((token) => cancelInterview(token, item.id, { reason: trimmed, version: item.applicationVersion })),
    retry: false,
    onSuccess: () => {
      showToast({ type: "success", message: "Đã hủy lịch phỏng vấn." });
      void refreshAll();
      onClose();
    },
    onError: (error) => {
      if (isStale(error)) {
        showToast({ type: "error", message: describeApplicationError(error) });
        void refreshAll();
        onClose();
        return;
      }
      setNotice(describeApplicationError(error));
    },
  });

  return (
    <Modal
      isOpen
      onClose={() => !mutation.isPending && onClose()}
      title={`Hủy lịch: ${item.candidateName}`}
      subtitle={item.jobTitle}
      maxWidth="lg"
    >
      <div className="space-y-3 text-xs">
        <Notice text={notice} />
        <RequestNote item={item} />
        <label className="block space-y-1">
          <span className="block font-semibold text-slate-700">Lý do hủy (chỉ lưu nội bộ, không gửi ứng viên)</span>
          <textarea
            aria-label="Lý do hủy"
            rows={3}
            value={reason}
            maxLength={REASON_MAX}
            onChange={(event) => setReason(event.target.value)}
            className="w-full bg-white border border-slate-300 rounded-lg p-2"
          />
        </label>
        <p className="text-slate-500">
          Hồ sơ trở về Chờ HR duyệt để mời lại hoặc từ chối. Ứng viên và người phỏng vấn nhận email báo hủy.
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose} disabled={mutation.isPending}>
            Đóng
          </Button>
          <Button
            variant="danger"
            size="sm"
            onClick={() => valid && mutation.mutate()}
            disabled={!valid || mutation.isPending}
            isLoading={mutation.isPending}
          >
            Xác nhận hủy lịch
          </Button>
        </div>
      </div>
    </Modal>
  );
}
