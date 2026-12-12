import React, { useState } from 'react';
import { Link } from 'react-router';
import { useMutation } from '@tanstack/react-query';
import { AlertCircle, ArrowRight, Info, MapPin, Search, Sparkles } from 'lucide-react';
import { Button } from '@/shared/components/ui/Button';
import { env } from '@/configs/env';
import { ApiError } from '@/shared/services/client';
import { TurnstileWidget } from '../candidates/TurnstileWidget';
import { validateCvFile, withRetry } from '../candidates/validation';
import { formatDate } from '../jobs/format';
import { findJobMatches } from './api';
import type { FitLevel, JobMatchItem, JobMatchResult } from './types';

const NEEDS_MAX = 1000;

type Field = 'needs' | 'file' | 'captcha';
type Errors = Partial<Record<Field, string>>;

const SERVER_FIELDS: Record<string, Field> = { needs: 'needs', file: 'file', captcha_token: 'captcha' };

const FIT_LABELS: Record<FitLevel, { label: string; className: string }> = {
  HIGH: { label: 'Rất phù hợp', className: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  MEDIUM: { label: 'Phù hợp', className: 'bg-sky-50 text-sky-700 border-sky-200' },
  LOW: { label: 'Có thể phù hợp', className: 'bg-slate-50 text-slate-600 border-slate-200' },
};

const NOTICES: Record<'no_match' | 'fallback', string> = {
  no_match:
    'Chưa tìm thấy vị trí thật sự khớp với nhu cầu của bạn. Dưới đây là các vị trí đang tuyển, bạn có thể xem thử.',
  fallback: 'Hiện chưa gợi ý được theo hồ sơ của bạn, dưới đây là các vị trí đang tuyển.',
};

function serverErrors(error: unknown): { fields: Errors; general?: string } {
  if (!(error instanceof ApiError)) return { fields: {}, general: 'Không kết nối được máy chủ. Vui lòng thử lại.' };
  if (error.status === 413 || error.status === 415) return { fields: { file: error.message } };
  if (error.status === 422 && error.validationIssues) {
    const fields: Errors = {};
    for (const issue of error.validationIssues) {
      const target = SERVER_FIELDS[String(issue.loc[issue.loc.length - 1])];
      if (target && !fields[target]) fields[target] = issue.msg;
    }
    if (Object.keys(fields).length > 0) return { fields };
  }
  return { fields: {}, general: withRetry(error.message, error.retryAfter, error.status === 429) };
}

const MatchCard: React.FC<{ item: JobMatchItem }> = ({ item }) => {
  const fit = item.fitLevel ? FIT_LABELS[item.fitLevel] : null;
  return (
    <article
      aria-labelledby={`match-${item.jobId}`}
      className="rounded-2xl border border-slate-200 bg-white p-5 sm:p-6 shadow-xs space-y-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 id={`match-${item.jobId}`} className="text-lg font-bold text-slate-900">
            {item.title}
          </h3>
          <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
            <span>{item.departmentName}</span>
            {item.workMode && <span>{item.workMode}</span>}
            {item.location && (
              <span className="inline-flex items-center gap-1">
                <MapPin className="h-3.5 w-3.5" />
                {item.location}
              </span>
            )}
            <span>Hạn nộp: {formatDate(item.deadline)}</span>
          </p>
        </div>
        {fit && (
          <span className={`rounded-md border px-2.5 py-1 text-xs font-semibold ${fit.className}`}>{fit.label}</span>
        )}
      </div>

      {item.reasons.length > 0 && (
        <section>
          <h4 className="text-xs font-bold text-slate-700">Vì sao phù hợp</h4>
          <ul className="mt-1.5 list-disc space-y-1 pl-5 text-sm text-slate-600">
            {item.reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </section>
      )}
      {item.missingRequirements.length > 0 && (
        <section>
          <h4 className="text-xs font-bold text-slate-700">Cần bổ sung</h4>
          <ul className="mt-1.5 list-disc space-y-1 pl-5 text-sm text-slate-600">
            {item.missingRequirements.map((missing) => (
              <li key={missing}>{missing}</li>
            ))}
          </ul>
        </section>
      )}

      <div className="flex flex-wrap gap-3 pt-1">
        <Link
          to={`/jobs/${item.jobId}`}
          aria-label={`Xem chi tiết ${item.title}`}
          className="inline-flex h-9 items-center rounded-control border border-slate-300 px-4 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          Xem chi tiết
        </Link>
        <Link
          to={`/jobs/${item.jobId}?apply=1`}
          aria-label={`Ứng tuyển ${item.title}`}
          className="inline-flex h-9 items-center gap-1.5 rounded-control bg-brand px-4 text-sm font-medium text-white hover:bg-brand-hover"
        >
          Ứng tuyển <ArrowRight className="h-4 w-4" />
        </Link>
      </div>
    </article>
  );
};

export const JobMatchPage: React.FC = () => {
  const [needs, setNeeds] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [captchaToken, setCaptchaToken] = useState<string | null>(null);
  const [captchaReset, setCaptchaReset] = useState(0);
  const [errors, setErrors] = useState<Errors>({});
  const [general, setGeneral] = useState('');
  const [result, setResult] = useState<JobMatchResult | null>(null);

  const mutation = useMutation({
    mutationFn: findJobMatches,
    onSettled: () => {
      // Token Turnstile chỉ dùng được một lần.
      setCaptchaToken(null);
      setCaptchaReset((n) => n + 1);
    },
    onSuccess: (data) => {
      setResult(data);
      setErrors({});
      setGeneral('');
    },
    onError: (error) => {
      const { fields, general: message } = serverErrors(error);
      setErrors(fields);
      setGeneral(message ?? '');
    },
  });

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (mutation.isPending) return;
    const found: Errors = {};
    if (!needs.trim() && !file) found.needs = 'Vui lòng mô tả công việc bạn đang tìm hoặc đính kèm CV.';
    if (needs.length > NEEDS_MAX) found.needs = `Nhu cầu tìm việc tối đa ${NEEDS_MAX} ký tự.`;
    const fileProblem = validateCvFile(file);
    if (file && fileProblem) found.file = fileProblem;
    if (!captchaToken) found.captcha = 'Vui lòng hoàn thành CAPTCHA.';
    setErrors(found);
    setGeneral('');
    if (Object.keys(found).length > 0 || !captchaToken) return;
    mutation.mutate({ needs, file, captchaToken });
  };

  return (
    <div className="mx-auto max-w-4xl px-4 py-10 sm:px-6 sm:py-14">
      <p className="mb-3 inline-flex items-center gap-2 text-sm font-medium text-brand">
        <Sparkles className="h-4 w-4" /> Gợi ý việc làm
      </p>
      <h1 className="text-3xl font-bold tracking-tight text-slate-900 sm:text-4xl">Tìm vị trí phù hợp với bạn</h1>
      <p className="mt-3 max-w-2xl text-[15px] leading-relaxed text-slate-600">
        Mô tả công việc bạn mong muốn và đính kèm CV nếu muốn. CV chỉ dùng để gợi ý, không được lưu lại và không phải
        là hồ sơ ứng tuyển. Khi chọn được vị trí, bấm <strong>Ứng tuyển</strong> để nộp hồ sơ chính thức.
      </p>

      <form onSubmit={submit} noValidate className="mt-8 space-y-5 rounded-2xl border border-slate-200 bg-white p-5 sm:p-6">
        {general && (
          <div role="alert" className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{general}</span>
          </div>
        )}
        <div>
          <label htmlFor="match-needs" className="mb-1.5 block text-xs font-semibold text-slate-600">
            Bạn đang tìm công việc như thế nào?
          </label>
          <textarea
            id="match-needs"
            rows={4}
            maxLength={NEEDS_MAX}
            value={needs}
            placeholder="Ví dụ: Lập trình viên backend Python, 2 năm kinh nghiệm, muốn làm tại Hà Nội"
            aria-invalid={errors.needs ? true : undefined}
            aria-describedby={errors.needs ? 'match-needs-error' : undefined}
            onChange={(e) => {
              setNeeds(e.target.value);
              setErrors((current) => ({ ...current, needs: undefined }));
            }}
            className={`block w-full rounded-lg border p-3 text-sm ${errors.needs ? 'border-rose-400' : 'border-slate-300'}`}
          />
          {errors.needs && (
            <p id="match-needs-error" className="mt-1 text-xs text-rose-600">
              {errors.needs}
            </p>
          )}
        </div>

        <div>
          <label htmlFor="match-cv" className="mb-1.5 block text-xs font-semibold text-slate-600">
            CV (tuỳ chọn, .pdf hoặc .docx, tối đa 5 MB)
          </label>
          <input
            id="match-cv"
            type="file"
            accept=".pdf,.docx"
            aria-invalid={errors.file ? true : undefined}
            aria-describedby={errors.file ? 'match-cv-error' : undefined}
            onChange={(e) => {
              const selected = e.target.files?.[0] ?? null;
              setFile(selected);
              setErrors((current) => ({ ...current, file: selected ? validateCvFile(selected) : undefined }));
            }}
            className={`block w-full rounded-lg border p-2 text-xs text-slate-600 file:mr-3 file:rounded-lg file:border-0 file:bg-emerald-50 file:px-3 file:py-2 file:text-xs file:font-semibold file:text-emerald-700 ${
              errors.file ? 'border-rose-400' : 'border-slate-300'
            }`}
          />
          {errors.file && (
            <p id="match-cv-error" className="mt-1 text-xs text-rose-600">
              {errors.file}
            </p>
          )}
        </div>

        <div className="overflow-x-auto">
          <TurnstileWidget siteKey={env.turnstileSiteKey} action="apply" resetKey={captchaReset} onToken={setCaptchaToken} />
          {errors.captcha && <p className="mt-1 text-xs text-rose-600">{errors.captcha}</p>}
        </div>

        <div className="flex justify-end">
          <Button type="submit" isLoading={mutation.isPending} leftIcon={<Search className="h-4 w-4" />}>
            Tìm việc phù hợp
          </Button>
        </div>
      </form>

      {mutation.isPending && (
        <p role="status" className="mt-8 text-sm text-slate-500">
          Đang tìm vị trí phù hợp với bạn...
        </p>
      )}

      {result && !mutation.isPending && (
        <section aria-labelledby="match-results" className="mt-10 space-y-4">
          <h2 id="match-results" className="text-xl font-bold text-slate-900">
            {result.status === 'ok' ? 'Vị trí gợi ý cho bạn' : 'Các vị trí đang tuyển'}
          </h2>
          {result.status !== 'ok' && (
            <p role="status" className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
              <Info className="mt-0.5 h-4 w-4 shrink-0" />
              {NOTICES[result.status]}
            </p>
          )}
          {result.items.length === 0 ? (
            <p className="text-sm text-slate-500">Hiện chưa có vị trí đang nhận hồ sơ.</p>
          ) : (
            result.items.map((item) => <MatchCard key={item.jobId} item={item} />)
          )}
        </section>
      )}
    </div>
  );
};
