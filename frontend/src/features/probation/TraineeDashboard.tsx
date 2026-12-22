import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckSquare, Clock, Send } from "lucide-react";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { FileDropzone } from "@/shared/components/ui/FileDropzone";
import { Input, Textarea } from "@/shared/components/ui/Input";
import { Modal } from "@/shared/components/ui/Modal";
import { showToast } from "@/shared/components/ui/Toast";
import { useAuth } from "@/features/auth/AuthProvider";
import { ApiError } from "@/shared/services/client";
import { describeProbationError, getTraineeProbation, submitTask } from "./api";
import {
  ACCEPTED_FILES,
  AttachmentList,
  SubmissionView,
  SummaryStrip,
  TaskStatusBadge,
  formatDate,
  formatDateTime,
} from "./ProbationParts";
import { ProbationCalendar } from "./ProbationCalendar";
import type { ProbationTask } from "./types";

const QUERY_KEY = ["trainee-probation"];

export function TraineeDashboard() {
  const { authorized } = useAuth();
  const queryClient = useQueryClient();
  const [target, setTarget] = useState<ProbationTask | null>(null);
  const [link, setLink] = useState("");
  const [note, setNote] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [removeFile, setRemoveFile] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const query = useQuery({
    queryKey: QUERY_KEY,
    queryFn: () => authorized((token) => getTraineeProbation(token)),
    staleTime: 0,
  });

  const mutation = useMutation({
    mutationFn: (task: ProbationTask) =>
      authorized((token) =>
        submitTask(token, task.id, {
          link,
          note,
          file,
          removeFile,
          revision: task.submission?.revision ?? null,
        }),
      ),
    retry: false,
    onSuccess: () => {
      setTarget(null);
      void queryClient.invalidateQueries({ queryKey: QUERY_KEY });
      showToast({ type: "success", message: "Đã nộp bài. Quản lý sẽ nhận được thông báo." });
    },
    onError: (failure) => {
      setError(describeProbationError(failure));
      if (failure instanceof ApiError && failure.status === 409) {
        void queryClient.invalidateQueries({ queryKey: QUERY_KEY });
      }
    },
  });

  const open = (task: ProbationTask) => {
    setTarget(task);
    setLink(task.submission?.contentLink ?? "");
    setNote(task.submission?.note ?? "");
    setFile(null);
    setRemoveFile(false);
    setError(null);
  };

  const submit = () => {
    if (!target || mutation.isPending) return;
    const keepsFile = Boolean(target.submission?.fileName) && !removeFile;
    if (!link.trim() && !file && !keepsFile) {
      setError("Vui lòng nhập link hoặc chọn tệp bài làm.");
      return;
    }
    setError(null);
    mutation.mutate(target);
  };

  if (query.isLoading) return <p className="text-sm text-slate-500">Đang tải đợt thử việc…</p>;
  if (query.isError || !query.data) {
    return (
      <Card className="p-6 text-sm text-slate-600">
        {query.error instanceof ApiError && query.error.status === 404
          ? "Bạn chưa có đợt thử việc nào."
          : describeProbationError(query.error)}
      </Card>
    );
  }

  const probation = query.data;
  const ongoing = probation.status === "ONGOING";
  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-extrabold text-slate-900">Nhiệm vụ thử việc của tôi</h2>
        <p className="text-xs text-slate-500 mt-1">
          {probation.jobTitle} · {probation.departmentName} · từ {formatDate(probation.startDate)} đến{" "}
          {formatDate(probation.endDate)}
        </p>
      </div>

      {!ongoing && (
        <Card className="p-4 text-sm">
          <p className="font-bold text-slate-900">
            Kết luận thử việc: {probation.status === "PASSED" ? "Đạt" : "Không đạt"}
          </p>
          {probation.conclusionNote && (
            <p className="text-slate-600 mt-1 whitespace-pre-line">{probation.conclusionNote}</p>
          )}
        </Card>
      )}

      <SummaryStrip summary={probation.summary} />

      {probation.tasks.length > 0 ? (
        <>
          <ProbationCalendar
            tasks={probation.tasks}
            startDate={probation.startDate}
            endDate={probation.endDate}
            renderTask={(task) => <TaskCard task={task} ongoing={ongoing} onSubmit={open} />}
          />
          <section aria-label="Tất cả task" className="space-y-4">
            <h3 className="text-sm font-bold text-slate-900">Tất cả task ({probation.tasks.length})</h3>
            {probation.tasks.map((task) => (
              <TaskCard key={task.id} task={task} ongoing={ongoing} onSubmit={open} />
            ))}
          </section>
        </>
      ) : (
        <div className="p-12 text-center bg-white rounded-2xl border border-dashed border-slate-300">
          <CheckSquare className="w-10 h-10 text-slate-300 mx-auto mb-2" />
          <h4 className="text-sm font-bold text-slate-700">Bạn chưa có task nào</h4>
          <p className="text-xs text-slate-400 mt-1">Khi quản lý giao việc, task sẽ xuất hiện tại đây.</p>
        </div>
      )}

      <Modal isOpen={target !== null} onClose={() => setTarget(null)} title="Nộp bài làm" subtitle={target?.title}>
        <div className="space-y-4">
          <Input
            label="Link bài làm (http/https)"
            placeholder="https://github.com/company/project/pull/123"
            value={link}
            maxLength={500}
            onChange={(e) => setLink(e.target.value)}
          />
          <div>
            <FileDropzone
              id="submission-file"
              label="Tệp bài làm"
              hint="PDF, DOCX, XLSX, PPTX, PNG, JPEG, ZIP; tối đa 10 MB"
              accept={ACCEPTED_FILES}
              files={file ? [file] : []}
              onChange={(chosen) => setFile(chosen[0] ?? null)}
              disabled={mutation.isPending}
            />
            {target?.submission?.fileName && !file && (
              <label className="mt-2 flex items-center gap-2 text-xs text-slate-600">
                <input type="checkbox" checked={removeFile} onChange={(e) => setRemoveFile(e.target.checked)} />
                Gỡ tệp đã nộp ({target.submission.fileName})
              </label>
            )}
          </div>
          <Textarea
            label="Ghi chú cho quản lý"
            value={note}
            maxLength={1000}
            onChange={(e) => setNote(e.target.value)}
          />
          {error && (
            <p role="alert" className="text-xs text-rose-600">
              {error}
            </p>
          )}
          <p className="text-xs text-slate-500">
            Bạn có thể cập nhật bài nộp cho tới khi quản lý đánh giá. Nộp sau hạn sẽ bị đánh dấu nộp muộn.
          </p>
          <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
            <Button variant="outline" onClick={() => setTarget(null)}>
              Hủy
            </Button>
            <Button onClick={submit} isLoading={mutation.isPending}>
              Xác nhận nộp bài
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

/** One task: green when passed, red when failed; attachments, submission and review. */
function TaskCard({
  task,
  ongoing,
  onSubmit,
}: {
  task: ProbationTask;
  ongoing: boolean;
  onSubmit: (task: ProbationTask) => void;
}) {
  const result = task.submission?.result;
  const tone =
    result === "PASS" ? "border-l-4 border-l-emerald-500" : result === "FAIL" ? "border-l-4 border-l-rose-500" : "";
  return (
    <Card className={`p-6 space-y-3 ${tone}`}>
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-2">
        <h4 className="text-base font-bold text-slate-900">{task.title}</h4>
        <TaskStatusBadge task={task} />
      </div>
      {task.description && (
        <p className="text-xs text-slate-600 leading-relaxed whitespace-pre-line">{task.description}</p>
      )}
      <AttachmentList role="trainee" task={task} />
      <p className="flex items-center gap-1.5 text-xs font-medium text-slate-700">
        <Clock className="w-3.5 h-3.5 text-slate-400" />
        Bắt đầu {formatDate(task.startsOn)} · Hạn nộp: {formatDateTime(task.dueAt)}
      </p>
      {task.submission && <SubmissionView role="trainee" task={task} submission={task.submission} />}
      {ongoing && !result && (
        <div className="pt-2 flex justify-end">
          <Button size="sm" onClick={() => onSubmit(task)} leftIcon={<Send className="w-3.5 h-3.5" />}>
            {task.submission ? "Cập nhật bài nộp" : "Nộp bài"}
          </Button>
        </div>
      )}
    </Card>
  );
}
