import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "@/features/auth/AuthProvider";
import { getJob } from "@/features/jobs/api";
import { ApiError } from "@/shared/services/client";
import { queryKeys } from "@/shared/services/queryKeys";
import { Button } from "@/shared/components/ui/Button";
import { SchedulePicker } from "@/features/interviews/SchedulePicker";
import { describeApplicationError, inviteApplication } from "./api";
import { formatCompanyDate, formatCompanyTime } from "./format";

interface InvitePanelProps {
  applicationId: number;
  jobId: number;
  version: number;
  /** True while the detail is reloading; the version may be about to change. */
  locked: boolean;
  onCancel: () => void;
  onSuccess: () => void;
  onFailure: (error: unknown) => void;
  onPendingChange: (pending: boolean) => void;
}

export function slotLabel(startAt: string, endAt: string): string {
  return `${formatCompanyTime(startAt)} – ${formatCompanyTime(endAt)}, ${formatCompanyDate(startAt)}`;
}

// HR chọn ngày trên lịch tháng của người phỏng vấn rồi chọn giờ trống backend trả về;
// start_at gửi lại nguyên chuỗi có múi giờ.
export function InvitePanel({
  applicationId,
  jobId,
  version,
  locked,
  onCancel,
  onSuccess,
  onFailure,
  onPendingChange,
}: InvitePanelProps) {
  const { authorized } = useAuth();
  const queryClient = useQueryClient();
  const [chosenInterviewer, setChosenInterviewer] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);

  const jobQuery = useQuery({
    queryKey: queryKeys.jobs.detail(jobId),
    queryFn: () => authorized((token) => getJob(token, jobId)),
  });
  const interviewers = jobQuery.data?.interviewers ?? [];
  const single = interviewers.length === 1;
  // Một người phỏng vấn: backend tự suy ra, không gửi interviewer_id.
  const interviewerId = single ? undefined : chosenInterviewer || undefined;
  // Người có lịch đang hiện trên lịch tháng.
  const calendarInterviewer = single ? interviewers[0].id : chosenInterviewer;
  // Danh sách đang tải lại hoặc lỗi thì không dùng dữ liệu cũ để chọn giờ hay mời.
  const jobUsable = jobQuery.isSuccess && !jobQuery.isFetching;
  const interviewerReady = jobUsable && (single || (interviewers.length > 1 && Boolean(chosenInterviewer)));

  // Người phỏng vấn của tin thay đổi (ví dụ sau lỗi 422): giờ đã chọn cho người cũ không còn
  // hợp lệ, nên bỏ người đã chọn và giờ.
  const interviewerKey = interviewers.map((item) => item.id).join(",");
  const previousKey = useRef<string | null>(null);
  useEffect(() => {
    if (!jobQuery.isSuccess) return;
    if (previousKey.current !== null && previousKey.current !== interviewerKey) {
      setChosenInterviewer("");
      setSelected(null);
    }
    previousKey.current = interviewerKey;
  }, [interviewerKey, jobQuery.isSuccess]);

  const mutation = useMutation({
    mutationFn: (startAt: string) =>
      authorized((token) => inviteApplication(token, applicationId, { startAt, version, interviewerId })),
    retry: false,
    onMutate: () => onPendingChange(true),
    onSettled: () => onPendingChange(false),
    onSuccess,
    onError: (error) => {
      if (error instanceof ApiError && error.code === "slot_conflict") {
        setSelected(null);
        setRefreshKey((key) => key + 1);
      }
      if (error instanceof ApiError && (error.code === "invalid_interviewer" || error.code === "interviewer_required")) {
        void queryClient.invalidateQueries({ queryKey: queryKeys.jobs.detail(jobId) });
      }
      onFailure(error);
    },
  });

  const canConfirm = selected !== null && interviewerReady && !locked;

  return (
    <div className="p-4 bg-emerald-50/60 border border-emerald-200 rounded-xl space-y-3 text-xs">
      <div className="space-y-1">
        <span className="block font-semibold text-slate-700">Người phỏng vấn</span>
        {jobQuery.isPending ? (
          <p className="p-2 text-slate-500">Đang tải...</p>
        ) : jobQuery.isError ? (
          <p className="p-2 text-rose-600">{describeApplicationError(jobQuery.error)}</p>
        ) : interviewers.length === 0 ? (
          <p className="p-2 text-rose-600">Tin tuyển dụng chưa có người phỏng vấn nên chưa thể mời.</p>
        ) : single ? (
          <p className="p-2 font-semibold text-slate-800">{interviewers[0].fullName}</p>
        ) : (
          <select
            aria-label="Người phỏng vấn"
            value={chosenInterviewer}
            onChange={(event) => {
              setChosenInterviewer(event.target.value);
              setSelected(null);
            }}
            className="w-full sm:w-72 bg-white border border-slate-300 rounded-lg p-2"
          >
            <option value="">Chọn người phỏng vấn</option>
            {interviewers.map((item) => (
              <option key={item.id} value={item.id}>
                {item.fullName}
              </option>
            ))}
          </select>
        )}
      </div>

      {interviewerReady && calendarInterviewer ? (
        <SchedulePicker
          interviewerId={calendarInterviewer}
          selected={selected}
          onSelect={setSelected}
          disabled={mutation.isPending}
          refreshKey={refreshKey}
          name={`slot-${applicationId}`}
        />
      ) : (
        interviewers.length > 1 && <p className="text-slate-500">Chọn người phỏng vấn để xem lịch.</p>
      )}

      <div className="flex justify-end gap-2">
        <Button variant="outline" size="sm" onClick={onCancel} disabled={mutation.isPending}>
          Hủy
        </Button>
        <Button
          size="sm"
          onClick={() => canConfirm && selected && mutation.mutate(selected)}
          disabled={!canConfirm || mutation.isPending}
          isLoading={mutation.isPending}
        >
          Xác nhận mời
        </Button>
      </div>
    </div>
  );
}
