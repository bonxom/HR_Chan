import React from 'react';
import { MapPin } from 'lucide-react';
import { formatDate } from '../jobs/format';
import type { FitLevel, JobMatchResult } from './types';

const FIT_LABELS: Record<FitLevel, { label: string; className: string }> = {
  HIGH: { label: 'Rất phù hợp', className: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  MEDIUM: { label: 'Phù hợp', className: 'bg-sky-50 text-sky-700 border-sky-200' },
  LOW: { label: 'Có thể phù hợp', className: 'bg-slate-50 text-slate-600 border-slate-200' },
};

const NOTICES: Record<'no_match' | 'fallback', string> = {
  no_match: 'Chưa tìm thấy vị trí thật sự khớp với hồ sơ của bạn. Dưới đây là các vị trí đang tuyển.',
  fallback: 'Hiện chưa gợi ý được theo hồ sơ của bạn, dưới đây là các vị trí đang tuyển.',
};

interface MatchResultsProps {
  result: JobMatchResult;
  chosenJobId: number | null;
  onChoose: (jobId: number) => void;
  onShowAll: () => void;
}

/** Gợi ý việc làm (UC2.03) trong form ứng tuyển: chọn một vị trí rồi tiếp tục nộp hồ sơ. */
export const MatchResults: React.FC<MatchResultsProps> = ({ result, chosenJobId, onChoose, onShowAll }) => (
  <fieldset className="space-y-3">
    <legend className="mb-2 text-xs font-bold text-slate-600">
      {result.status === 'ok' ? 'Vị trí phù hợp với bạn' : 'Chọn vị trí ứng tuyển'}
    </legend>
    {result.status !== 'ok' && <p className="text-xs text-slate-500">{NOTICES[result.status]}</p>}
    {result.items.length === 0 && <p className="text-xs text-slate-500">Hiện chưa có vị trí đang nhận hồ sơ.</p>}
    {result.items.map((item) => {
      const fit = item.fitLevel ? FIT_LABELS[item.fitLevel] : null;
      const chosen = chosenJobId === item.jobId;
      return (
        <div
          key={item.jobId}
          className={`rounded-xl border p-3 text-sm ${chosen ? 'border-emerald-500 bg-emerald-50/60' : 'border-slate-200'}`}
        >
          <label className="flex cursor-pointer items-start gap-3">
            <input
              type="radio"
              name="apply-job"
              checked={chosen}
              onChange={() => onChoose(item.jobId)}
              className="mt-1"
            />
            <span className="flex-1">
              <span className="flex flex-wrap items-center gap-2">
                <span className="font-bold text-slate-900">{item.title}</span>
                {fit && (
                  <span className={`rounded-md border px-2 py-0.5 text-[11px] font-semibold ${fit.className}`}>
                    {fit.label}
                  </span>
                )}
              </span>
              <span className="mt-0.5 flex flex-wrap items-center gap-x-3 text-xs text-slate-500">
                <span>{item.departmentName}</span>
                {item.location && (
                  <span className="inline-flex items-center gap-1">
                    <MapPin className="h-3 w-3" />
                    {item.location}
                  </span>
                )}
                <span>Hạn nộp: {formatDate(item.deadline)}</span>
              </span>
            </span>
          </label>
          {(item.reasons.length > 0 || item.missingRequirements.length > 0) && (
            <div className="mt-2 grid gap-2 pl-7 text-xs text-slate-600 sm:grid-cols-2">
              {item.reasons.length > 0 && (
                <div>
                  <p className="font-semibold text-slate-700">Vì sao phù hợp</p>
                  <ul className="mt-1 list-disc space-y-0.5 pl-4">
                    {item.reasons.map((reason) => (
                      <li key={reason}>{reason}</li>
                    ))}
                  </ul>
                </div>
              )}
              {item.missingRequirements.length > 0 && (
                <div>
                  <p className="font-semibold text-slate-700">Cần bổ sung</p>
                  <ul className="mt-1 list-disc space-y-0.5 pl-4">
                    {item.missingRequirements.map((missing) => (
                      <li key={missing}>{missing}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
          <a
            href={`/jobs/${item.jobId}`}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={`Xem chi tiết ${item.title}`}
            className="mt-2 inline-block pl-7 text-xs font-medium text-emerald-700 hover:underline"
          >
            Xem chi tiết
          </a>
        </div>
      );
    })}
    <button type="button" onClick={onShowAll} className="text-xs font-medium text-slate-600 underline">
      Xem tất cả vị trí đang tuyển
    </button>
  </fieldset>
);
