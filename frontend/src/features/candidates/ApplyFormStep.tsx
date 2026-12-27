import { AlertCircle } from 'lucide-react';
import { Button } from '../../shared/components/ui/Button';
import { Input } from '../../shared/components/ui/Input';
import { env } from '../../configs/env';
import { RetentionConsentText } from './RetentionConsentText';
import { TurnstileWidget } from './TurnstileWidget';
import { APPLY_FIELD_ORDER } from './validation';
import { FIELD_IDS, type ApplyFlow, type TargetJob } from './useApplyFlow';

const FIELD_BASE =
  'block w-full text-xs text-slate-600 file:mr-3 file:rounded-lg file:border-0 file:bg-emerald-50 file:px-3 file:py-2 file:text-xs file:font-semibold file:text-emerald-700';

export function ApplyAlert({ message }: { message: string }) {
  return (
    <div role="alert" className="flex items-start gap-2 p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-700">
      <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
      <span>{message}</span>
    </div>
  );
}

export function ApplyFormStep({
  flow,
  preselectedJob,
}: {
  flow: ApplyFlow;
  preselectedJob?: TargetJob | null;
}) {
  const {
    general,
    firstInvalid,
    errors,
    fullName,
    setFullName,
    email,
    setEmail,
    phone,
    setPhone,
    file,
    needs,
    setNeeds,
    captchaReset,
    setCaptchaToken,
    clearError,
    describe,
    handleFileChange,
    handleConsentChange,
    policy,
    retentionMonths,
    consent,
    isBusy,
    handleUpload,
    close,
  } = flow;

  return (
    <form onSubmit={handleUpload} noValidate className="space-y-5">
      {general && <ApplyAlert message={general} />}
      {firstInvalid && (
        <section
          id="apply-summary"
          tabIndex={-1}
          aria-labelledby="apply-summary-title"
          className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-700 outline-none"
        >
          <h4 id="apply-summary-title" className="font-semibold mb-1">
            Vui lòng kiểm tra lại các thông tin sau:
          </h4>
          <ul className="list-disc pl-4 space-y-0.5">
            {APPLY_FIELD_ORDER.filter((field) => errors[field]).map((field) => (
              <li key={field}>{errors[field]}</li>
            ))}
          </ul>
        </section>
      )}
      {preselectedJob && (
        <div className="p-3 bg-slate-50 border border-slate-200 rounded-xl text-xs">
          <span className="text-slate-500">Vị trí ứng tuyển:</span>
          <div className="font-bold text-slate-800 text-sm mt-0.5">{preselectedJob.title}</div>
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <Input
          id={FIELD_IDS.fullName}
          label="Họ và tên *"
          autoComplete="name"
          value={fullName}
          error={errors.fullName}
          onChange={(e) => {
            setFullName(e.target.value);
            clearError('fullName');
          }}
        />
        <Input
          id={FIELD_IDS.email}
          label="Email *"
          type="email"
          autoComplete="email"
          value={email}
          error={errors.email}
          onChange={(e) => {
            setEmail(e.target.value);
            clearError('email');
          }}
        />
      </div>

      <Input
        id={FIELD_IDS.phone}
        label="Số điện thoại (10 chữ số) *"
        inputMode="numeric"
        autoComplete="tel"
        value={phone}
        error={errors.phone}
        onChange={(e) => {
          setPhone(e.target.value);
          clearError('phone');
        }}
      />

      <div>
        <label htmlFor={FIELD_IDS.file} className="block text-xs font-semibold text-slate-600 mb-1.5">
          Tệp CV (.pdf, .docx, tối đa 5 MB) *
        </label>
        <input
          id={FIELD_IDS.file}
          type="file"
          accept=".pdf,.docx"
          aria-invalid={errors.file ? true : undefined}
          aria-describedby={describe('file')}
          onChange={(e) => handleFileChange(e.target.files?.[0] ?? null)}
          className={`${FIELD_BASE} border rounded-lg p-2 ${errors.file ? 'border-rose-400' : 'border-slate-300'}`}
        />
        {file && !errors.file && <p className="mt-1 text-xs text-slate-500 break-all">Đã chọn: {file.name}</p>}
        {errors.file && (
          <p id={`${FIELD_IDS.file}-error`} className="mt-1 text-xs text-rose-600">
            {errors.file}
          </p>
        )}
      </div>

      <div>
        {retentionMonths === undefined ? (
          <div className="flex flex-wrap items-center gap-3 p-3 bg-slate-50 border border-slate-200 rounded-xl text-xs text-slate-600">
            <span role={policy.isError ? 'alert' : 'status'}>
              {policy.isError && !policy.isFetching
                ? 'Không tải được điều khoản lưu hồ sơ nên chưa thể nộp.'
                : 'Đang tải điều khoản lưu hồ sơ...'}
            </span>
            {policy.isError && (
              <Button
                type="button"
                size="sm"
                variant="outline"
                isLoading={policy.isFetching}
                onClick={() => void policy.refetch()}
              >
                Tải lại điều khoản
              </Button>
            )}
          </div>
        ) : (
          <label className="flex items-start gap-2.5 text-xs text-slate-600 cursor-pointer p-3 bg-slate-50 border border-slate-200 rounded-xl">
            <input
              id={FIELD_IDS.consent}
              type="checkbox"
              checked={consent}
              aria-invalid={errors.consent ? true : undefined}
              aria-describedby={describe('consent')}
              onChange={(e) => handleConsentChange(e.target.checked)}
              className="mt-0.5 rounded text-emerald-600 focus:ring-emerald-500"
            />
            <RetentionConsentText months={retentionMonths} />
          </label>
        )}
        {errors.consent && (
          <p id={`${FIELD_IDS.consent}-error`} className="mt-1 text-xs text-rose-600">
            {errors.consent}
          </p>
        )}
      </div>

      {!preselectedJob && (
        <div>
          <label htmlFor="apply-needs" className="block text-xs font-semibold text-slate-600 mb-1.5">
            Mong muốn công việc (tuỳ chọn)
          </label>
          <textarea
            id="apply-needs"
            rows={3}
            maxLength={1000}
            value={needs}
            placeholder="Ví dụ: vị trí backend Python, làm tại Hà Nội, toàn thời gian"
            onChange={(e) => setNeeds(e.target.value)}
            className="block w-full rounded-lg border border-slate-300 p-2.5 text-sm"
          />
        </div>
      )}

      <div id={FIELD_IDS.captcha} tabIndex={-1} className="outline-none overflow-x-auto">
        <TurnstileWidget
          siteKey={env.turnstileSiteKey}
          action="apply"
          resetKey={captchaReset}
          onToken={setCaptchaToken}
        />
        {errors.captcha && <p className="mt-1 text-xs text-rose-600">{errors.captcha}</p>}
      </div>

      <div className="flex flex-col-reverse sm:flex-row sm:justify-end gap-3 pt-2">
        <Button type="button" variant="outline" onClick={close}>
          Hủy bỏ
        </Button>
        <Button type="submit" isLoading={isBusy} disabled={retentionMonths === undefined}>
          {preselectedJob ? 'Tải CV lên' : 'Việc làm phù hợp'}
        </Button>
      </div>
    </form>
  );
}
