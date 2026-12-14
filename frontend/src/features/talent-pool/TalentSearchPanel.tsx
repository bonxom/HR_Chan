import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Eye, Mail, Sparkles, X } from "lucide-react";
import { useAuth } from "@/features/auth/AuthProvider";
import { formatCompanyDate } from "@/features/applications/format";
import { listJobs } from "@/features/jobs/api";
import { Badge } from "@/shared/components/ui/Badge";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { describeTalentSearchError, searchTalentPool } from "./api";
import type { TalentCvTarget, TalentFitLevel, TalentMatch, TalentSearchInput } from "./types";

const QUERY_MAX = 1000;

const FIT_LABELS: Record<TalentFitLevel, { label: string; variant: "success" | "info" | "neutral" }> = {
  HIGH: { label: "Rất phù hợp", variant: "success" },
  MEDIUM: { label: "Phù hợp", variant: "info" },
  LOW: { label: "Có thể phù hợp", variant: "neutral" },
};

type Mode = "query" | "job";

function MatchCard({ item, onPreview }: { item: TalentMatch; onPreview: (target: TalentCvTarget) => void }) {
  const fit = FIT_LABELS[item.fitLevel];
  return (
    <li className="border border-slate-200 rounded-xl p-4 space-y-2 bg-white" data-testid="talent-match">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="font-bold text-slate-900 text-sm">{item.fullName}</div>
          <div className="text-xs text-slate-500">
            {item.email} · {item.phone}
          </div>
          <div className="text-xs text-slate-400 mt-0.5">
            {item.jobTitle ? `Đã ứng tuyển: ${item.jobTitle}` : "Chưa gắn vị trí"} · Lưu hồ sơ đến{" "}
            {formatCompanyDate(item.expiresAt)}
          </div>
        </div>
        <Badge variant={fit.variant}>{fit.label}</Badge>
      </div>
      {item.matchedSkills.length > 0 && (
        <div className="flex flex-wrap gap-1.5" aria-label={`Kỹ năng khớp của ${item.fullName}`}>
          {item.matchedSkills.map((skill) => (
            <span
              key={skill}
              className="text-xs font-medium text-emerald-700 bg-emerald-50 border border-emerald-200 rounded px-1.5 py-0.5"
            >
              {skill}
            </span>
          ))}
        </div>
      )}
      {item.reasons.length > 0 && (
        <div className="text-xs text-slate-700">
          <span className="font-semibold">Vì sao phù hợp:</span>
          <ul className="list-disc pl-5 mt-1 space-y-0.5">
            {item.reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </div>
      )}
      {item.gaps.length > 0 && (
        <div className="text-xs text-amber-800">
          <span className="font-semibold">Còn thiếu:</span> {item.gaps.join("; ")}
        </div>
      )}
      <div className="flex gap-2 pt-1">
        <Button
          variant="outline"
          size="sm"
          disabled={!item.cvMimeType}
          onClick={() => onPreview(item)}
          leftIcon={<Eye className="w-3.5 h-3.5" />}
          aria-label={`Xem CV ${item.fullName}`}
        >
          Xem CV
        </Button>
        <a
          href={`mailto:${item.email}`}
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-700 border border-slate-300 rounded-lg px-3 py-1.5 hover:bg-slate-50"
          aria-label={`Liên hệ ${item.fullName}`}
        >
          <Mail className="w-3.5 h-3.5" /> Liên hệ
        </a>
      </div>
    </li>
  );
}

export function TalentSearchPanel({ onPreview }: { onPreview: (target: TalentCvTarget) => void }) {
  const { authorized } = useAuth();
  const [mode, setMode] = useState<Mode>("query");
  const [query, setQuery] = useState("");
  const [jobId, setJobId] = useState("");

  const jobsQuery = useQuery({
    queryKey: ["talent-pool", "open-jobs"],
    queryFn: () => authorized((token) => listJobs(token, { status: "OPEN", pageSize: 100 })),
    enabled: mode === "job",
  });

  const search = useMutation({
    mutationFn: (input: TalentSearchInput) => authorized((token) => searchTalentPool(token, input)),
  });

  const canSubmit = mode === "query" ? query.trim().length > 0 : jobId !== "";
  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (!canSubmit || search.isPending) return;
    search.mutate(mode === "query" ? { query } : { jobId: Number(jobId) });
  };

  const result = search.data;
  const { criteria } = result ?? { criteria: null };

  return (
    <Card className="p-4 space-y-4 border-violet-200 bg-violet-50/20">
      <div className="flex items-center gap-2">
        <Sparkles className="w-4 h-4 text-violet-600" />
        <h3 className="text-sm font-bold text-slate-900">Tìm ứng viên phù hợp bằng AI</h3>
      </div>
      <form onSubmit={submit} className="space-y-3">
        <div className="flex gap-2 text-xs" role="radiogroup" aria-label="Cách tìm kiếm">
          {(
            [
              ["query", "Mô tả yêu cầu"],
              ["job", "Theo tin tuyển dụng"],
            ] as [Mode, string][]
          ).map(([value, label]) => (
            <label
              key={value}
              className={`cursor-pointer rounded-lg border px-3 py-1.5 font-semibold ${
                mode === value ? "border-violet-500 bg-white text-violet-700" : "border-slate-300 text-slate-600"
              }`}
            >
              <input
                type="radio"
                name="talent-search-mode"
                value={value}
                checked={mode === value}
                onChange={() => setMode(value)}
                className="sr-only"
              />
              {label}
            </label>
          ))}
        </div>
        {mode === "query" ? (
          <textarea
            aria-label="Yêu cầu tìm ứng viên"
            placeholder="Ví dụ: Lập trình viên backend Python, có kinh nghiệm PostgreSQL và Docker, từ 2 năm"
            value={query}
            maxLength={QUERY_MAX}
            rows={3}
            onChange={(event) => setQuery(event.target.value)}
            className="w-full text-xs bg-white border border-slate-300 rounded-xl p-3 focus:outline-none focus:ring-2 focus:ring-violet-500"
          />
        ) : (
          <select
            aria-label="Tin tuyển dụng đang mở"
            value={jobId}
            onChange={(event) => setJobId(event.target.value)}
            className="w-full bg-white border border-slate-300 rounded-lg px-3 py-2 text-xs"
          >
            <option value="">
              {jobsQuery.isPending ? "Đang tải tin đang mở..." : "Chọn tin tuyển dụng đang mở"}
            </option>
            {jobsQuery.data?.items.map((job) => (
              <option key={job.id} value={job.id}>
                {job.title} — {job.departmentName}
              </option>
            ))}
          </select>
        )}
        {mode === "job" && jobsQuery.isError && (
          <p className="text-xs text-rose-600">Không tải được danh sách tin đang mở.</p>
        )}
        <div className="flex gap-2">
          <Button
            type="submit"
            size="sm"
            disabled={!canSubmit}
            isLoading={search.isPending}
            leftIcon={<Sparkles className="w-3.5 h-3.5" />}
          >
            Tìm ứng viên phù hợp
          </Button>
          {(result || search.isError) && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => search.reset()}
              leftIcon={<X className="w-3.5 h-3.5" />}
            >
              Xoá kết quả
            </Button>
          )}
        </div>
      </form>

      {search.isPending && <p className="text-xs text-slate-500">AI đang phân tích yêu cầu và tìm trong kho ứng viên...</p>}
      {search.isError && (
        <p role="alert" className="text-xs text-rose-600">
          {describeTalentSearchError(search.error)}
        </p>
      )}
      {result && criteria && (
        <div className="space-y-3" data-testid="talent-search-results">
          {(criteria.roles.length > 0 || criteria.skills.length > 0) && (
            <p className="text-xs text-slate-600">
              <span className="font-semibold">AI hiểu yêu cầu:</span>{" "}
              {[
                criteria.roles.join(", "),
                criteria.skills.join(", "),
                criteria.experienceYears !== null ? `từ ${criteria.experienceYears} năm kinh nghiệm` : "",
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
          )}
          {!result.indexed ? (
            <p className="text-xs text-slate-500">
              Hệ thống đang lập chỉ mục CV trong kho ứng viên. Vui lòng thử lại sau ít phút.
            </p>
          ) : result.items.length === 0 ? (
            <p className="text-xs text-slate-500">Chưa tìm thấy ứng viên phù hợp trong kho (chỉ xét hồ sơ còn hạn lưu trữ).</p>
          ) : (
            <ul className="space-y-2">
              {result.items.map((item) => (
                <MatchCard key={item.candidateId} item={item} onPreview={onPreview} />
              ))}
            </ul>
          )}
        </div>
      )}
    </Card>
  );
}
