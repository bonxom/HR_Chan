import type { FC } from 'react';
import { Link } from 'react-router';
import { Sparkles } from 'lucide-react';
import type { RecommendedJob } from './types';

const dateFormatter = new Intl.DateTimeFormat('vi-VN', { day: '2-digit', month: '2-digit', year: 'numeric' });

function formatDeadline(value: string | null) {
  if (!value) return null;
  const date = new Date(`${value}T00:00:00`);
  return Number.isNaN(date.getTime()) ? value : dateFormatter.format(date);
}

interface RecommendedJobsProps {
  items: RecommendedJob[];
  chosenJobId: number | null;
  onChoose: (jobId: number) => void;
  onShowAll: () => void;
}

/** UC2.03: up to five open jobs matching the CV, best first, each with its score and reasons. */
export const RecommendedJobs: FC<RecommendedJobsProps> = ({ items, chosenJobId, onChoose, onShowAll }) => (
  <fieldset className="space-y-3">
    <legend className="mb-2 flex items-center gap-1.5 text-[13px] font-medium text-ink">
      <Sparkles className="h-4 w-4 text-brand" /> Vị trí phù hợp với CV của bạn
    </legend>
    {items.map((job) => {
      const chosen = chosenJobId === job.jobId;
      const deadline = formatDeadline(job.deadline);
      return (
        <div
          key={job.jobId}
          className={`rounded-xl border p-3 transition-colors ${
            chosen ? 'border-brand bg-brand-soft/60' : 'border-line bg-surface/70'
          }`}
        >
          <label className="flex cursor-pointer items-start gap-3 text-sm">
            <input
              type="radio"
              name="apply-job"
              checked={chosen}
              onChange={() => onChoose(job.jobId)}
              className="mt-1"
            />
            <span className="min-w-0 flex-1">
              <span className="font-semibold text-ink">{job.title}</span>
              <span className="block text-xs text-ink-muted">
                {[job.department, job.location, deadline && `Hạn nộp ${deadline}`].filter(Boolean).join(' · ')}
              </span>
            </span>
            <span className="flex shrink-0 flex-col items-end gap-1" aria-label={`Độ phù hợp ${job.score} trên 100`}>
              <span className="text-sm font-semibold tabular-nums text-brand-ink">{job.score}</span>
              <span className="h-1.5 w-16 overflow-hidden rounded-full bg-ink/5">
                <span className="block h-full rounded-full bg-brand" style={{ width: `${job.score}%` }} />
              </span>
            </span>
          </label>
          {job.reasons.length > 0 && (
            <ul className="mt-2 space-y-0.5 pl-7 text-xs text-ink-muted">
              {job.reasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          )}
          <Link
            to={`/jobs/${job.jobId}`}
            target="_blank"
            rel="noreferrer"
            aria-label={`Xem chi tiết ${job.title}`}
            className="mt-2 inline-block pl-7 text-xs font-medium text-brand hover:underline"
          >
            Xem chi tiết
          </Link>
        </div>
      );
    })}
    <button type="button" onClick={onShowAll} className="text-xs font-medium text-brand hover:underline">
      Xem tất cả vị trí
    </button>
  </fieldset>
);
