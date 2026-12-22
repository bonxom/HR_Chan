import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ClipboardCheck, Clock, Pencil, Plus, Sparkles, Trash2, Upload } from "lucide-react";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { FileDropzone } from "@/shared/components/ui/FileDropzone";
import { Input, Textarea } from "@/shared/components/ui/Input";
import { Modal } from "@/shared/components/ui/Modal";
import { showToast } from "@/shared/components/ui/Toast";
import { useAuth } from "@/features/auth/AuthProvider";
import { ApiError } from "@/shared/services/client";
import {
  addAttachment,
  concludeProbation,
  createTask,
  deleteTask,
  describeProbationError,
  getManagerProbation,
  listManagerProbations,
  removeAttachment,
  reviewSubmission,
  updateTask,
} from "./api";
import {
  ACCEPTED_FILES,
  AttachmentList,
  SubmissionView,
  SummaryStrip,
  TaskStatusBadge,
  formatDate,
  formatDateTime,
  companyToday,
  fromLocalInput,
  toLocalInput,
} from "./ProbationParts";
import { PlanDraftDialog } from "./PlanDraftDialog";
import type { Attachment, ConclusionResult, ProbationDetail, ProbationTask, ReviewResult } from "./types";

type Dialog =
  | { kind: "task"; task: ProbationTask | null }
  | { kind: "delete"; task: ProbationTask }
  | { kind: "review"; task: ProbationTask }
  | { kind: "conclude" }
  | { kind: "plan" }
  | { kind: "attach"; task: ProbationTask }
  | null;

const LIST_KEY = ["manager-probations"];
const detailKey = (id: number) => ["manager-probation", id];
const STATUS_LABEL = { ONGOING: "Đang thử việc", PASSED: "Đạt", FAILED: "Không đạt" } as const;

export function ManagerProbationDashboard() {
  const { authorized } = useAuth();
  const queryClient = useQueryClient();
  const [selectedId, setSelectedId] = useState<number | null>(null);

  const listQuery = useQuery({
    queryKey: LIST_KEY,
    queryFn: () => authorized((token) => listManagerProbations(token)),
    staleTime: 0,
  });
  const items = listQuery.data ?? [];
  const activeId = selectedId ?? items[0]?.id ?? null;

  const detailQuery = useQuery({
    queryKey: detailKey(activeId ?? 0),
    queryFn: () => authorized((token) => getManagerProbation(token, activeId as number)),
    enabled: activeId !== null,
    staleTime: 0,
  });

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: LIST_KEY });
    if (activeId !== null) void queryClient.invalidateQueries({ queryKey: detailKey(activeId) });
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-extrabold text-slate-900">Quản lý đợt thử việc</h2>
        <p className="text-xs text-slate-500 mt-1">
          Giao task, đánh giá bài nộp và kết luận thử việc cho nhân viên bạn phụ trách.
        </p>
      </div>

      {listQuery.isLoading && <p className="text-sm text-slate-500">Đang tải…</p>}
      {listQuery.isError && <p className="text-sm text-rose-600">{describeProbationError(listQuery.error)}</p>}
      {!listQuery.isLoading && items.length === 0 && !listQuery.isError && (
        <Card className="p-8 text-center text-sm text-slate-500">Bạn chưa phụ trách đợt thử việc nào.</Card>
      )}

      {items.length > 0 && (
        <div className="grid grid-cols-1 lg:grid-cols-[280px_1fr] gap-6">
          <nav aria-label="Đợt thử việc" className="space-y-2">
            {items.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setSelectedId(item.id)}
                aria-current={item.id === activeId ? "true" : undefined}
                className={`w-full text-left rounded-xl border p-3 text-xs ${
                  item.id === activeId ? "border-emerald-400 bg-emerald-50" : "border-slate-200 bg-white"
                }`}
              >
                <p className="font-bold text-sm text-slate-900">{item.traineeName}</p>
                <p className="text-slate-500">{item.jobTitle}</p>
                <p className="text-slate-500">
                  {formatDate(item.startDate)} – {formatDate(item.endDate)} · {STATUS_LABEL[item.status]}
                </p>
                {item.summary.pendingReview > 0 && (
                  <p className="text-amber-700 font-semibold">{item.summary.pendingReview} bài chờ đánh giá</p>
                )}
              </button>
            ))}
          </nav>
          <div>
            {detailQuery.isLoading && <p className="text-sm text-slate-500">Đang tải chi tiết…</p>}
            {detailQuery.isError && (
              <p className="text-sm text-rose-600">{describeProbationError(detailQuery.error)}</p>
            )}
            {detailQuery.data && (
              <ProbationPanel probation={detailQuery.data} onChanged={refresh} />
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function ProbationPanel({ probation, onChanged }: { probation: ProbationDetail; onChanged: () => void }) {
  const { authorized } = useAuth();
  const [dialog, setDialog] = useState<Dialog>(null);
  const ongoing = probation.status === "ONGOING";

  const attachmentMutation = useMutation({
    mutationFn: (input: { task: ProbationTask; attachment: Attachment }) =>
      authorized((token) => removeAttachment(token, input.task.id, input.attachment.index)),
    retry: false,
    onSuccess: () => onChanged(),
    onError: (failure) => {
      showToast({ type: "error", message: describeProbationError(failure) });
      onChanged();
    },
  });

  return (
    <div className="space-y-5">
      <Card className="p-5 space-y-2">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <h3 className="text-lg font-bold text-slate-900">{probation.traineeName}</h3>
            <p className="text-xs text-slate-500">
              {probation.jobTitle} · {probation.departmentName} · {formatDate(probation.startDate)} –{" "}
              {formatDate(probation.endDate)}
            </p>
          </div>
          {ongoing ? (
            <div className="flex flex-wrap gap-2">
              <Button
                size="sm"
                variant="outline"
                leftIcon={<Sparkles className="w-3.5 h-3.5" />}
                onClick={() => setDialog({ kind: "plan" })}
              >
                Đề xuất kế hoạch (AI)
              </Button>
              <Button size="sm" leftIcon={<Plus className="w-3.5 h-3.5" />} onClick={() => setDialog({ kind: "task", task: null })}>
                Giao task
              </Button>
              <Button
                size="sm"
                variant="outline"
                leftIcon={<ClipboardCheck className="w-3.5 h-3.5" />}
                disabled={!probation.conclusion.canConclude}
                title={probation.conclusion.blockedReason ?? undefined}
                onClick={() => setDialog({ kind: "conclude" })}
              >
                Kết luận thử việc
              </Button>
            </div>
          ) : (
            <span className="text-sm font-bold">Đã kết luận: {STATUS_LABEL[probation.status]}</span>
          )}
        </div>
        {ongoing && probation.conclusion.blockedReason && (
          <p className="text-xs text-slate-500">{probation.conclusion.blockedReason}</p>
        )}
        {!ongoing && probation.conclusionNote && (
          <p className="text-xs text-slate-600 whitespace-pre-line">Nhận xét: {probation.conclusionNote}</p>
        )}
      </Card>

      <SummaryStrip summary={probation.summary} />

      {probation.tasks.length === 0 && (
        <Card className="p-8 text-center text-sm text-slate-500">Chưa có task nào được giao.</Card>
      )}
      {probation.tasks.map((task) => {
        const reviewed = Boolean(task.submission?.result);
        const editable = ongoing && !reviewed;
        return (
          <Card key={task.id} className="p-5 space-y-3">
            <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-2">
              <h4 className="text-base font-bold text-slate-900">{task.title}</h4>
              <TaskStatusBadge task={task} />
            </div>
            {task.description && <p className="text-xs text-slate-600 whitespace-pre-line">{task.description}</p>}
            <p className="flex items-center gap-1.5 text-xs text-slate-700">
              <Clock className="w-3.5 h-3.5 text-slate-400" /> Bắt đầu {formatDate(task.startsOn)} · Hạn nộp:{" "}
              {formatDateTime(task.dueAt)}
            </p>
            <AttachmentList
              role="manager"
              task={task}
              onRemove={editable ? (attachment) => attachmentMutation.mutate({ task, attachment }) : undefined}
            />
            {task.submission && <SubmissionView role="manager" task={task} submission={task.submission} />}
            {ongoing && (
              <div className="flex flex-wrap justify-end gap-2 pt-2 border-t border-slate-100">
                {editable && task.attachments.length < 5 && (
                  <Button
                    size="sm"
                    variant="outline"
                    leftIcon={<Upload className="w-3.5 h-3.5" />}
                    aria-label={`Đính kèm tệp cho ${task.title}`}
                    onClick={() => setDialog({ kind: "attach", task })}
                  >
                    Đính kèm tệp
                  </Button>
                )}
                {editable && (
                  <Button size="sm" variant="outline" leftIcon={<Pencil className="w-3.5 h-3.5" />} onClick={() => setDialog({ kind: "task", task })}>
                    Sửa
                  </Button>
                )}
                {ongoing && !task.submission && (
                  <Button size="sm" variant="ghost" leftIcon={<Trash2 className="w-3.5 h-3.5" />} onClick={() => setDialog({ kind: "delete", task })}>
                    Xóa
                  </Button>
                )}
                {task.submission && !reviewed && (
                  <Button size="sm" onClick={() => setDialog({ kind: "review", task })}>
                    Đánh giá
                  </Button>
                )}
              </div>
            )}
          </Card>
        );
      })}

      {dialog?.kind === "task" && (
        <TaskDialog probation={probation} task={dialog.task} onClose={() => setDialog(null)} onSaved={onChanged} />
      )}
      {dialog?.kind === "delete" && (
        <DeleteDialog task={dialog.task} onClose={() => setDialog(null)} onSaved={onChanged} />
      )}
      {dialog?.kind === "review" && (
        <ReviewDialog task={dialog.task} onClose={() => setDialog(null)} onSaved={onChanged} />
      )}
      {dialog?.kind === "attach" && (
        <AttachDialog task={dialog.task} onClose={() => setDialog(null)} onSaved={onChanged} />
      )}
      {dialog?.kind === "plan" && (
        <PlanDraftDialog probation={probation} onClose={() => setDialog(null)} onSaved={onChanged} />
      )}
      {dialog?.kind === "conclude" && (
        <ConcludeDialog probation={probation} onClose={() => setDialog(null)} onSaved={onChanged} />
      )}
    </div>
  );
}

function AttachDialog({ task, ...props }: DialogProps & { task: ProbationTask }) {
  const [file, setFile] = useState<File | null>(null);
  const { error, setError, mutation } = useSave(
    (token) => addAttachment(token, task.id, file!),
    props,
    "Đã đính kèm tệp cho task.",
  );
  const save = () => {
    if (!file) return setError("Vui lòng chọn tệp cần đính kèm.");
    if (file.size > 10 * 1024 * 1024) return setError("Tệp vượt quá dung lượng tối đa 10 MB.");
    setError(null);
    mutation.mutate();
  };
  return (
    <Modal isOpen onClose={props.onClose} title="Đính kèm tệp" subtitle={task.title}>
      <div className="space-y-4">
        <FileDropzone
          id="task-attachment"
          label="Tệp đính kèm *"
          hint={`PDF, DOCX, XLSX, PPTX, PNG, JPEG, ZIP; tối đa 10 MB. Còn ${5 - task.attachments.length}/5 chỗ.`}
          accept={ACCEPTED_FILES}
          files={file ? [file] : []}
          onChange={(chosen) => setFile(chosen[0] ?? null)}
          disabled={mutation.isPending}
        />
        <ErrorText error={error} />
        <DialogActions onClose={props.onClose} onConfirm={save} label="Tải lên" pending={mutation.isPending} />
      </div>
    </Modal>
  );
}

interface DialogProps {
  onClose: () => void;
  onSaved: () => void;
}

function ErrorText({ error }: { error: string | null }) {
  return error ? (
    <p role="alert" className="text-xs text-rose-600">
      {error}
    </p>
  ) : null;
}

function DialogActions({ onClose, onConfirm, label, pending }: { onClose: () => void; onConfirm: () => void; label: string; pending: boolean }) {
  return (
    <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
      <Button variant="outline" onClick={onClose}>
        Hủy
      </Button>
      <Button onClick={onConfirm} isLoading={pending}>
        {label}
      </Button>
    </div>
  );
}

function useSave<T>(run: (token: string) => Promise<T>, { onClose, onSaved }: DialogProps, success: string) {
  const { authorized } = useAuth();
  const [error, setError] = useState<string | null>(null);
  const mutation = useMutation({
    mutationFn: () => authorized(run),
    retry: false,
    onSuccess: () => {
      onSaved();
      onClose();
      showToast({ type: "success", message: success });
    },
    onError: (failure) => {
      setError(describeProbationError(failure));
      if (failure instanceof ApiError && failure.status === 409) onSaved();
    },
  });
  return { error, setError, mutation };
}

function TaskDialog({ probation, task, ...props }: DialogProps & { probation: ProbationDetail; task: ProbationTask | null }) {
  const [title, setTitle] = useState(task?.title ?? "");
  const [description, setDescription] = useState(task?.description ?? "");
  const [startsOn, setStartsOn] = useState(task?.startsOn ?? companyToday());
  const [dueAt, setDueAt] = useState(task ? toLocalInput(task.dueAt) : "");
  const input = {
    title: title.trim(),
    description: description.trim(),
    startsOn,
    dueAt: dueAt ? fromLocalInput(dueAt) : "",
  };
  const { error, setError, mutation } = useSave(
    (token) =>
      task ? updateTask(token, task.id, input, task.version) : createTask(token, probation.id, input),
    props,
    task ? "Đã cập nhật task. Nhân viên sẽ nhận được thông báo." : "Đã giao task. Nhân viên sẽ nhận được thông báo.",
  );
  const save = () => {
    if (!input.title) return setError("Vui lòng nhập tiêu đề task.");
    if (!startsOn) return setError("Vui lòng chọn ngày bắt đầu.");
    if (!dueAt) return setError("Vui lòng chọn hạn nộp.");
    if (startsOn > dueAt.slice(0, 10)) return setError("Ngày bắt đầu không được sau hạn nộp.");
    setError(null);
    mutation.mutate();
  };
  return (
    <Modal isOpen onClose={props.onClose} title={task ? "Sửa task" : "Giao task mới"} subtitle={probation.traineeName}>
      <div className="space-y-4">
        <Input label="Tiêu đề task *" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
        <Textarea label="Mô tả yêu cầu" value={description} maxLength={5000} onChange={(e) => setDescription(e.target.value)} />
        <Input
          label="Ngày bắt đầu *"
          type="date"
          value={startsOn}
          max={probation.endDate}
          onChange={(e) => setStartsOn(e.target.value)}
        />
        <Input
          label={`Hạn nộp * (giờ Việt Nam, không sau ${formatDate(probation.endDate)})`}
          type="datetime-local"
          value={dueAt}
          max={`${probation.endDate}T23:59`}
          onChange={(e) => setDueAt(e.target.value)}
        />
        {!task && <p className="text-xs text-slate-500">Có thể đính kèm tệp sau khi giao task.</p>}
        <ErrorText error={error} />
        <DialogActions onClose={props.onClose} onConfirm={save} label={task ? "Lưu" : "Giao task"} pending={mutation.isPending} />
      </div>
    </Modal>
  );
}

function DeleteDialog({ task, ...props }: DialogProps & { task: ProbationTask }) {
  const [reason, setReason] = useState("");
  const { error, setError, mutation } = useSave(
    (token) => deleteTask(token, task.id, reason.trim(), task.version),
    props,
    "Đã xóa task.",
  );
  const save = () => {
    if (!reason.trim()) return setError("Vui lòng nhập lý do xóa task.");
    setError(null);
    mutation.mutate();
  };
  return (
    <Modal isOpen onClose={props.onClose} title="Xóa task" subtitle={task.title}>
      <div className="space-y-4">
        <Textarea label="Lý do xóa *" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
        <ErrorText error={error} />
        <DialogActions onClose={props.onClose} onConfirm={save} label="Xóa task" pending={mutation.isPending} />
      </div>
    </Modal>
  );
}

function ReviewDialog({ task, ...props }: DialogProps & { task: ProbationTask }) {
  const [result, setResult] = useState<ReviewResult>("PASS");
  const [comment, setComment] = useState("");
  const revision = task.submission?.revision ?? 1;
  const { error, setError, mutation } = useSave(
    (token) => reviewSubmission(token, task.id, { result, comment: comment.trim(), revision }),
    props,
    "Đã lưu đánh giá. Nhân viên sẽ nhận được thông báo.",
  );
  const save = () => {
    if (result === "FAIL" && !comment.trim()) return setError("Đánh giá Không đạt bắt buộc có nhận xét.");
    setError(null);
    mutation.mutate();
  };
  return (
    <Modal isOpen onClose={props.onClose} title="Đánh giá bài nộp" subtitle={task.title}>
      <div className="space-y-4">
        <fieldset className="flex gap-4 text-sm">
          <legend className="text-xs font-bold text-slate-700 mb-1.5">Kết quả *</legend>
          {(["PASS", "FAIL"] as const).map((value) => (
            <label key={value} className="flex items-center gap-1.5">
              <input type="radio" name="review-result" checked={result === value} onChange={() => setResult(value)} />
              {value === "PASS" ? "Đạt" : "Không đạt"}
            </label>
          ))}
        </fieldset>
        <Textarea
          label={result === "FAIL" ? "Nhận xét *" : "Nhận xét"}
          value={comment}
          maxLength={2000}
          onChange={(e) => setComment(e.target.value)}
        />
        <p className="text-xs text-slate-500">Đánh giá chỉ lưu một lần và không sửa được.</p>
        <ErrorText error={error} />
        <DialogActions onClose={props.onClose} onConfirm={save} label="Lưu đánh giá" pending={mutation.isPending} />
      </div>
    </Modal>
  );
}

function ConcludeDialog({ probation, ...props }: DialogProps & { probation: ProbationDetail }) {
  const [result, setResult] = useState<ConclusionResult>("PASSED");
  const [note, setNote] = useState("");
  const { error, setError, mutation } = useSave(
    (token) => concludeProbation(token, probation.id, { result, note: note.trim(), version: probation.version }),
    props,
    "Đã kết luận thử việc. Nhân viên và HR sẽ nhận được thông báo.",
  );
  const save = () => {
    if (!note.trim()) return setError("Vui lòng nhập nhận xét kết luận.");
    setError(null);
    mutation.mutate();
  };
  return (
    <Modal isOpen onClose={props.onClose} title="Kết luận thử việc" subtitle={probation.traineeName}>
      <div className="space-y-4">
        <SummaryStrip summary={probation.summary} />
        <fieldset className="flex gap-4 text-sm">
          <legend className="text-xs font-bold text-slate-700 mb-1.5">Kết luận *</legend>
          {(["PASSED", "FAILED"] as const).map((value) => (
            <label key={value} className="flex items-center gap-1.5">
              <input type="radio" name="conclusion-result" checked={result === value} onChange={() => setResult(value)} />
              {value === "PASSED" ? "Đạt" : "Không đạt"}
            </label>
          ))}
        </fieldset>
        <Textarea label="Nhận xét kết luận *" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
        <p className="text-xs text-slate-500">
          Kết luận không sửa được; toàn bộ task và bài nộp của đợt sẽ bị khóa.
        </p>
        <ErrorText error={error} />
        <DialogActions onClose={props.onClose} onConfirm={save} label="Xác nhận kết luận" pending={mutation.isPending} />
      </div>
    </Modal>
  );
}
