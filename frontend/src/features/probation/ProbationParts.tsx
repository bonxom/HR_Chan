import { Download, ExternalLink, Paperclip } from "lucide-react";
import { showToast } from "@/shared/components/ui/Toast";
import { useAuth } from "@/features/auth/AuthProvider";
import { describeProbationError, downloadAttachment, downloadSubmissionFile, type ProbationRole } from "./api";
import type { Attachment, ProbationSummary, ProbationTask, Submission } from "./types";

const TZ = "Asia/Ho_Chi_Minh";

/** yyyy-mm-dd → dd/mm/yyyy (calendar date, no time zone shift). */
export function formatDate(value: string): string {
  const [year, month, day] = value.split("-");
  return `${day}/${month}/${year}`;
}

export function formatDateTime(value: string): string {
  return new Date(value).toLocaleString("vi-VN", { timeZone: TZ, dateStyle: "short", timeStyle: "short" });
}

/** ISO instant → value for <input type="datetime-local"> in company time (UTC+7). */
export function toLocalInput(value: string): string {
  const shifted = new Date(new Date(value).getTime() + 7 * 3600 * 1000);
  return shifted.toISOString().slice(0, 16);
}

/** <input type="datetime-local"> value (company time) → ISO with +07:00. */
/** Today in company time (UTC+7), YYYY-MM-DD. */
export function companyToday(): string {
  return toLocalInput(new Date().toISOString()).slice(0, 10);
}

export function fromLocalInput(value: string): string {
  return `${value}:00+07:00`;
}

export function formatSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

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

export const ACCEPTED_FILES = ".pdf,.docx,.xlsx,.pptx,.png,.jpg,.jpeg,.zip";

export function SummaryStrip({ summary }: { summary: ProbationSummary }) {
  const items: [string, number, string][] = [
    ["Tổng task", summary.total, "text-slate-900"],
    ["Đạt", summary.passed, "text-teal-700"],
    ["Không đạt", summary.failed, "text-rose-700"],
    ["Chờ đánh giá", summary.pendingReview, "text-amber-700"],
    ["Chưa nộp", summary.notSubmitted, "text-slate-700"],
    ["Quá hạn chưa nộp", summary.overdue, "text-rose-700"],
    ["Nộp muộn", summary.late, "text-orange-700"],
  ];
  return (
    <dl className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-2" aria-label="Tổng hợp kết quả thử việc">
      {items.map(([label, value, tone]) => (
        <div key={label} className="rounded-xl border border-slate-200 bg-white px-3 py-2">
          <dt className="text-[11px] text-slate-500">{label}</dt>
          <dd className={`text-lg font-bold ${tone}`}>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function TaskStatusBadge({ task }: { task: ProbationTask }) {
  const sub = task.submission;
  let label = "Chưa nộp";
  let tone = "bg-slate-100 text-slate-600 border-slate-200";
  if (sub?.result === "PASS") {
    label = "Đạt";
    tone = "bg-teal-50 text-teal-700 border-teal-200";
  } else if (sub?.result === "FAIL") {
    label = "Không đạt";
    tone = "bg-rose-50 text-rose-700 border-rose-200";
  } else if (sub) {
    label = "Chờ đánh giá";
    tone = "bg-amber-50 text-amber-700 border-amber-200";
  } else if (new Date(task.dueAt).getTime() < Date.now()) {
    label = "Quá hạn";
    tone = "bg-rose-50 text-rose-700 border-rose-200";
  }
  return <span className={`text-xs font-bold px-3 py-1 rounded-full border ${tone}`}>{label}</span>;
}

export function AttachmentList({
  role,
  task,
  onRemove,
}: {
  role: ProbationRole;
  task: ProbationTask;
  onRemove?: (attachment: Attachment) => void;
}) {
  const { authorized } = useAuth();
  if (task.attachments.length === 0) return null;
  const download = async (attachment: Attachment) => {
    try {
      const file = await authorized((token) =>
        downloadAttachment(token, role, task.id, attachment.index, attachment.fileName),
      );
      saveBlob(file.blob, file.filename);
    } catch (error) {
      showToast({ type: "error", message: describeProbationError(error) });
    }
  };
  return (
    <ul className="flex flex-wrap gap-2" aria-label="Tệp đính kèm">
      {task.attachments.map((attachment) => (
        <li
          key={attachment.index}
          className="flex items-center gap-1.5 text-xs bg-slate-50 border border-slate-200 rounded-lg px-2 py-1"
        >
          <Paperclip className="w-3.5 h-3.5 text-slate-400" />
          <button type="button" className="text-emerald-700 hover:underline" onClick={() => void download(attachment)}>
            {attachment.fileName}
          </button>
          <span className="text-slate-400">({formatSize(attachment.sizeBytes)})</span>
          {onRemove && (
            <button
              type="button"
              className="text-rose-600 hover:underline ml-1"
              aria-label={`Gỡ tệp ${attachment.fileName}`}
              onClick={() => onRemove(attachment)}
            >
              Gỡ
            </button>
          )}
        </li>
      ))}
    </ul>
  );
}

export function SubmissionView({ role, task, submission }: { role: ProbationRole; task: ProbationTask; submission: Submission }) {
  const { authorized } = useAuth();
  const download = async () => {
    try {
      const file = await authorized((token) =>
        downloadSubmissionFile(token, role, task.id, submission.fileName ?? "bai-nop"),
      );
      saveBlob(file.blob, file.filename);
    } catch (error) {
      showToast({ type: "error", message: describeProbationError(error) });
    }
  };
  return (
    <div className="p-3 bg-slate-50 border border-slate-200 rounded-xl text-xs text-slate-700 space-y-1.5">
      <p>
        Đã nộp lúc <strong>{formatDateTime(submission.submittedAt)}</strong> (lần {submission.revision})
        {submission.late && <span className="ml-1 font-bold text-orange-700">– Nộp muộn</span>}
      </p>
      {submission.contentLink && (
        <p className="flex items-center gap-1">
          <ExternalLink className="w-3.5 h-3.5 text-slate-400" />
          <a
            href={submission.contentLink}
            target="_blank"
            rel="noopener noreferrer"
            className="text-emerald-700 hover:underline break-all"
          >
            {submission.contentLink}
          </a>
        </p>
      )}
      {submission.fileName && (
        <p className="flex items-center gap-1">
          <Download className="w-3.5 h-3.5 text-slate-400" />
          <button type="button" className="text-emerald-700 hover:underline" onClick={() => void download()}>
            {submission.fileName}
          </button>
          {submission.sizeBytes !== null && <span className="text-slate-400">({formatSize(submission.sizeBytes)})</span>}
        </p>
      )}
      {submission.note && <p className="whitespace-pre-line">Ghi chú: {submission.note}</p>}
      {submission.result && (
        <p className="pt-1 border-t border-slate-200">
          <span className="font-bold">Đánh giá: {submission.result === "PASS" ? "Đạt" : "Không đạt"}</span>
          {submission.reviewComment && <span className="whitespace-pre-line"> – {submission.reviewComment}</span>}
        </p>
      )}
    </div>
  );
}
