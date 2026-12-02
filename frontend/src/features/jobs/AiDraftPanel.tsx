import { useId, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import { useAuth } from "@/features/auth/AuthProvider";
import { Button } from "@/shared/components/ui/Button";
import { Input, Textarea } from "@/shared/components/ui/Input";
import { describeJobError, generateJobDraft } from "./api";
import type { Department, JobDraft, JobDraftRequest } from "./types";
import { LIMITS } from "./validation";

interface AiDraftPanelProps {
  departments: Department[];
  /** Values already typed in the job form, used to pre-fill the brief when the panel opens. */
  initial: { title: string; departmentId: string; workMode: string };
  disabled?: boolean;
  onDraft: (draft: JobDraft, request: JobDraftRequest) => void;
}

interface Brief {
  title: string;
  level: string;
  keySkills: string;
  departmentId: string;
  workMode: string;
  notes: string;
}

const LEVEL_MAX = 50;
const KEY_SKILLS_MAX = 500;
const NOTES_MAX = 1000;

/** Sinh nháp JD và bộ tiêu chí bằng AI; chỉ điền vào form, HR tự kiểm tra rồi lưu/đăng. */
export function AiDraftPanel({ departments, initial, disabled = false, onDraft }: AiDraftPanelProps) {
  const { authorized } = useAuth();
  const panelId = useId();
  const departmentId = `${panelId}-department`;
  const [open, setOpen] = useState(false);
  const [brief, setBrief] = useState<Brief>({
    title: "",
    level: "",
    keySkills: "",
    departmentId: "",
    workMode: "",
    notes: "",
  });

  const mutation = useMutation({
    mutationFn: (request: JobDraftRequest) => authorized((token) => generateJobDraft(token, request)),
    onSuccess: (draft, request) => onDraft(draft, request),
  });

  const toggle = () => {
    if (!open) {
      // Mở panel: lấy sẵn các ô HR đã nhập ở form để không phải gõ lại.
      setBrief((current) => ({
        ...current,
        title: current.title || initial.title,
        departmentId: current.departmentId || initial.departmentId,
        workMode: current.workMode || initial.workMode,
      }));
    }
    setOpen(!open);
  };

  const set = (key: keyof Brief) => (event: { target: { value: string } }) =>
    setBrief((current) => ({ ...current, [key]: event.target.value }));

  const ready =
    brief.title.trim() !== "" &&
    brief.level.trim() !== "" &&
    brief.keySkills.trim() !== "" &&
    brief.departmentId !== "" &&
    brief.workMode.trim() !== "";

  const generate = () => {
    if (!ready || mutation.isPending) return;
    mutation.mutate({ ...brief, departmentId: Number(brief.departmentId) });
  };

  const activeDepartments = departments.filter((item) => item.isActive);

  return (
    <div className="rounded-lg border border-indigo-200 bg-indigo-50/60">
      <button
        type="button"
        onClick={toggle}
        aria-expanded={open}
        aria-controls={panelId}
        disabled={disabled}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm font-semibold text-indigo-800"
      >
        <Sparkles className="h-4 w-4" aria-hidden />
        Sinh nháp bằng AI
      </button>
      {open && (
        <div id={panelId} className="space-y-3 border-t border-indigo-100 px-3 pb-3 pt-3">
          <p className="text-xs text-slate-600">
            Nhập yêu cầu ngắn; AI sẽ điền mô tả, yêu cầu, quyền lợi và bộ tiêu chí chấm điểm. Hãy kiểm tra lại
            trước khi lưu hoặc đăng tin.
          </p>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Input label="Vị trí cần tuyển" maxLength={LIMITS.title} value={brief.title} onChange={set("title")} />
            <Input
              label="Cấp bậc"
              maxLength={LEVEL_MAX}
              placeholder="Junior, Senior, Trưởng nhóm..."
              value={brief.level}
              onChange={set("level")}
            />
            <div>
              <label htmlFor={departmentId} className="mb-1.5 block text-xs font-semibold text-slate-600">
                Phòng ban cần tuyển
              </label>
              <select
                id={departmentId}
                value={brief.departmentId}
                onChange={set("departmentId")}
                className="w-full rounded-lg border border-slate-300 bg-white p-2 text-sm"
              >
                <option value="">Chọn phòng ban</option>
                {activeDepartments.map((item) => (
                  <option key={item.id} value={String(item.id)}>
                    {item.name}
                  </option>
                ))}
              </select>
            </div>
            <Input
              label="Hình thức"
              maxLength={LIMITS.workMode}
              placeholder="Toàn thời gian – Hybrid"
              value={brief.workMode}
              onChange={set("workMode")}
            />
          </div>
          <Input
            label="Kỹ năng chính"
            maxLength={KEY_SKILLS_MAX}
            placeholder="Python, FastAPI, PostgreSQL"
            value={brief.keySkills}
            onChange={set("keySkills")}
          />
          <Textarea label="Ghi chú thêm" rows={2} maxLength={NOTES_MAX} value={brief.notes} onChange={set("notes")} />
          {mutation.isError && (
            <p role="alert" className="text-xs text-rose-600">
              {describeJobError(mutation.error)}
            </p>
          )}
          <div className="flex items-center justify-end gap-2">
            {!ready && <span className="text-xs text-slate-500">Nhập đủ các ô (trừ ghi chú) để tạo nháp.</span>}
            <Button onClick={generate} disabled={!ready || mutation.isPending || disabled}>
              {mutation.isPending ? "Đang tạo nháp..." : "Tạo nháp"}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
