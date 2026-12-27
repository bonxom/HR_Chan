import { Button } from '../../shared/components/ui/Button';
import { MatchResults } from '../job-matching/MatchResults';
import { ApplyAlert } from './ApplyFormStep';
import type { ApplyFlow, TargetJob } from './useApplyFlow';

export function JobSelectionStep({
  flow,
  preselectedJob,
}: {
  flow: ApplyFlow;
  preselectedJob?: TargetJob | null;
}) {
  const {
    general,
    backToEdit,
    matchesQuery,
    matchesExpired,
    showMatches,
    chosenJobId,
    setChosenJobId,
    showAllJobs,
    setShowAllJobs,
    jobsQuery,
    isOtpPending,
    sendOtp,
  } = flow;

  return (
    <div className="space-y-5">
      {general && <ApplyAlert message={general} />}
      {preselectedJob ? (
        <div className="p-3 bg-slate-50 border border-slate-200 rounded-xl text-xs">
          <span className="text-slate-500">Vị trí ứng tuyển:</span>
          <div className="font-bold text-slate-800 text-sm mt-0.5">{preselectedJob.title}</div>
        </div>
      ) : matchesQuery.isPending && !showAllJobs ? (
        <p role="status" className="text-xs text-slate-500">
          Đang tìm việc làm phù hợp với hồ sơ của bạn...
        </p>
      ) : matchesExpired ? (
        <div className="space-y-3 text-xs text-slate-600">
          <p>Phiên nộp hồ sơ đã hết hạn. Vui lòng tải CV lên lại.</p>
          <Button type="button" size="sm" onClick={backToEdit}>
            Tải lại CV
          </Button>
        </div>
      ) : showMatches ? (
        <MatchResults
          result={matchesQuery.data!}
          chosenJobId={chosenJobId}
          onChoose={setChosenJobId}
          onShowAll={() => {
            setChosenJobId(null);
            setShowAllJobs(true);
          }}
        />
      ) : (
        <fieldset className="space-y-3">
          <legend className="text-xs font-bold text-slate-600 mb-2">
            Chọn vị trí ứng tuyển
          </legend>
          {!showAllJobs && matchesQuery.isError && (
            <p className="text-xs text-slate-500">
              Chưa tìm được việc làm phù hợp lúc này. Bạn vẫn có thể chọn trong tất cả vị trí đang tuyển.
            </p>
          )}
          {jobsQuery.isPending && (
            <p role="status" className="text-xs text-slate-500">
              Đang tải danh sách vị trí...
            </p>
          )}
          {jobsQuery.isError && (
            <p className="text-xs text-rose-600">
              Không tải được danh sách vị trí.{' '}
              <button type="button" className="underline" onClick={() => jobsQuery.refetch()}>
                Thử lại
              </button>
            </p>
          )}
          {jobsQuery.data?.items.length === 0 && (
            <p className="text-xs text-slate-500">Hiện chưa có vị trí đang nhận hồ sơ.</p>
          )}
          {jobsQuery.data?.items.map((job) => (
            <label
              key={job.id}
              className={`flex items-start gap-3 p-3 rounded-xl border cursor-pointer text-sm ${
                chosenJobId === job.id ? 'border-emerald-500 bg-emerald-50/60' : 'border-slate-200'
              }`}
            >
              <input
                type="radio"
                name="apply-job"
                checked={chosenJobId === job.id}
                onChange={() => setChosenJobId(job.id)}
                className="mt-1"
              />
              <span>
                <span className="font-bold text-slate-900">{job.title}</span>
                <span className="block text-xs text-slate-500">
                  {job.departmentName} · {job.location}
                </span>
              </span>
            </label>
          ))}
        </fieldset>
      )}

      <div className="flex flex-col-reverse sm:flex-row sm:justify-between gap-3 pt-2">
        <Button type="button" variant="outline" size="sm" onClick={backToEdit}>
          Quay lại sửa thông tin
        </Button>
        <Button type="button" onClick={sendOtp} isLoading={isOtpPending}>
          Gửi mã xác thực
        </Button>
      </div>
    </div>
  );
}
