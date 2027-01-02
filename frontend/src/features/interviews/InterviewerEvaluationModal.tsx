import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Video } from "lucide-react";
import { useAuth } from "@/features/auth/AuthProvider";
import { describeApplicationError } from "@/features/applications/api";
import { formatCompanyDateTime } from "@/features/applications/format";
import { ApiError } from "@/shared/services/client";
import { Button } from "@/shared/components/ui/Button";
import { ConfirmDialog } from "@/shared/components/ui/ConfirmDialog";
import { Modal } from "@/shared/components/ui/Modal";
import { showToast } from "@/shared/components/ui/Toast";
import { downloadInterviewCv, enterInterviewResult, getInterview } from "./api";
import { InterviewPrepPanel } from "./InterviewPrepPanel";
import type { InterviewDetail, Outcome } from "./types";

export const OUTCOME_LABELS: Record<Outcome, string> = { PASS: "Đạt", FAIL: "Không đạt", NO_SHOW: "Vắng mặt" };
const COMMENT_MAX = 2000;

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

function useInterviewDetail(interviewId: number) {
  const { authorized } = useAuth();
  return useQuery({
    queryKey: ["interview", interviewId],
    queryFn: () => authorized((token) => getInterview(token, interviewId)),
    staleTime: 0,
    refetchOnMount: "always",
  });
}

function DetailBody({
  query,
  children,
}: {
  query: ReturnType<typeof useInterviewDetail>;
  children: (detail: InterviewDetail) => React.ReactNode;
}) {
  if (query.isPending) return <p className="text-sm text-slate-500">Đang tải...</p>;
  if (query.isError || !query.data) return <p className="text-sm text-rose-600">{describeApplicationError(query.error)}</p>;
  return <>{children(query.data)}</>;
}

const aiLabel = (score: number | null) => (score === null ? "chưa có điểm" : `${score}/100`);

function Notice({ text }: { text: string | null }) {
  if (!text) return null;
  return (
    <div role="alert" className="p-3 text-sm text-rose-700 bg-rose-50 border border-rose-200 rounded-xl">
      {text}
    </div>
  );
}

// Hồ sơ ứng viên để chuẩn bị và tham dự buổi phỏng vấn: chỉ đọc, không có phiếu chấm.
export function InterviewProfileModal({ interviewId, onClose }: { interviewId: number; onClose: () => void }) {
  const { authorized } = useAuth();
  const query = useInterviewDetail(interviewId);
  const detail = query.data;
  const [notice, setNotice] = useState<string | null>(null);

  const downloadCv = async () => {
    if (!detail) return;
    setNotice(null);
    try {
      const file = await authorized((token) => downloadInterviewCv(token, detail.id, detail.applicationId));
      saveBlob(file.blob, file.filename);
    } catch (error) {
      setNotice(describeApplicationError(error));
    }
  };

  return (
    <Modal
      isOpen
      onClose={onClose}
      title={detail ? `Hồ sơ: ${detail.candidateName}` : "Hồ sơ ứng viên"}
      subtitle={detail ? `${detail.jobTitle} • ${formatCompanyDateTime(detail.startAt)}` : undefined}
      maxWidth="2xl"
    >
      <div className="space-y-5 max-h-[75vh] overflow-y-auto pr-1 text-xs">
        <Notice text={notice} />
        <DetailBody query={query}>
          {(data) => (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3 p-4 bg-slate-50 border border-slate-200 rounded-2xl">
                <div className="space-y-0.5">
                  <p className="font-bold text-sm text-slate-800">{data.candidate.fullName}</p>
                  <p className="text-slate-600">{data.candidate.email}</p>
                  {data.candidate.phone && <p className="text-slate-600">{data.candidate.phone}</p>}
                </div>
                <div className="flex gap-2">
                  {data.calendarProvider === "fake" && <span className="text-amber-800">Lịch mô phỏng cũ — cần HR cập nhật phòng họp.</span>}
                  {data.meetLink && (
                    <a
                      href={data.meetLink}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 font-medium text-emerald-700 hover:underline"
                    >
                      <Video className="w-3.5 h-3.5" /> Vào phòng Meet
                    </a>
                  )}
                  <Button variant="outline" size="sm" onClick={() => void downloadCv()} leftIcon={<Download className="w-3.5 h-3.5" />}>
                    Tải CV
                  </Button>
                </div>
              </div>
              <div className="space-y-2">
                <h3 className="text-sm font-bold text-slate-900">Tiêu chí và nhận xét AI</h3>
                {data.criteria.map((criterion) => (
                  <div key={criterion.id} className="p-3 bg-white border border-slate-200 rounded-xl">
                    <div className="flex justify-between gap-2">
                      <span className="font-semibold text-slate-800">{criterion.name}</span>
                      <span className="text-slate-500">AI: {aiLabel(criterion.aiScore)}</span>
                    </div>
                    {criterion.aiComment && <p className="mt-1 text-slate-600">{criterion.aiComment}</p>}
                  </div>
                ))}
              </div>
              <InterviewPrepPanel interviewId={data.id} />
            </>
          )}
        </DetailBody>
      </div>
    </Modal>
  );
}

function ResultForm({
  detail,
  onSaved,
  onFailure,
  onPendingChange,
}: {
  detail: InterviewDetail;
  onSaved: () => void;
  onFailure: (error: unknown) => void;
  onPendingChange: (pending: boolean) => void;
}) {
  const { authorized } = useAuth();
  const [outcome, setOutcome] = useState<Outcome | "">("");
  const [ratings, setRatings] = useState<Record<number, number>>({});
  const [comment, setComment] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const noShow = outcome === "NO_SHOW";

  const mutation = useMutation({
    mutationFn: () =>
      authorized((token) =>
        enterInterviewResult(token, detail.id, {
          outcome: outcome as Outcome,
          comment,
          evaluation: noShow ? undefined : ratings,
        }),
      ),
    retry: false,
    onMutate: () => onPendingChange(true),
    onSettled: () => onPendingChange(false),
    onSuccess: onSaved,
    onError: onFailure,
  });

  // Đã lưu thì khóa luôn, kể cả khi chi tiết tải lại còn chậm.
  const locked = mutation.isPending || mutation.isSuccess;

  const submit = () => {
    if (locked) return;
    if (!outcome) return setError("Vui lòng chọn kết quả.");
    if (!noShow && detail.criteria.some((criterion) => !ratings[criterion.id])) {
      return setError("Vui lòng chấm đủ các tiêu chí.");
    }
    if (comment.trim().length > COMMENT_MAX) return setError(`Nhận xét tối đa ${COMMENT_MAX} ký tự.`);
    setError(null);
    // Kết quả đã lưu không sửa được, nên hỏi lại trước khi gửi.
    setConfirming(true);
  };

  return (
    <fieldset disabled={locked} className="min-w-0 space-y-4 text-xs">
      <fieldset className="flex flex-wrap items-center gap-4 p-3 bg-slate-50 border border-slate-200 rounded-xl">
        <legend className="sr-only">Kết quả</legend>
        <span className="font-semibold text-slate-700">Kết quả:</span>
        {(Object.keys(OUTCOME_LABELS) as Outcome[]).map((value) => (
          <label key={value} className="flex items-center gap-1.5 cursor-pointer">
            <input
              type="radio"
              name={`outcome-${detail.id}`}
              value={value}
              checked={outcome === value}
              onChange={() => {
                setOutcome(value);
                setError(null);
              }}
            />
            {OUTCOME_LABELS[value]}
          </label>
        ))}
      </fieldset>

      {!noShow && (
        <ul className="space-y-2">
          {detail.criteria.map((criterion) => (
            <li key={criterion.id} className="p-3 bg-white border border-slate-200 rounded-xl flex items-start justify-between gap-3">
              <div className="space-y-0.5">
                <p className="font-semibold text-slate-800">{criterion.name}</p>
                {criterion.description && <p className="text-slate-600">{criterion.description}</p>}
                <p className="text-slate-400">AI tham khảo: {aiLabel(criterion.aiScore)}</p>
              </div>
              <select
                aria-label={`Điểm ${criterion.name}`}
                value={ratings[criterion.id] ?? ""}
                onChange={(event) => {
                  setRatings((current) => ({ ...current, [criterion.id]: Number(event.target.value) }));
                  setError(null);
                }}
                className="bg-white border border-slate-300 rounded-lg p-1.5"
              >
                <option value="">—</option>
                {[1, 2, 3, 4, 5].map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </li>
          ))}
        </ul>
      )}

      <textarea
        aria-label="Nhận xét"
        rows={3}
        value={comment}
        onChange={(event) => setComment(event.target.value)}
        placeholder="Nhận xét chung (tùy chọn, tối đa 2.000 ký tự)"
        className="w-full bg-white border border-slate-300 rounded-lg p-2"
      />
      {error && (
        <p role="alert" className="font-semibold text-rose-700">
          {error}
        </p>
      )}
      <div className="flex justify-end">
        <Button size="sm" onClick={submit} disabled={locked} isLoading={mutation.isPending}>
          {mutation.isSuccess ? "Đã lưu" : "Lưu kết quả"}
        </Button>
      </div>
      <ConfirmDialog
        isOpen={confirming}
        title="Lưu kết quả phỏng vấn?"
        message="Kết quả đã lưu không sửa được."
        confirmLabel="Lưu kết quả"
        onCancel={() => setConfirming(false)}
        onConfirm={() => {
          setConfirming(false);
          if (!locked) mutation.mutate();
        }}
      />
    </fieldset>
  );
}

function SavedResult({ detail }: { detail: InterviewDetail }) {
  const result = detail.result!;
  return (
    <div className="space-y-3 text-xs">
      <p className="p-3 font-bold text-emerald-800 bg-emerald-50 border border-emerald-200 rounded-xl">
        Kết quả: {OUTCOME_LABELS[result.outcome]}
      </p>
      <ul className="space-y-2">
        {detail.criteria.map((criterion) => {
          const score = result.evaluation?.[String(criterion.id)];
          return (
            <li key={criterion.id} className="p-3 bg-white border border-slate-200 rounded-xl flex justify-between gap-3">
              <div>
                <p className="font-semibold text-slate-800">{criterion.name}</p>
                <p className="text-slate-400">AI tham khảo: {aiLabel(criterion.aiScore)}</p>
              </div>
              <span className="font-bold text-slate-800">{score === undefined ? "Không áp dụng" : `${score}/5`}</span>
            </li>
          );
        })}
      </ul>
      {result.comment && <p className="text-slate-700">Nhận xét: {result.comment}</p>}
      <p className="text-slate-500">Lưu lúc {formatCompanyDateTime(result.enteredAt)}</p>
    </div>
  );
}

// Phiếu chấm: chỉ phục vụ đánh giá, không có CV hay link Meet.
export function InterviewGradingModal({ interviewId, onClose }: { interviewId: number; onClose: () => void }) {
  const queryClient = useQueryClient();
  const query = useInterviewDetail(interviewId);
  const detail = query.data;
  const [notice, setNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const refresh = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["interviews"] }),
      queryClient.invalidateQueries({ queryKey: ["interview", interviewId] }),
      queryClient.invalidateQueries({ queryKey: ["applications"] }),
    ]);

  return (
    <Modal
      isOpen
      onClose={() => !saving && onClose()}
      title={detail ? `Chấm điểm: ${detail.candidateName}` : "Phiếu chấm"}
      subtitle={detail ? `${detail.jobTitle} • ${formatCompanyDateTime(detail.startAt)}` : undefined}
      maxWidth="2xl"
    >
      <div className="space-y-4 max-h-[75vh] overflow-y-auto pr-1 text-xs">
        <Notice text={notice} />
        <DetailBody query={query}>
          {(data) =>
            data.result ? (
              <SavedResult detail={data} />
            ) : data.canEnterResult ? (
              <ResultForm
                detail={data}
                onPendingChange={setSaving}
                onSaved={() => {
                  setNotice(null);
                  showToast({ type: "success", message: "Đã lưu kết quả phỏng vấn." });
                  void refresh();
                }}
                onFailure={(error) => {
                  setNotice(describeApplicationError(error));
                  if (error instanceof ApiError && error.status === 409) void refresh();
                }}
              />
            ) : (
              <p className="text-slate-500">Chỉ chấm được buổi đã xác nhận, sau giờ bắt đầu.</p>
            )
          }
        </DetailBody>
      </div>
    </Modal>
  );
}
