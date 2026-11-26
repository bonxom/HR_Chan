import { useId } from 'react';
import { CheckCircle2, XCircle, Quote, Sparkles } from 'lucide-react';
import { Modal } from '@/shared/components/ui/Modal';
import { Button } from '@/shared/components/ui/Button';
import { StatusBadge } from '@/shared/components/ui/Badge';
import { DemoApplicationReviewModal } from './DemoApplicationReviewModal';
import { QueryFeedback } from './QueryFeedback';
import { formatScore, ScreeningSummary } from './ScreeningSummary';
import { isApplicationAccessError } from './api';
import { useApplication } from './queries';
import type { ComponentProps } from 'react';

type ApplicationReviewModalProps = { isOpen: boolean; onClose: () => void } & (
  | { mode: 'real'; applicationId: number | null }
  | { mode: 'demo'; application: ComponentProps<typeof DemoApplicationReviewModal>['application'] }
);
export function ApplicationReviewModal(props: ApplicationReviewModalProps) {
  if (!props.isOpen) return null;
  if (props.mode === 'demo') return <DemoApplicationReviewModal {...props} />;
  if (props.applicationId === null) return null;
  // A new ID mounts a fresh body; closed details have no observer or polling timer.
  return (
    <RealApplicationReview
      key={props.applicationId}
      applicationId={props.applicationId}
      onClose={props.onClose}
    />
  );
}
function RealApplicationReview({
  applicationId,
  onClose,
}: {
  applicationId: number;
  onClose: () => void;
}) {
  const query = useApplication(applicationId);
  const application = isApplicationAccessError(query.error) ? undefined : query.data;
  const result = application?.aiResult;
  const decisionDescription = useId();
  return (
    <Modal
      isOpen
      onClose={onClose}
      title={
        application
          ? `Xét duyệt Hồ sơ: ${application.candidateName} (#APP-${application.id})`
          : 'Xét duyệt Hồ sơ'
      }
      subtitle={
        application
          ? `Ứng tuyển vị trí: ${application.jobTitle} • ${application.departmentName}`
          : undefined
      }
      maxWidth="4xl"
    >
      <div className="max-h-[75vh] space-y-6 overflow-y-auto pr-1">
        <QueryFeedback
          loading={query.isPending}
          error={query.error}
          retry={() => void query.refetch()}
        />
        {application && (
          <>
            <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200 bg-slate-50 p-4 text-xs">
              <div className="space-y-1">
                <p className="font-semibold text-slate-800">{application.candidateEmail}</p>
                <p className="text-slate-600">
                  {application.candidatePhone ?? 'Chưa có số điện thoại'}
                </p>
                <p className="text-slate-500">
                  Ngày nộp: {new Date(application.submittedAt).toLocaleDateString('vi-VN')}
                </p>
                <StatusBadge status={application.status} />
              </div>
              <ScreeningSummary
                application={
                  result
                    ? {
                        ...application,
                        recommendation: result.recommendation,
                        jobThreshold: result.jobThreshold,
                      }
                    : { ...application, recommendation: null, aiTotalScore: null }
                }
                reasonCodes={result?.reasonCodes}
              />
            </div>
            <section className="space-y-3" aria-label="Giải trình điểm AI">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                  <Sparkles className="h-4 w-4 text-emerald-600" />
                  Giải trình Điểm AI &amp; Bằng chứng từ CV
                </h4>
                <p className="text-xs text-slate-500">
                  Phiên bản tiêu chí: {application.criteriaVersionNo ?? 'Chưa có dữ liệu'}
                </p>
              </div>
              {result?.criteria.map((row) => (
                <article
                  key={row.criterionId}
                  className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 text-xs"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="space-y-2">
                      <h5 className="font-bold text-slate-900">{row.name}</h5>
                      {row.description && <p className="text-slate-500">{row.description}</p>}
                      <div className="flex flex-wrap gap-2">
                        <span className="rounded bg-slate-100 px-2 py-0.5 text-slate-600">
                          Trọng số: {formatScore(row.weight)}%
                        </span>
                        <span
                          className={`rounded border px-2 py-0.5 font-semibold ${!row.isMandatory || row.meetsMandatory === null ? 'border-slate-200 bg-slate-50 text-slate-600' : row.meetsMandatory ? 'border-teal-200 bg-teal-50 text-teal-700' : 'border-rose-200 bg-rose-50 text-rose-700'}`}
                        >
                          {!row.isMandatory
                            ? 'Tiêu chí không bắt buộc'
                            : row.meetsMandatory === null
                              ? 'Chưa xác định ngưỡng bắt buộc'
                              : row.meetsMandatory
                                ? 'Đạt tiêu chí bắt buộc'
                                : 'Chưa đạt tiêu chí bắt buộc'}
                        </span>
                      </div>
                    </div>
                    <div className="space-y-1 text-right">
                      <p className="text-sm font-extrabold text-emerald-700">
                        {formatScore(row.score)} / 100
                      </p>
                      <p className="text-slate-500">Đóng góp: {formatScore(row.contribution)}đ</p>
                      <p className="text-slate-500">
                        Ngưỡng đạt:{' '}
                        {row.threshold === null ? 'Chưa cấu hình' : formatScore(row.threshold)}
                      </p>
                    </div>
                  </div>
                  <div
                    role="progressbar"
                    aria-label={`Điểm ${row.name}`}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-valuenow={row.score}
                    className="h-1.5 overflow-hidden rounded-full bg-slate-100"
                  >
                    <div
                      className="h-full rounded-full bg-emerald-500"
                      style={{ width: `${row.score}%` }}
                    />
                  </div>
                  <p className="leading-relaxed text-slate-600">{row.explanation}</p>
                  <div className="flex items-start gap-2 rounded-r-lg border-l-2 border-emerald-500 bg-slate-50 p-3 text-slate-700">
                    <Quote className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
                    {row.evidenceQuote === null ? (
                      <p>Không tìm thấy bằng chứng trong CV</p>
                    ) : (
                      <div>
                        <p className="mb-1 font-semibold text-slate-900">
                          Bằng chứng trích xuất từ CV:
                        </p>
                        <blockquote className="whitespace-pre-wrap break-words">
                          {row.evidenceQuote}
                        </blockquote>
                      </div>
                    )}
                  </div>
                </article>
              ))}
              {result && result.criteria.length === 0 && (
                <p className="rounded-xl border border-slate-200 bg-slate-50 p-6 text-center text-xs text-slate-500">
                  Chưa có dữ liệu điểm tiêu chí chi tiết cho hồ sơ này.
                </p>
              )}
            </section>
          </>
        )}
        <div className="space-y-3 rounded-2xl border border-slate-200 bg-slate-50 p-5 text-xs">
          <h4 className="font-bold text-slate-700">Quyết định xét duyệt của HR:</h4>
          <p id={decisionDescription} className="text-slate-500">
            Chức năng quyết định hồ sơ sẽ được triển khai ở giai đoạn tiếp theo.
          </p>
          <div className="flex flex-wrap gap-2">
            <Button
              disabled
              aria-describedby={decisionDescription}
              variant="danger"
              leftIcon={<XCircle className="h-4 w-4" />}
            >
              Từ chối hồ sơ
            </Button>
            <Button
              disabled
              aria-describedby={decisionDescription}
              leftIcon={<CheckCircle2 className="h-4 w-4" />}
            >
              Duyệt Đạt &amp; Mời Phỏng vấn
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
