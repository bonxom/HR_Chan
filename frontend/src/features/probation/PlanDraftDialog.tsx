import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { RefreshCw, Sparkles } from "lucide-react";
import { Button } from "@/shared/components/ui/Button";
import { ConfirmDialog } from "@/shared/components/ui/ConfirmDialog";
import { Input, Textarea } from "@/shared/components/ui/Input";
import { Modal } from "@/shared/components/ui/Modal";
import { showToast } from "@/shared/components/ui/Toast";
import { useAuth } from "@/features/auth/AuthProvider";
import { assignPlan, describeProbationError, draftPlan } from "./api";
import { formatDate, fromLocalInput, toLocalInput } from "./ProbationParts";
import type { FocusArea, PlanDraft, PlanTaskInput, ProbationDetail } from "./types";

const CRITERIA_MAX = 5;
const CRITERION_MAX = 300;

/** One editable task of the draft; criteria are edited one per line. */
interface DraftRow {
  id: string;
  phaseLabel: string;
  selected: boolean;
  title: string;
  description: string;
  criteria: string;
  dueAt: string;
  focusArea: string | null;
}

const SOURCE_LABEL: Record<FocusArea["source"], string> = {
  screening: "Sàng lọc CV",
  interview: "Phỏng vấn",
};

function toRows(draft: PlanDraft): DraftRow[] {
  return draft.phases.flatMap((phase) =>
    phase.tasks.map((task, index) => ({
      id: `${phase.key}-${index}`,
      phaseLabel: phase.label,
      selected: true,
      title: task.title,
      description: task.description,
      criteria: task.acceptanceCriteria.join("\n"),
      dueAt: toLocalInput(task.dueAt),
      focusArea: task.focusArea,
    })),
  );
}

function criteriaOf(row: DraftRow): string[] {
  return row.criteria
    .split("\n")
    .map((line) => line.replace(/^\s*[-•]\s*/, "").trim())
    .filter(Boolean);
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
  const [draft, setDraft] = useState<PlanDraft | null>(null);
  const [rows, setRows] = useState<DraftRow[]>([]);
  const [dirty, setDirty] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const generate = useMutation({
    mutationFn: () => authorized((token) => draftPlan(token, probation.id)),
    retry: false,
    onMutate: () => setError(null),
    onSuccess: (result) => {
      setDraft(result);
      setRows(toRows(result));
      setDirty(false);
    },
    onError: (failure) => setError(describeProbationError(failure)),
  });

  const selected = rows.filter((row) => row.selected);
  const assign = useMutation({
    mutationFn: (tasks: PlanTaskInput[]) => authorized((token) => assignPlan(token, probation.id, tasks)),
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

  // Đang tạo lại hoặc đang giao: khóa bản nháp để không mất chỉnh sửa giữa chừng.
  const busy = generate.isPending || assign.isPending;

  const update = (id: string, patch: Partial<DraftRow>) => {
    setRows((current) => current.map((row) => (row.id === id ? { ...row, ...patch } : row)));
    setDirty(true);
  };

  const regenerate = () => (dirty ? setConfirming(true) : generate.mutate());

  const submit = () => {
    const missing = selected.find((row) => !row.title.trim() || !row.dueAt);
    if (missing) return setError("Mỗi task được chọn cần có tiêu đề và hạn nộp.");
    const invalid = selected.find((row) => {
      const criteria = criteriaOf(row);
      return criteria.length > CRITERIA_MAX || criteria.some((value) => value.length > CRITERION_MAX);
    });
    if (invalid) {
      return setError(
        `Task "${invalid.title.trim()}": tối đa ${CRITERIA_MAX} tiêu chí nghiệm thu, mỗi tiêu chí tối đa ${CRITERION_MAX} ký tự.`,
      );
    }
    setError(null);
    assign.mutate(
      selected.map((row) => ({
        title: row.title.trim(),
        description: row.description.trim(),
        acceptanceCriteria: criteriaOf(row),
        dueAt: fromLocalInput(row.dueAt),
      })),
    );
  };

  return (
    <Modal isOpen onClose={onClose} title="Đề xuất kế hoạch thử việc" subtitle={probation.traineeName} maxWidth="4xl">
      <div className="space-y-5">
        {!draft && (
          <div className="space-y-3 text-sm text-slate-600">
            <p>
              AI tổng hợp yêu cầu công việc của vị trí {probation.jobTitle}, thời lượng thử việc (
              {formatDate(probation.startDate)} – {formatDate(probation.endDate)}) và các điểm cần bồi dưỡng
              từ vòng tuyển dụng, rồi đề xuất task theo từng giai đoạn: tuần 1–2, tháng 1, tháng 2.
            </p>
            <p className="text-xs text-slate-500">
              Bản nháp không được lưu và chưa giao cho nhân viên cho tới khi bạn duyệt.
            </p>
            <Button
              leftIcon={<Sparkles className="w-4 h-4" />}
              isLoading={generate.isPending}
              onClick={() => generate.mutate()}
            >
              {generate.isPending ? "AI đang lập kế hoạch…" : "Tạo bản nháp"}
            </Button>
          </div>
        )}

        {draft && (
          <>
            <section aria-label="Điểm cần bồi dưỡng" className="space-y-2">
              <h4 className="text-sm font-bold text-slate-900">Điểm cần bồi dưỡng từ vòng tuyển dụng</h4>
              {draft.focusAreas.length === 0 ? (
                <p className="text-xs text-slate-500">
                  {draft.focusAvailable
                    ? "Không có tiêu chí nào bị đánh giá thấp; kế hoạch dựa trên nhận xét phỏng vấn và yêu cầu công việc."
                    : "Chưa có kết quả sàng lọc hay phỏng vấn; kế hoạch dựa trên yêu cầu công việc."}
                </p>
              ) : (
                <ul className="flex flex-wrap gap-2">
                  {draft.focusAreas.map((area) => (
                    <li
                      key={area.name}
                      className="rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs text-amber-900"
                      title={area.detail ?? undefined}
                    >
                      <span className="font-semibold">{area.name}</span> · {SOURCE_LABEL[area.source]}
                    </li>
                  ))}
                </ul>
              )}
            </section>

            {draft.phases.map((phase) => (
              <section key={phase.key} aria-label={phase.label}>
                <fieldset disabled={busy} className="space-y-3">
                <h4 className="text-sm font-bold text-slate-900">
                  {phase.label}{" "}
                  <span className="font-normal text-slate-500">
                    ({formatDate(phase.startsOn)} – {formatDate(phase.endsOn)})
                  </span>
                </h4>
                {rows
                  .filter((row) => row.id.startsWith(`${phase.key}-`))
                  .map((row) => (
                    <div
                      key={row.id}
                      className={`rounded-xl border p-4 space-y-3 ${
                        row.selected ? "border-emerald-300 bg-white" : "border-slate-200 bg-slate-50 opacity-70"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <label className="flex items-center gap-2 text-xs font-semibold text-slate-700">
                          <input
                            type="checkbox"
                            checked={row.selected}
                            onChange={(e) => update(row.id, { selected: e.target.checked })}
                            aria-label={`Giao task ${row.title || "chưa có tiêu đề"}`}
                          />
                          Giao task này
                        </label>
                        {row.focusArea && (
                          <span className="text-xs text-amber-800">Bồi dưỡng: {row.focusArea}</span>
                        )}
                      </div>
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
                      <Input
                        label={`Hạn nộp * (giờ Việt Nam, không sau ${formatDate(probation.endDate)})`}
                        type="datetime-local"
                        value={row.dueAt}
                        max={`${probation.endDate}T23:59`}
                        onChange={(e) => update(row.id, { dueAt: e.target.value })}
                      />
                    </div>
                  ))}
                </fieldset>
              </section>
            ))}
          </>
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
        message="Các chỉnh sửa hiện tại sẽ bị thay bằng bản nháp mới."
        confirmLabel="Tạo lại"
        onConfirm={() => {
          setConfirming(false);
          generate.mutate();
        }}
        onCancel={() => setConfirming(false)}
      />
    </Modal>
  );
}
