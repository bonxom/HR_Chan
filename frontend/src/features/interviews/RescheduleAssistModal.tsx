import { describeAiUsageError } from "@/shared/utils/aiUsageError";
import { useEffect, useId, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, Sparkles } from "lucide-react";
import { useAuth } from "@/features/auth/AuthProvider";
import { describeApplicationError } from "@/features/applications/api";
import { slotLabel } from "@/features/applications/InvitePanel";
import { ApiError } from "@/shared/services/client";
import { Badge } from "@/shared/components/ui/Badge";
import { Button } from "@/shared/components/ui/Button";
import { Modal } from "@/shared/components/ui/Modal";
import { showToast } from "@/shared/components/ui/Toast";
import { describePrepError, rescheduleInterview, suggestReschedule } from "./api";
import type { InterviewSummary, RescheduleWindow, SlotMatch } from "./types";

const MESSAGE_MAX = 500;
const WEEKDAYS = ["CN", "T2", "T3", "T4", "T5", "T6", "T7"];
const MATCH: Record<SlotMatch, { label: string; variant: "success" | "neutral" | "warning" }> = {
  preferred: { label: "Khớp yêu cầu", variant: "success" },
  neutral: { label: "Giờ trống sớm nhất", variant: "neutral" },
  fallback: { label: "Gần nhất (ngoài khung)", variant: "warning" },
};

export function windowLabel(window: RescheduleWindow): string {
  const [year, month, day] = window.date.split("-").map(Number);
  const weekday = WEEKDAYS[new Date(Date.UTC(year, month - 1, day)).getUTCDay()];
  const when = window.start && window.end ? `${window.start}–${window.end}` : "(cả ngày)";
  const kind = window.kind === "available" ? "Rảnh" : "Bận";
  return `${kind}: ${weekday} ${String(day).padStart(2, "0")}/${String(month).padStart(2, "0")} ${when}`;
}

/**
 * AI đọc ghi chú xin đổi lịch, hệ thống gợi ý 3 giờ trống của người phỏng vấn; HR sửa lời
 * nhắn và xác nhận một lần bấm. Việc đổi lịch vẫn đi qua API xếp lại lịch như thủ công.
 */
export function RescheduleAssistModal({
  item,
  onClose,
  onManual,
}: {
  item: InterviewSummary;
  onClose: () => void;
  onManual: () => void;
}) {
  const { authorized } = useAuth();
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const messageId = useId();

  const aiQueryKey = ["interview", item.id, "reschedule-suggestions"];
  const query = useQuery({
    queryKey: aiQueryKey,
    queryFn: () => authorized((token) => suggestReschedule(token, item.id)),
    staleTime: Infinity,
    gcTime: Infinity,
    retryOnMount: describeAiUsageError(queryClient.getQueryState(aiQueryKey)?.error) === null,
    refetchOnMount: query => describeAiUsageError(query.state.error) === null ? "always" : false,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const data = query.data;

  // Chọn sẵn slot đầu và nạp nháp lời nhắn mỗi khi có gợi ý mới.
  useEffect(() => {
    if (!data) return;
    setSelected(data.slots[0]?.startAt ?? null);
    setMessage(data.message);
  }, [data]);

  const refreshAll = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["interviews"] }),
      queryClient.invalidateQueries({ queryKey: ["interview", item.id] }),
      queryClient.invalidateQueries({ queryKey: ["applications"] }),
    ]);

  const mutation = useMutation({
    mutationFn: (startAt: string) =>
      authorized((token) =>
        rescheduleInterview(token, item.id, { startAt, version: item.applicationVersion, message }),
      ),
    retry: false,
    onSuccess: () => {
      showToast({ type: "success", message: "Đã đổi lịch phỏng vấn." });
      void refreshAll();
      onClose();
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === "slot_conflict") {
        setNotice("Khung giờ vừa có người đặt. Đang gợi ý lại...");
        void query.refetch();
        return;
      }
      if (error instanceof ApiError && error.status === 409) {
        showToast({ type: "error", message: describeApplicationError(error) });
        void refreshAll();
        onClose();
        return;
      }
      setNotice(describeApplicationError(error));
    },
  });

  const busy = mutation.isPending || query.isFetching;

  return (
    <Modal
      isOpen
      onClose={() => !mutation.isPending && onClose()}
      title={`Gợi ý đổi lịch: ${item.candidateName}`}
      subtitle={item.jobTitle}
      maxWidth="xl"
    >
      <div className="space-y-4 text-xs">
        <div className="space-y-1 rounded-xl border border-amber-200 bg-amber-50 p-3">
          <p className="font-semibold text-amber-900">Ứng viên xin đổi lịch</p>
          <p className="italic text-amber-800">{item.rescheduleNote}</p>
        </div>

        {notice && (
          <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-rose-700">
            {notice}
          </p>
        )}

        {query.isFetching ? (
          <p className="flex items-center gap-2 text-sm text-slate-500">
            <Sparkles className="h-4 w-4 text-indigo-500" aria-hidden /> AI đang đọc yêu cầu đổi lịch...
          </p>
        ) : query.isError || !data ? (
          <p role="alert" className="text-sm text-rose-600">
            {describePrepError(query.error)}
          </p>
        ) : (
          <>
            <div className="space-y-2">
              <p className="text-slate-800">{data.summary}</p>
              {data.windows.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {data.windows.map((window, index) => (
                    <Badge key={index} variant={window.kind === "available" ? "success" : "danger"}>
                      {windowLabel(window)}
                    </Badge>
                  ))}
                </div>
              )}
            </div>

            {data.slots.length === 0 ? (
              <p className="text-slate-600">
                Người phỏng vấn không còn giờ trống phù hợp trong 3 tuần tới. Hãy chọn giờ thủ công.
              </p>
            ) : (
              <fieldset className="space-y-2">
                <legend className="mb-1 font-semibold text-slate-700">Giờ gợi ý (giờ Việt Nam)</legend>
                {data.slots.map((slot) => (
                  <label
                    key={slot.startAt}
                    className={`flex cursor-pointer items-start gap-3 rounded-xl border p-3 ${
                      selected === slot.startAt ? "border-indigo-400 bg-indigo-50/60" : "border-slate-200"
                    }`}
                  >
                    <input
                      type="radio"
                      name={`assist-${item.id}`}
                      className="mt-0.5"
                      checked={selected === slot.startAt}
                      disabled={busy}
                      onChange={() => setSelected(slot.startAt)}
                    />
                    <span className="space-y-1">
                      <span className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-slate-900">{slotLabel(slot.startAt, slot.endAt)}</span>
                        <Badge variant={MATCH[slot.match].variant}>{MATCH[slot.match].label}</Badge>
                      </span>
                      <span className="block text-slate-500">{slot.reason}</span>
                    </span>
                  </label>
                ))}
              </fieldset>
            )}

            <div className="space-y-1">
              <label htmlFor={messageId} className="block font-semibold text-slate-700">
                Lời nhắn gửi ứng viên
              </label>
              <textarea
                id={messageId}
                rows={3}
                maxLength={MESSAGE_MAX}
                value={message}
                onChange={(event) => setMessage(event.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white p-2"
              />
              <p className="text-slate-500">
                Nháp do AI viết, bạn có thể sửa. Lời nhắn được gửi kèm email lịch mới và link xác nhận.
              </p>
            </div>
          </>
        )}

        <div className="flex flex-wrap justify-between gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={onManual}
            disabled={mutation.isPending}
            leftIcon={<CalendarClock className="h-3.5 w-3.5" />}
          >
            Chọn giờ khác
          </Button>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={onClose} disabled={mutation.isPending}>
              Đóng
            </Button>
            <Button
              size="sm"
              onClick={() => selected && mutation.mutate(selected)}
              disabled={!selected || busy || !data}
              isLoading={mutation.isPending}
            >
              Xác nhận đổi lịch
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
