import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { FileText, RefreshCw, Sparkles } from "lucide-react";
import { Button } from "@/shared/components/ui/Button";
import { ConfirmDialog } from "@/shared/components/ui/ConfirmDialog";
import { FileDropzone } from "@/shared/components/ui/FileDropzone";
import { Input, Textarea } from "@/shared/components/ui/Input";
import { Modal } from "@/shared/components/ui/Modal";
import { showToast } from "@/shared/components/ui/Toast";
import { useAuth } from "@/features/auth/AuthProvider";
import { assignPlan, describeProbationError, draftPlan } from "./api";
import { formatDate, fromLocalInput, toLocalInput } from "./ProbationParts";
import type { PlanDraft, PlanFilesInput, PlanTaskInput, ProbationDetail } from "./types";

const DOCUMENTS = ".pdf,.docx";
const REFERENCES_MAX = 3;
const FILE_MAX_BYTES = 10 * 1024 * 1024;
const CRITERIA_MAX = 5;
const CRITERION_MAX = 300;

/** One editable task of the draft; criteria are edited one per line. */
interface DraftRow {
  id: string;
  selected: boolean;
  title: string;
  description: string;
  criteria: string;
  startsOn: string;
  dueAt: string;
  references: number[];
}

function toRows(draft: PlanDraft): DraftRow[] {
  return draft.tasks.map((task, index) => ({
    id: `task-${index}`,
    selected: true,
    title: task.title,
    description: task.description,
    criteria: task.acceptanceCriteria.join("\n"),
    startsOn: task.startsOn,
    dueAt: toLocalInput(task.dueAt),
    references: task.referenceIndexes,
  }));
}

function criteriaOf(row: DraftRow): string[] {
  return row.criteria
    .split("\n")
    .map((line) => line.replace(/^\s*[-•]\s*/, "").trim())
    .filter(Boolean);
}

function rowProblem(row: DraftRow): string | null {
  const name = row.title.trim() || "chưa có tiêu đề";
  if (!row.title.trim() || !row.startsOn || !row.dueAt) {
    return `Task "${name}": cần tiêu đề, ngày bắt đầu và hạn nộp.`;
  }
  if (row.startsOn > row.dueAt.slice(0, 10)) return `Task "${name}": ngày bắt đầu không được sau hạn nộp.`;
  const criteria = criteriaOf(row);
  if (criteria.length > CRITERIA_MAX || criteria.some((value) => value.length > CRITERION_MAX)) {
    return `Task "${name}": tối đa ${CRITERIA_MAX} tiêu chí nghiệm thu, mỗi tiêu chí tối đa ${CRITERION_MAX} ký tự.`;
  }
  return null;
}

export function PlanDraftDialog({
  probation,
  onClose,
  onSaved,
}: {
  probation: ProbationDetail;
  onClose: () => void;
  onSaved: () => void;
}) {
  const { authorized } = useAuth();
  const [planFile, setPlanFile] = useState<File | null>(null);
  const [referenceFiles, setReferenceFiles] = useState<File[]>([]);
  const [deadline, setDeadline] = useState(probation.endDate);
  const [draft, setDraft] = useState<PlanDraft | null>(null);
  // Tài liệu đã gửi khi tạo bản nháp: số thứ tự trong bản nháp trỏ vào danh sách này.
  const [draftReferences, setDraftReferences] = useState<File[]>([]);
  const [rows, setRows] = useState<DraftRow[]>([]);
  const [dirty, setDirty] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const generate = useMutation({
    mutationFn: (input: PlanFilesInput) => authorized((token) => draftPlan(token, probation.id, input)),
    retry: false,
    onMutate: () => setError(null),
    onSuccess: (result, input) => {
      setDraft(result);
      setDraftReferences(input.referenceFiles);
      setRows(toRows(result));
      setDirty(false);
    },
    onError: (failure) => setError(describeProbationError(failure)),
  });

  const selected = rows.filter((row) => row.selected);
  const assign = useMutation({
    mutationFn: (tasks: PlanTaskInput[]) =>
      authorized((token) => assignPlan(token, probation.id, tasks, draftReferences)),
    retry: false,
    onSuccess: (created) => {
      onSaved();
      onClose();
      showToast({
        type: "success",
        message: `Đã giao ${created.length} task. Nhân viên sẽ nhận một email tổng hợp.`,
      });
    },
    onError: (failure) => setError(describeProbationError(failure)),
  });

  // Đang tạo hoặc đang giao: khóa bản nháp để không mất chỉnh sửa giữa chừng.
  const busy = generate.isPending || assign.isPending;

  const update = (id: string, patch: Partial<DraftRow>) => {
    setRows((current) => current.map((row) => (row.id === id ? { ...row, ...patch } : row)));
    setDirty(true);
  };

  const toggleReference = (row: DraftRow, index: number) =>
    update(row.id, {
      references: row.references.includes(index)
        ? row.references.filter((value) => value !== index)
        : [...row.references, index].sort((a, b) => a - b),
    });

  const start = () => {
    if (!planFile) return setError("Vui lòng chọn file kế hoạch.");
    if (referenceFiles.length > REFERENCES_MAX) return setError("Tối đa 3 tài liệu tham khảo.");
    const tooBig = [planFile, ...referenceFiles].find((file) => file.size > FILE_MAX_BYTES);
    if (tooBig) return setError(`${tooBig.name}: tệp vượt quá dung lượng tối đa 10 MB.`);
    if (!deadline) return setError("Vui lòng chọn hạn hoàn thành.");
    generate.mutate({ planFile, referenceFiles, deadline });
  };

  const regenerate = () => (dirty ? setConfirming(true) : start());

  const submit = () => {
    const problem = selected.map(rowProblem).find(Boolean);
    if (problem) return setError(problem);
    setError(null);
    assign.mutate(
      selected.map((row) => ({
        title: row.title.trim(),
        description: row.description.trim(),
        acceptanceCriteria: criteriaOf(row),
        startsOn: row.startsOn,
        dueAt: fromLocalInput(row.dueAt),
        referenceIndexes: row.references,
      })),
    );
  };

  return (
    <Modal isOpen onClose={onClose} title="Đề xuất kế hoạch thử việc" subtitle={probation.traineeName} maxWidth="4xl">
      <div className="space-y-5">
        <section aria-label="Tài liệu kế hoạch" className="space-y-3 text-sm text-slate-600">
          {!draft && (
            <p>
              Tải lên file kế hoạch, tài liệu tham khảo và hạn hoàn thành. AI sẽ chia kế hoạch thành các task theo
              ngày làm việc và đính kèm tài liệu tham khảo vào các task liên quan để nhân viên đọc.
            </p>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            <FileDropzone
              id="plan-file"
              label="File kế hoạch *"
              hint="PDF hoặc DOCX, tối đa 10 MB"
              accept={DOCUMENTS}
              files={planFile ? [planFile] : []}
              onChange={(chosen) => setPlanFile(chosen[0] ?? null)}
              disabled={busy}
            />
            <FileDropzone
              id="reference-files"
              label={`Tài liệu tham khảo (${referenceFiles.length}/${REFERENCES_MAX})`}
              hint="Tối đa 3 tệp PDF hoặc DOCX; AI đính kèm vào task liên quan"
              accept={DOCUMENTS}
              multiple
              max={REFERENCES_MAX}
              files={referenceFiles}
              onChange={setReferenceFiles}
              disabled={busy}
            />
          </div>
          <div className="sm:max-w-xs">
            <Input
              label={`Hạn hoàn thành * (không sau ${formatDate(probation.endDate)})`}
              type="date"
              value={deadline}
              max={probation.endDate}
              disabled={busy}
              onChange={(e) => setDeadline(e.target.value)}
            />
          </div>
          {!draft && (
            <>
              <p className="text-xs text-slate-500">
                Bản nháp không được lưu và chưa giao cho nhân viên cho tới khi bạn duyệt.
              </p>
              <Button leftIcon={<Sparkles className="w-4 h-4" />} isLoading={generate.isPending} onClick={start}>
                {generate.isPending ? "AI đang lập kế hoạch…" : "Tạo bản nháp"}
              </Button>
            </>
          )}
        </section>

        {draft && (
          <section aria-label="Bản nháp kế hoạch" className="space-y-3">
            <h4 className="text-sm font-bold text-slate-900">
              {draft.tasks.length} task, từ {formatDate(draft.firstDay)} đến {formatDate(draft.deadline)}
            </h4>
            {draft.truncated && (
              <p className="text-xs text-amber-800">
                Tài liệu dài nên AI chỉ đọc phần đầu:{" "}
                {draft.files
                  .filter((file) => file.truncated)
                  .map((file) => file.name)
                  .join(", ")}
                .
              </p>
            )}
            <fieldset disabled={busy} className="space-y-3">
              {rows.map((row) => (
                <div
                  key={row.id}
                  role="group"
                  aria-label={row.title || "Task chưa có tiêu đề"}
                  className={`rounded-xl border p-4 space-y-3 ${
                    row.selected ? "border-emerald-300 bg-white" : "border-slate-200 bg-slate-50 opacity-70"
                  }`}
                >
                  <label className="flex items-center gap-2 text-xs font-semibold text-slate-700">
                    <input
                      type="checkbox"
                      checked={row.selected}
                      onChange={(e) => update(row.id, { selected: e.target.checked })}
                      aria-label={`Giao task ${row.title || "chưa có tiêu đề"}`}
                    />
                    Giao task này
                  </label>
                  <Input
                    label="Tiêu đề task *"
                    value={row.title}
                    maxLength={200}
                    onChange={(e) => update(row.id, { title: e.target.value })}
                  />
                  <Textarea
                    label="Mô tả"
                    value={row.description}
                    maxLength={1500}
                    onChange={(e) => update(row.id, { description: e.target.value })}
                  />
                  <Textarea
                    label="Tiêu chí nghiệm thu (mỗi dòng một tiêu chí, tối đa 5)"
                    value={row.criteria}
                    onChange={(e) => update(row.id, { criteria: e.target.value })}
                  />
                  <div className="grid gap-3 sm:grid-cols-2">
                    <Input
                      label="Ngày bắt đầu *"
                      type="date"
                      value={row.startsOn}
                      max={probation.endDate}
                      onChange={(e) => update(row.id, { startsOn: e.target.value })}
                    />
                    <Input
                      label="Hạn nộp * (giờ Việt Nam)"
                      type="datetime-local"
                      value={row.dueAt}
                      max={`${probation.endDate}T23:59`}
                      onChange={(e) => update(row.id, { dueAt: e.target.value })}
                    />
                  </div>
                  {draftReferences.length > 0 && (
                    <div className="space-y-1">
                      <p className="text-xs font-bold text-slate-700">Tài liệu đính kèm cho nhân viên</p>
                      {draftReferences.map((file, index) => (
                        <label key={`${index}-${file.name}`} className="flex items-center gap-2 text-xs text-slate-700">
                          <input
                            type="checkbox"
                            checked={row.references.includes(index)}
                            onChange={() => toggleReference(row, index)}
                          />
                          <FileText className="w-3.5 h-3.5 text-slate-400" />
                          {file.name}
                        </label>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </fieldset>
          </section>
        )}

        {error && (
          <p role="alert" className="text-xs text-rose-600">
            {error}
          </p>
        )}

        <div className="flex flex-wrap justify-end gap-2 pt-2 border-t border-slate-100">
          {draft && (
            <Button
              variant="outline"
              leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
              isLoading={generate.isPending}
              disabled={busy}
              onClick={regenerate}
            >
              Tạo lại
            </Button>
          )}
          <Button variant="outline" onClick={onClose}>
            Hủy
          </Button>
          {draft && (
            <Button onClick={submit} isLoading={assign.isPending} disabled={busy || selected.length === 0}>
              Giao {selected.length} task
            </Button>
          )}
        </div>
      </div>

      <ConfirmDialog
        isOpen={confirming}
        title="Tạo lại bản nháp?"
        message="Các chỉnh sửa hiện tại sẽ bị thay bằng bản nháp mới từ các file đang chọn."
        confirmLabel="Tạo lại"
        onConfirm={() => {
          setConfirming(false);
          start();
        }}
        onCancel={() => setConfirming(false)}
      />
    </Modal>
  );
}
