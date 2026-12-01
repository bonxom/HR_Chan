import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import { useAuth } from "@/features/auth/AuthProvider";
import { formatCompanyDateTime } from "@/features/applications/format";
import { ApiError } from "@/shared/services/client";
import { Button } from "@/shared/components/ui/Button";
import { ConfirmDialog } from "@/shared/components/ui/ConfirmDialog";
import { Textarea } from "@/shared/components/ui/Input";
import { describePrepError, generateInterviewPrep, getInterviewPrep, saveInterviewPrepNotes } from "./api";
import type { InterviewPrep, PrepQuestion } from "./types";

const NOTES_MAX = 5000;
const GROUPS: { key: "projectExperience" | "skillGaps" | "scenarios"; title: string }[] = [
  { key: "projectExperience", title: "Xác minh kinh nghiệm dự án" },
  { key: "skillGaps", title: "Kiểm tra kỹ năng còn thiếu" },
  { key: "scenarios", title: "Tình huống thực tế" },
];

function QuestionList({ items }: { items: PrepQuestion[] }) {
  return (
    <ol className="space-y-2 list-decimal pl-5">
      {items.map((item, index) => (
        <li key={index} className="text-slate-800">
          <p className="font-medium">
            {item.question}
            {item.relatedCriterion && (
              <span className="ml-2 inline-block rounded-full bg-indigo-50 px-2 py-0.5 text-[11px] text-indigo-700">
                {item.relatedCriterion}
              </span>
            )}
          </p>
          <p className="text-slate-500">Cần quan sát: {item.lookFor}</p>
        </li>
      ))}
    </ol>
  );
}

/**
 * Bộ câu hỏi AI gợi ý và ghi chú cho một buổi phỏng vấn. Người phỏng vấn được giao tạo,
 * tạo lại và lưu ghi chú; HR chỉ xem (canEdit=false).
 */
export function InterviewPrepPanel({ interviewId }: { interviewId: number }) {
  const { authorized } = useAuth();
  const queryClient = useQueryClient();
  const queryKey = ["interview-prep", interviewId];
  const query = useQuery({
    queryKey,
    queryFn: () => authorized((token) => getInterviewPrep(token, interviewId)),
  });
  const prep = query.data;
  const [notes, setNotes] = useState("");
  const [message, setMessage] = useState<{ tone: "error" | "ok"; text: string } | null>(null);

  // Nạp ghi chú đã lưu khi dữ liệu đổi phiên bản, không ghi đè lúc người dùng đang gõ.
  useEffect(() => {
    if (prep) setNotes(prep.notes ?? "");
  }, [prep?.version]);

  const store = (data: InterviewPrep) => queryClient.setQueryData(queryKey, data);

  const generate = useMutation({
    mutationFn: () => authorized((token) => generateInterviewPrep(token, interviewId)),
    onMutate: () => setMessage(null),
    onSuccess: store,
    onError: (error) => setMessage({ tone: "error", text: describePrepError(error) }),
  });

  const save = useMutation({
    mutationFn: () => authorized((token) => saveInterviewPrepNotes(token, interviewId, notes, prep?.version ?? 0)),
    onMutate: () => setMessage(null),
    onSuccess: (data) => {
      store(data);
      setMessage({ tone: "ok", text: "Đã lưu ghi chú." });
    },
    onError: (error) => {
      setMessage({ tone: "error", text: describePrepError(error) });
      if (error instanceof ApiError && error.status === 409) void query.refetch();
    },
  });

  // Hộp xác nhận riêng của ứng dụng thay cho hộp thoại của trình duyệt.
  const [confirming, setConfirming] = useState(false);
  const regenerate = () => {
    setConfirming(false);
    generate.mutate();
  };

  if (query.isPending) return <p className="text-sm text-slate-500">Đang tải gợi ý câu hỏi...</p>;
  if (query.isError || !prep) {
    return <p className="text-sm text-rose-600">{describePrepError(query.error)}</p>;
  }

  const busy = generate.isPending || save.isPending;

  return (
    <section className="space-y-3 rounded-2xl border border-indigo-200 bg-indigo-50/40 p-4" aria-label="Gợi ý câu hỏi phỏng vấn">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-1.5 text-sm font-bold text-slate-900">
          <Sparkles className="h-4 w-4 text-indigo-600" aria-hidden /> Gợi ý câu hỏi phỏng vấn
        </h3>
        {prep.canEdit && prep.questions && (
          <Button variant="outline" size="sm" onClick={() => setConfirming(true)} disabled={busy}>
            {generate.isPending ? "Đang tạo..." : "Tạo lại"}
          </Button>
        )}
      </div>

      <ConfirmDialog
        isOpen={confirming}
        title="Tạo lại bộ câu hỏi?"
        message="Bộ câu hỏi hiện tại sẽ được thay bằng bộ mới. Ghi chú của bạn vẫn được giữ nguyên."
        confirmLabel="Tạo lại câu hỏi"
        onConfirm={regenerate}
        onCancel={() => setConfirming(false)}
      />

      {message && (
        <p
          role={message.tone === "error" ? "alert" : "status"}
          className={message.tone === "error" ? "text-rose-600" : "text-emerald-700"}
        >
          {message.text}
        </p>
      )}

      {prep.questions ? (
        <div className="space-y-3">
          {GROUPS.map((group) => (
            <div key={group.key} className="space-y-1.5">
              <h4 className="font-semibold text-slate-700">{group.title}</h4>
              <QuestionList items={prep.questions![group.key]} />
            </div>
          ))}
          {prep.generatedAt && (
            <p className="text-[11px] text-slate-400">
              Tạo lúc {formatCompanyDateTime(prep.generatedAt)}
              {prep.model ? ` • ${prep.model}` : ""}. Đây là gợi ý, hãy điều chỉnh theo buổi phỏng vấn.
            </p>
          )}
        </div>
      ) : prep.canEdit ? (
        <div className="space-y-2">
          <p className="text-slate-600">
            AI dựa trên CV đã trích xuất, yêu cầu công việc và các tiêu chí điểm thấp để gợi ý câu hỏi. Thông tin liên hệ
            của ứng viên không được gửi cho AI.
          </p>
          <Button size="sm" onClick={() => generate.mutate()} disabled={busy}>
            {generate.isPending ? "Đang tạo câu hỏi..." : "Gợi ý câu hỏi bằng AI"}
          </Button>
        </div>
      ) : (
        <p className="text-slate-500">Người phỏng vấn chưa tạo bộ câu hỏi.</p>
      )}

      {prep.canEdit ? (
        <div className="space-y-2">
          <Textarea
            label="Ghi chú của tôi"
            rows={3}
            maxLength={NOTES_MAX}
            value={notes}
            onChange={(event) => setNotes(event.target.value)}
          />
          <div className="flex justify-end">
            <Button size="sm" variant="secondary" onClick={() => save.mutate()} disabled={busy}>
              {save.isPending ? "Đang lưu..." : "Lưu ghi chú"}
            </Button>
          </div>
        </div>
      ) : (
        prep.notes && (
          <div className="space-y-1">
            <h4 className="font-semibold text-slate-700">Ghi chú của người phỏng vấn</h4>
            <p className="whitespace-pre-wrap text-slate-700">{prep.notes}</p>
          </div>
        )
      )}
    </section>
  );
}
