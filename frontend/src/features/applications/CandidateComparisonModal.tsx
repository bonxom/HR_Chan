import { describeAiUsageError } from "@/shared/utils/aiUsageError";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Eye, RefreshCw, Sparkles, XCircle } from "lucide-react";
import { useAuth } from "@/features/auth/AuthProvider";
import { Button } from "@/shared/components/ui/Button";
import { Modal } from "@/shared/components/ui/Modal";
import { compareApplications, describeCompareError } from "./api";
import { formatCompanyDateTime } from "./format";
import { RecommendationBadge } from "./RecommendationBadge";
import type { ComparedCandidate, MandatoryResult } from "./types";

const formatScore = (value: number | null) => (value === null ? "—" : String(Math.round(value * 10) / 10));

function MandatoryChip({ item }: { item: MandatoryResult }) {
  const state = item.met === true ? "đạt" : item.met === false ? "chưa đạt" : "chưa xác định";
  const label = `${item.name}: ${state} (${formatScore(item.score)}/${formatScore(item.minScore)})`;
  return (
    <div
      aria-label={label}
      className={`flex items-center gap-1 ${item.met === false ? "text-rose-700" : item.met ? "text-emerald-700" : "text-slate-500"}`}
    >
      {item.met === false ? <XCircle className="h-3.5 w-3.5" aria-hidden /> : <CheckCircle2 className="h-3.5 w-3.5" aria-hidden />}
      <span>
        {item.name} <span className="text-slate-500">({formatScore(item.score)}/{formatScore(item.minScore)})</span>
      </span>
    </div>
  );
}

function Points({ items }: { items: string[] }) {
  return (
    <ul className="list-disc space-y-1 pl-4">
      {items.map((item, index) => (
        <li key={index}>{item}</li>
      ))}
    </ul>
  );
}

const ROWS: { label: string; render: (candidate: ComparedCandidate) => React.ReactNode }[] = [
  { label: "Lý do xếp hạng", render: (c) => c.rankReason },
  {
    label: "Điểm AI",
    render: (c) => (
      <div className="space-y-1">
        <div className="font-semibold">{formatScore(c.aiTotalScore)}/100</div>
        {c.recommendation && <RecommendationBadge recommendation={c.recommendation} />}
      </div>
    ),
  },
  {
    label: "Tiêu chí bắt buộc",
    render: (c) =>
      c.mandatory.length ? (
        <div className="space-y-1">
          {c.mandatory.map((item) => (
            <MandatoryChip key={item.name} item={item} />
          ))}
        </div>
      ) : (
        <span className="text-slate-400">Không có</span>
      ),
  },
  { label: "Nhận định tiêu chí bắt buộc", render: (c) => c.mandatoryAssessment },
  { label: "Điểm mạnh", render: (c) => <Points items={c.strengths} /> },
  { label: "Điểm yếu", render: (c) => <Points items={c.weaknesses} /> },
];

/** Bảng so sánh 2–5 ứng viên do AI đề xuất; HR mở từng hồ sơ để tự mời hoặc từ chối. */
export function CandidateComparisonModal({
  applicationIds,
  onClose,
  onOpenApplication,
}: {
  applicationIds: number[];
  onClose: () => void;
  onOpenApplication: (applicationId: number) => void;
}) {
  const { authorized } = useAuth();
  const queryClient = useQueryClient();
  const aiQueryKey = ["candidate-compare", ...applicationIds];
  const query = useQuery({
    queryKey: aiQueryKey,
    queryFn: () => authorized((token) => compareApplications(token, applicationIds)),
    staleTime: Infinity,
    gcTime: Infinity,
    retryOnMount: describeAiUsageError(queryClient.getQueryState(aiQueryKey)?.error) === null,
    refetchOnMount: query => describeAiUsageError(query.state.error) === null ? "always" : false,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const data = query.data;

  return (
    <Modal
      isOpen
      onClose={onClose}
      title={`So sánh ứng viên${data ? ` — ${data.jobTitle}` : ""}`}
      subtitle={data ? `${data.candidates.length} ứng viên • tạo lúc ${formatCompanyDateTime(data.generatedAt)} • ${data.model}` : undefined}
      maxWidth="4xl"
    >
      <div className="max-h-[75vh] space-y-4 overflow-y-auto pr-1 text-xs">
        {query.isFetching ? (
          <p className="flex items-center gap-2 text-sm text-slate-500">
            <Sparkles className="h-4 w-4 text-indigo-500" aria-hidden /> AI đang so sánh các ứng viên...
          </p>
        ) : query.isError || !data ? (
          <div className="space-y-3">
            <p role="alert" className="text-sm text-rose-600">
              {describeCompareError(query.error)}
            </p>
            <Button variant="outline" size="sm" onClick={() => void query.refetch()} leftIcon={<RefreshCw className="h-3.5 w-3.5" />}>
              Thử lại
            </Button>
          </div>
        ) : (
          <>
            <div className="space-y-2 rounded-xl border border-indigo-200 bg-indigo-50/50 p-3">
              <p className="text-slate-800">{data.summary}</p>
              <p className="text-[11px] text-slate-500">
                Đây là đề xuất của AI dựa trên CV đã trích xuất và điểm tiêu chí. HR là người quyết định mời hoặc từ
                chối từng hồ sơ.
              </p>
            </div>
            <div className="overflow-x-auto rounded-xl border border-slate-200">
              <table className="w-full min-w-[640px] text-left align-top">
                <thead className="bg-slate-50 text-slate-600">
                  <tr>
                    <th className="w-40 px-3 py-2.5" scope="col">
                      <span className="sr-only">Hạng mục</span>
                    </th>
                    {data.candidates.map((candidate) => (
                      <th key={candidate.applicationId} scope="col" className="px-3 py-2.5">
                        <span className="mr-1.5 rounded-full bg-indigo-600 px-2 py-0.5 text-[11px] font-bold text-white">
                          #{candidate.rank}
                        </span>
                        <span className="font-bold text-slate-900">{candidate.fullName}</span>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-slate-700">
                  {ROWS.map((row) => (
                    <tr key={row.label}>
                      <th scope="row" className="bg-slate-50/60 px-3 py-2.5 font-semibold text-slate-600">
                        {row.label}
                      </th>
                      {data.candidates.map((candidate) => (
                        <td key={candidate.applicationId} className="px-3 py-2.5 align-top">
                          {row.render(candidate)}
                        </td>
                      ))}
                    </tr>
                  ))}
                  <tr>
                    <th scope="row" className="bg-slate-50/60 px-3 py-2.5">
                      <span className="sr-only">Thao tác</span>
                    </th>
                    {data.candidates.map((candidate) => (
                      <td key={candidate.applicationId} className="px-3 py-2.5">
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => onOpenApplication(candidate.applicationId)}
                          leftIcon={<Eye className="h-3.5 w-3.5" />}
                          aria-label={`Mở hồ sơ ${candidate.fullName}`}
                        >
                          Mở hồ sơ
                        </Button>
                      </td>
                    ))}
                  </tr>
                </tbody>
              </table>
            </div>
            <div className="flex justify-end">
              <Button variant="outline" size="sm" onClick={() => void query.refetch()} leftIcon={<RefreshCw className="h-3.5 w-3.5" />}>
                So sánh lại
              </Button>
            </div>
          </>
        )}
      </div>
    </Modal>
  );
}
