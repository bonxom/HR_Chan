import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  ExternalLink,
  Eye,
  EyeOff,
  FileText,
  Mail,
  Phone,
  Quote,
  RotateCw,
  Sparkles,
  User,
  XCircle,
} from "lucide-react";
import { useAuth } from "@/features/auth/AuthProvider";
import { ApiError } from "@/shared/services/client";
import { invalidateAfterApplicationDecision, queryKeys } from "@/shared/services/queryKeys";
import { StatusBadge } from "@/shared/components/ui/Badge";
import { Button } from "@/shared/components/ui/Button";
import { Modal } from "@/shared/components/ui/Modal";
import { showToast } from "@/shared/components/ui/Toast";
import {
  describeApplicationError,
  downloadApplicationCv,
  getApplication,
  getApplicationCvPreview,
  retryApplicationAi,
} from "./api";
import { ScoreCell, aiReasonLabel, contribution } from "./display";
import { formatCompanyDate, formatCompanyDateTime } from "./format";
import { InvitePanel } from "./InvitePanel";
import { RecommendationBadge } from "./RecommendationBadge";
import { ProbationOfferPanel, ProbationOfferSummary } from "./ProbationOfferPanel";
import { RejectPanel } from "./RejectPanel";
import type { ApplicationDetail, CriterionScore } from "./types";

interface ApplicationReviewModalProps {
  applicationId: number;
  onClose: () => void;
}

// 409 do trạng thái/version: dữ liệu đã cũ, cần tải lại chi tiết, danh sách và thẻ đếm.
const STALE_CODES = new Set(["version_conflict", "invalid_application_state", "invalid_state", "offer_exists"]);
const PDF_MIME = "application/pdf";

type CvPreviewState =
  | { kind: "pdf"; url: string; filename: string }
  | { kind: "text"; filename: string; text: string; isTruncated: boolean };

function normalizeMime(mime: string | null | undefined): string {
  return mime ? mime.split(";")[0].trim().toLowerCase() : "";
}

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  // Thu hồi sau khi trình duyệt đã nhận lệnh tải.
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

function CriterionRow({ score }: { score: CriterionScore }) {
  return (
    <div data-testid={`criterion-${score.criterionId}`} className="p-4 bg-white border border-slate-200 rounded-xl space-y-2">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-bold text-xs text-slate-900">{score.name}</span>
          <span className="text-xs bg-slate-100 text-slate-600 px-2 py-0.5 rounded font-medium">Trọng số {score.weight}%</span>
          {score.isMandatory && (
            <>
              <span className="text-xs bg-slate-100 text-slate-600 px-2 py-0.5 rounded font-medium">
                Điểm sàn {score.minScore ?? "—"}
              </span>
              {score.meetsMandatory === true && (
                <span className="text-xs bg-teal-50 text-teal-700 px-2 py-0.5 rounded font-semibold border border-teal-200">
                  Đạt tiêu chí bắt buộc
                </span>
              )}
              {score.meetsMandatory === false && (
                <span className="text-xs bg-rose-50 text-rose-700 px-2 py-0.5 rounded font-semibold border border-rose-200">
                  Chưa đạt tiêu chí bắt buộc
                </span>
              )}
            </>
          )}
        </div>
        <div className="text-right">
          <span className="text-sm font-extrabold text-emerald-700">{score.score}/100</span>
          <span className="text-xs text-slate-400 block">Đóng góp {contribution(score.score, score.weight)} điểm</span>
        </div>
      </div>
      {score.aiComment && <p className="text-xs text-slate-600 leading-relaxed">{score.aiComment}</p>}
      {score.evidenceQuote && (
        <blockquote className="flex items-start gap-2 rounded-lg border border-slate-100 bg-slate-50 px-3 py-2 text-xs text-slate-600">
          <Quote className="w-3.5 h-3.5 shrink-0 text-slate-400 mt-0.5" />
          <span>&ldquo;{score.evidenceQuote}&rdquo;</span>
        </blockquote>
      )}
    </div>
  );
}

function DetailBody({ detail, onRetry, retryLocked, retryRequested }: {
  detail: ApplicationDetail; onRetry: () => void; retryLocked: boolean; retryRequested: boolean;
}) {
  return (
    <>
      <div className="p-4 bg-slate-50 border border-slate-200 rounded-2xl flex flex-wrap items-center justify-between gap-4 text-xs">
        <div className="flex flex-wrap items-center gap-6">
          <div>
            <span className="text-slate-400 block mb-0.5">Ứng viên</span>
            <span className="font-bold text-slate-800 text-sm flex items-center gap-1.5">
              <User className="w-3.5 h-3.5 text-slate-500" /> {detail.candidate.fullName}
            </span>
          </div>
          <div>
            <span className="text-slate-400 block mb-0.5">Liên hệ</span>
            <span className="font-medium text-slate-700 flex flex-wrap items-center gap-1.5">
              <Mail className="w-3.5 h-3.5 text-slate-400" /> <span>{detail.candidate.email}</span>
              {detail.candidate.phone && (
                <>
                  <Phone className="w-3.5 h-3.5 text-slate-400" /> <span>{detail.candidate.phone}</span>
                </>
              )}
            </span>
          </div>
          <div>
            <span className="text-slate-400 block mb-0.5">Ngày nộp</span>
            <span className="font-medium text-slate-700">{formatCompanyDate(detail.submittedAt)}</span>
          </div>
          <div>
            <span className="text-slate-400 block mb-0.5">Hạn xét duyệt</span>
            <span className="font-medium text-slate-700">{formatCompanyDateTime(detail.reviewDueAt)}</span>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {detail.recommendation && <RecommendationBadge recommendation={detail.recommendation} />}
          <div className="text-right">
            <span className="text-xs text-slate-400 block">Tổng điểm AI</span>
            <ScoreCell application={detail} />
            {detail.jobThreshold != null && (
              <span className="text-xs text-slate-400 block mt-0.5">Ngưỡng {detail.jobThreshold}</span>
            )}
          </div>
          <StatusBadge status={detail.status} />
          {detail.status === 'PENDING_HR_REVIEW' && ['NEEDS_REVIEW','FAILED'].includes(detail.aiStatus) &&
            <Button variant="outline" size="sm" leftIcon={<RotateCw className="h-3.5 w-3.5" />} disabled={retryLocked} onClick={onRetry}>Chấm lại bằng AI</Button>}
          {retryRequested && detail.aiStatus === 'PENDING' && <p role="status" className="text-xs font-medium text-brand-ink">Đang chấm lại bằng AI…</p>}
        </div>
      </div>

      {detail.hrNote && (
        <div className="p-3.5 bg-amber-50 border border-amber-200 rounded-xl text-xs text-amber-800 flex items-start gap-2">
          <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
          <div>
            <span className="font-bold">Ghi chú hệ thống / HR:</span>
            <p className="mt-0.5">{detail.hrNote}</p>
          </div>
        </div>
      )}
      {detail.aiFailureReason && (
        <div className="p-3.5 bg-slate-50 border border-slate-200 rounded-xl text-xs text-slate-700 space-y-1">
          <p>
            <span className="font-bold">AI không chấm được hồ sơ này.</span> Mã lý do: {detail.aiFailureReason}. HR xét
            duyệt thủ công.
          </p>
          {aiReasonLabel(detail.aiFailureReason) && <p>{aiReasonLabel(detail.aiFailureReason)}</p>}
        </div>
      )}
      {detail.emailIssue && (
        <div className="p-3.5 bg-amber-50 border border-amber-200 rounded-xl text-xs text-amber-800">
          Có lỗi khi gửi email cho ứng viên ({detail.emailIssue}).
        </div>
      )}
      {detail.interview && (
        <div className="p-3.5 bg-sky-50 border border-sky-200 rounded-xl text-xs text-sky-800">
          Buổi phỏng vấn #{detail.interview.id}: {detail.interview.status}
          {detail.interview.needsManualCalendarFix && " — cần sửa lịch thủ công"}
        </div>
      )}

      <div>
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-emerald-600" />
            Điểm AI theo từng tiêu chí
          </h3>
          {(detail.criteriaVersionNo != null || detail.aiModel) && (
            <span className="text-xs text-slate-500">
              {detail.criteriaVersionNo != null ? `Bộ tiêu chí v${detail.criteriaVersionNo}` : ""}
              {detail.criteriaVersionNo != null && detail.aiModel ? " · " : ""}
              {detail.aiModel ? `Model ${detail.aiModel}` : ""}
            </span>
          )}
        </div>
        {detail.aiReasonCodes && detail.aiReasonCodes.length > 0 && (
          <div className="mb-3 flex flex-wrap gap-2 text-xs text-slate-600">
            {detail.aiReasonCodes.map((code) => (
              <span key={code} className="rounded-lg bg-slate-100 px-2.5 py-1">
                {aiReasonLabel(code) ?? code}
              </span>
            ))}
          </div>
        )}
        <div className="space-y-3">
          {detail.scores.length > 0 ? (
            detail.scores.map((score) => <CriterionRow key={score.criterionId} score={score} />)
          ) : (
            <div className="p-6 bg-slate-50 border border-slate-200 rounded-xl text-center text-xs text-slate-500">
              Chưa có điểm tiêu chí cho hồ sơ này.
            </div>
          )}
        </div>
        <p className="mt-2 text-xs text-slate-500">Tổng điểm do hệ thống tính từ điểm và trọng số, không do AI tự cộng.</p>
      </div>

      <div data-testid="status-history">
        <h3 className="text-sm font-bold text-slate-900 mb-2">Lịch sử trạng thái</h3>
        <ol className="space-y-1.5 text-xs">
          {detail.statusHistory.map((event, index) => (
            <li key={`${event.at}-${index}`} className="flex items-center gap-2">
              <span className="text-slate-500 w-32 shrink-0">{formatCompanyDateTime(event.at)}</span>
              {event.after ? <StatusBadge status={event.after} /> : <span>—</span>}
            </li>
          ))}
        </ol>
      </div>
    </>
  );
}

// Chi tiết hồ sơ luôn đọc lại từ API khi mở để mỗi lượt xem được ghi nhật ký truy cập.
export function ApplicationReviewModal({ applicationId, onClose }: ApplicationReviewModalProps) {
  const { authorized } = useAuth();
  const queryClient = useQueryClient();
  const [mode, setMode] = useState<"none" | "reject" | "invite" | "offer">("none");
  const [notice, setNotice] = useState<string | null>(null);
  const [deciding, setDeciding] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [retryRequested, setRetryRequested] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [previewing, setPreviewing] = useState(false);
  const [preview, setPreview] = useState<CvPreviewState | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (preview?.kind !== "pdf") return;
    return () => URL.revokeObjectURL(preview.url);
  }, [preview]);

  const detailQuery = useQuery({
    queryKey: queryKeys.applications.detail(applicationId),
    queryFn: () => authorized((token) => getApplication(token, applicationId)),
    staleTime: 0,
    refetchOnMount: "always",
    refetchInterval: query => query.state.data?.aiStatus === 'PENDING' ? 3000 : false,
  });
  const detail = detailQuery.data;
  const canDecide = detail?.status === "PENDING_HR_REVIEW";
  const canOffer = detail?.status === "INTERVIEW_PASSED" && !detail.probationOffer;
  // Bản cache có thể cũ (version khác): chỉ cho quyết định khi bản vừa tải đã về.
  const decisionsLocked = deciding || retrying || detailQuery.isFetching;
  // Không đóng khi đang gửi, để không mở lại rồi gửi quyết định lần hai.
  const requestClose = () => {
    if (!deciding && !retrying) onClose();
  };

  const refreshAll = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.applications.all }),
      queryClient.invalidateQueries({ queryKey: queryKeys.applications.detail(applicationId), exact: true }),
    ]);

  const handleSuccess = (message: string, options: { includeInterviews?: boolean } = {}) => {
    showToast({ type: "success", message });
    void invalidateAfterApplicationDecision(queryClient, applicationId, options);
    onClose();
  };

  const handleFailure = (error: unknown) => {
    setNotice(describeApplicationError(error));
    if (error instanceof ApiError && STALE_CODES.has(error.code)) {
      setMode("none");
      void refreshAll();
    }
  };

  const retryAi = async () => {
    if (!detail || retrying || deciding) return;
    setRetrying(true);
    setNotice(null);
    setMode('none');
    try {
      await authorized(token => retryApplicationAi(token, applicationId, detail.version));
      setRetryRequested(true);
      await refreshAll();
    } catch (error) {
      handleFailure(error);
    } finally {
      setRetrying(false);
    }
  };

  const downloadCv = async () => {
    setDownloading(true);
    setNotice(null);
    try {
      const file = await authorized((token) => downloadApplicationCv(token, applicationId));
      saveBlob(file.blob, file.filename);
    } catch (error) {
      setNotice(describeApplicationError(error));
    } finally {
      setDownloading(false);
    }
  };

  const openTextPreview = async () => {
    const textPreview = await authorized((token) => getApplicationCvPreview(token, applicationId));
    if (!mountedRef.current) return;
    setPreview({
      kind: "text",
      filename: textPreview.filename,
      text: textPreview.text,
      isTruncated: textPreview.isTruncated,
    });
  };

  const togglePreviewCv = async () => {
    if (previewing) return;
    if (preview) {
      setPreview(null);
      return;
    }
    setPreviewing(true);
    setNotice(null);
    try {
      const knownMime = normalizeMime(detail?.cvMimeType);
      if (knownMime && knownMime !== PDF_MIME) {
        await openTextPreview();
        return;
      }

      const file = await authorized((token) => downloadApplicationCv(token, applicationId));
      const blobMime = normalizeMime(file.blob.type);
      if (knownMime === PDF_MIME || blobMime === PDF_MIME) {
        const url = URL.createObjectURL(file.blob);
        if (!mountedRef.current) {
          URL.revokeObjectURL(url);
          return;
        }
        setPreview({ kind: "pdf", url, filename: file.filename });
        return;
      }

      await openTextPreview();
    } catch (error) {
      if (mountedRef.current) setNotice(describeApplicationError(error));
    } finally {
      if (mountedRef.current) setPreviewing(false);
    }
  };

  const panelProps = {
    applicationId,
    version: detail?.version ?? 0,
    locked: detailQuery.isFetching || retrying,
    onCancel: () => setMode("none"),
    onFailure: handleFailure,
    onPendingChange: setDeciding,
  };

  return (
    <Modal
      isOpen
      onClose={requestClose}
      title={detail ? `Hồ sơ: ${detail.candidate.fullName} (#${detail.id})` : "Hồ sơ ứng tuyển"}
      subtitle={detail ? `Ứng tuyển vị trí: ${detail.jobTitle}` : undefined}
      maxWidth="4xl"
    >
      <div className="space-y-6 max-h-[75vh] overflow-y-auto pr-1">
        {notice && (
          <div role="alert" className="p-3 text-sm text-rose-700 bg-rose-50 border border-rose-200 rounded-xl">
            {notice}
          </div>
        )}

        {detailQuery.isPending ? (
          <p className="text-sm text-slate-500">Đang tải hồ sơ...</p>
        ) : detailQuery.isError || !detail ? (
          <div className="space-y-3">
            <p className="text-sm text-rose-600">{describeApplicationError(detailQuery.error)}</p>
            <Button variant="outline" size="sm" onClick={() => void detailQuery.refetch()}>
              Thử lại
            </Button>
          </div>
        ) : (
          <>
            <div className="flex flex-wrap justify-end gap-2">
              <Button
                variant="outline"
                size="sm"
                onClick={() => void togglePreviewCv()}
                isLoading={previewing}
                leftIcon={preview ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
              >
                {preview ? "Ẩn CV" : "Xem CV"}
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => void downloadCv()}
                isLoading={downloading}
                leftIcon={<Download className="w-3.5 h-3.5" />}
              >
                Tải CV
              </Button>
            </div>

            {preview && (
              <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <FileText className="w-4 h-4 text-slate-500" />
                    <span className="font-semibold text-slate-800">{preview.filename}</span>
                    <span className="rounded bg-slate-200/70 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                      {preview.kind === "pdf" ? "PDF" : "DOCX · Nội dung trích xuất"}
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    {preview.kind === "pdf" && (
                      <a
                        href={preview.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100"
                      >
                        Mở tab mới
                        <ExternalLink className="w-3 h-3" />
                      </a>
                    )}
                    <Button variant="outline" size="sm" onClick={() => setPreview(null)}>
                      Đóng
                    </Button>
                  </div>
                </div>
                {preview.kind === "pdf" ? (
                  <iframe
                    title="Xem trước CV"
                    src={preview.url}
                    className="w-full h-[65vh] rounded-xl border border-slate-200 bg-white"
                  />
                ) : (
                  <div className="space-y-2">
                    {preview.isTruncated && (
                      <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
                        Tài liệu dài nên chỉ hiển thị phần đầu. Nhấn Tải CV để xem toàn bộ tệp gốc.
                      </p>
                    )}
                    <pre className="max-h-[60vh] overflow-y-auto whitespace-pre-wrap break-words rounded-xl border border-slate-200 bg-white p-4 font-sans text-xs leading-relaxed text-slate-800">
                      {preview.text}
                    </pre>
                    <p className="text-[11px] text-slate-500">
                      Đang hiển thị văn bản trích xuất từ DOCX. Nhấn Tải CV để xem đúng định dạng gốc.
                    </p>
                  </div>
                )}
              </div>
            )}

            <DetailBody detail={detail} onRetry={() => void retryAi()} retryLocked={decisionsLocked} retryRequested={retryRequested} />

            {canDecide && (
              <div className="p-5 bg-slate-50 border border-slate-200 rounded-2xl space-y-4">
                <h4 className="text-xs font-bold text-slate-700">Quyết định xét duyệt của HR</h4>
                {mode === "none" && (
                  <div className="flex flex-wrap justify-end gap-2">
                    <Button
                      variant="danger"
                      disabled={decisionsLocked}
                      onClick={() => {
                        setNotice(null);
                        setMode("reject");
                      }}
                      leftIcon={<XCircle className="w-4 h-4" />}
                    >
                      Từ chối hồ sơ
                    </Button>
                    <Button
                      disabled={decisionsLocked}
                      onClick={() => {
                        setNotice(null);
                        setMode("invite");
                      }}
                      leftIcon={<CheckCircle2 className="w-4 h-4" />}
                    >
                      Mời phỏng vấn
                    </Button>
                  </div>
                )}
                {mode === "reject" && (
                  <RejectPanel
                    {...panelProps}
                    onSuccess={() => handleSuccess("Đã từ chối hồ sơ. Thư cảm ơn đã được xếp hàng gửi tới ứng viên.")}
                  />
                )}
                {mode === "invite" && (
                  <InvitePanel
                    {...panelProps}
                    jobId={detail.jobId}
                    onSuccess={() =>
                      handleSuccess("Đã mời phỏng vấn. Thư mời đã được xếp hàng gửi tới ứng viên.", {
                        includeInterviews: true,
                      })
                    }
                  />
                )}
              </div>
            )}

            {detail.probationOffer && <ProbationOfferSummary offer={detail.probationOffer} />}

            {canOffer && (
              <div className="p-5 bg-slate-50 border border-slate-200 rounded-2xl space-y-4">
                <h4 className="text-xs font-bold text-slate-700">Ứng viên đã đạt phỏng vấn</h4>
                {mode === "offer" ? (
                  <ProbationOfferPanel
                    {...panelProps}
                    onSuccess={() =>
                      handleSuccess("Đã gửi lời mời thử việc. Email đã được xếp hàng gửi tới ứng viên.")
                    }
                  />
                ) : (
                  <div className="flex justify-end">
                    <Button
                      disabled={decisionsLocked}
                      onClick={() => {
                        setNotice(null);
                        setMode("offer");
                      }}
                      leftIcon={<CheckCircle2 className="w-4 h-4" />}
                    >
                      Gửi lời mời thử việc
                    </Button>
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </Modal>
  );
}
