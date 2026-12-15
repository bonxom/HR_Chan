import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  Clock,
  Download,
  Eye,
  Hourglass,
  RefreshCw,
  Search,
  ShieldCheck,
} from "lucide-react";
import { useAuth } from "@/features/auth/AuthProvider";
import { formatCompanyDate } from "@/features/applications/format";
import { Badge, StatusBadge } from "@/shared/components/ui/Badge";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { showToast } from "@/shared/components/ui/Toast";
import { describeTalentPoolError, downloadTalentPoolCv, listTalentPool } from "./api";
import { TalentPoolCvModal } from "./TalentPoolCvModal";
import { TalentSearchPanel } from "./TalentSearchPanel";
import type {
  ConsentSource,
  TalentCvTarget,
  TalentPoolItem,
  TalentPoolOrder,
  TalentPoolSort,
  TalentPoolStatusFilter,
} from "./types";

const PAGE_SIZE = 20;
const SEARCH_DEBOUNCE_MS = 400;
const SEARCH_MAX = 200;
const EXPIRING_SOON_DAYS = 30;

const SOURCE_LABELS: Record<ConsentSource, string> = {
  SUBMISSION_FORM: "Khi nộp hồ sơ",
  THANK_YOU_LINK: "Link thư cảm ơn",
  NO_MATCH_SCREEN: "Màn hình đề xuất",
};

type SortPreset = "consented_desc" | "expires_asc" | "name_asc";

const SORT_PRESETS: Record<SortPreset, { sort: TalentPoolSort; order: TalentPoolOrder; label: string }> = {
  consented_desc: { sort: "consented_at", order: "desc", label: "Mới đồng ý nhất" },
  expires_asc: { sort: "expires_at", order: "asc", label: "Sắp hết hạn nhất" },
  name_asc: { sort: "full_name", order: "asc", label: "Tên A–Z" },
};

interface FilterState {
  page: number;
  q: string;
  status: TalentPoolStatusFilter;
  sortPreset: SortPreset;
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

function isExpiringSoon(item: TalentPoolItem): boolean {
  if (item.isExpired) return false;
  const remainingMs = new Date(item.expiresAt).getTime() - Date.now();
  return remainingMs > 0 && remainingMs <= EXPIRING_SOON_DAYS * 24 * 60 * 60 * 1000;
}

function CountCard({
  testId,
  label,
  value,
  failed,
  tone,
  icon,
}: {
  testId: string;
  label: string;
  value: number | undefined;
  failed: boolean;
  tone: string;
  icon: React.ReactNode;
}) {
  return (
    <Card className={`p-4 flex items-center justify-between ${tone}`}>
      <div>
        <span className="text-xs font-semibold uppercase text-slate-500">{label}</span>
        <div data-testid={testId} className="text-2xl font-extrabold text-slate-900 mt-1">
          {failed ? (
            <span className="text-sm font-semibold text-rose-600">Lỗi tải</span>
          ) : value === undefined ? (
            <span className="text-sm text-slate-400">…</span>
          ) : (
            value
          )}
        </div>
      </div>
      <div className="w-10 h-10 rounded-xl bg-white/70 flex items-center justify-center text-slate-600">{icon}</div>
    </Card>
  );
}

export function TalentPoolPage() {
  const { authorized } = useAuth();
  const queryClient = useQueryClient();
  const [filters, setFilters] = useState<FilterState>({
    page: 1,
    q: "",
    status: "active",
    sortPreset: "consented_desc",
  });
  const [search, setSearch] = useState("");
  const [previewTarget, setPreviewTarget] = useState<TalentCvTarget | null>(null);
  const [downloadingId, setDownloadingId] = useState<number | null>(null);

  useEffect(() => {
    const term = search.trim();
    const timer = setTimeout(() => {
      setFilters((current) => (current.q === term ? current : { ...current, q: term, page: 1 }));
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [search]);

  const sortConfig = SORT_PRESETS[filters.sortPreset];

  const listQuery = useQuery({
    queryKey: ["talent-pool", "list", filters],
    queryFn: () =>
      authorized((token) =>
        listTalentPool(token, {
          page: filters.page,
          pageSize: PAGE_SIZE,
          q: filters.q,
          status: filters.status,
          sort: sortConfig.sort,
          order: sortConfig.order,
        }),
      ),
  });

  const data = listQuery.data;
  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  useEffect(() => {
    if (data && filters.page > totalPages) {
      setFilters((current) => ({ ...current, page: totalPages }));
    }
  }, [data, filters.page, totalPages]);

  const refresh = () => queryClient.invalidateQueries({ queryKey: ["talent-pool"] });

  const handleDownload = async (item: TalentPoolItem) => {
    if (downloadingId !== null || item.isExpired || !item.cvMimeType) return;
    setDownloadingId(item.candidateId);
    try {
      const { blob, filename } = await authorized((token) =>
        downloadTalentPoolCv(token, item.candidateId),
      );
      saveBlob(blob, filename);
    } catch (err) {
      showToast({ type: "error", message: describeTalentPoolError(err) });
    } finally {
      setDownloadingId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-extrabold text-slate-900">Kho ứng viên tiềm năng</h2>
          <p className="text-xs text-slate-500 mt-1">
            Danh sách ứng viên đã đồng ý lưu hồ sơ để liên hệ khi có vị trí phù hợp (tuân thủ NĐ 13/2023/NĐ-CP).
          </p>
        </div>
        <Button variant="outline" onClick={() => void refresh()} leftIcon={<RefreshCw className="w-4 h-4" />}>
          Làm mới
        </Button>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <CountCard
          testId="talent-count-active"
          label="Còn hạn lưu trữ"
          value={data?.counts.active}
          failed={listQuery.isError}
          tone="border-emerald-200 bg-emerald-50/20"
          icon={<ShieldCheck className="w-5 h-5" />}
        />
        <CountCard
          testId="talent-count-expiring"
          label="Sắp hết hạn (30 ngày)"
          value={data?.counts.expiringSoon}
          failed={listQuery.isError}
          tone="border-amber-200 bg-amber-50/20"
          icon={<Hourglass className="w-5 h-5" />}
        />
        <CountCard
          testId="talent-count-expired"
          label="Đã hết hạn lưu trữ"
          value={data?.counts.expired}
          failed={listQuery.isError}
          tone="border-slate-200"
          icon={<Archive className="w-5 h-5" />}
        />
      </div>

      <TalentSearchPanel onPreview={setPreviewTarget} />

      <div className="bg-white rounded-2xl shadow-xs border border-slate-200 p-4 flex flex-col md:flex-row gap-3 items-center">
        <div className="relative flex-1 w-full">
          <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
          <input
            type="search"
            aria-label="Tìm ứng viên trong kho tiềm năng"
            placeholder="Tìm theo tên, email, SĐT hoặc vị trí ứng tuyển"
            value={search}
            maxLength={SEARCH_MAX}
            onChange={(event) => setSearch(event.target.value)}
            className="w-full pl-10 pr-4 py-2 text-xs bg-slate-50 border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-emerald-500"
          />
        </div>
        <select
          aria-label="Lọc hạn lưu trữ"
          value={filters.status}
          onChange={(event) =>
            setFilters((current) => ({
              ...current,
              status: event.target.value as TalentPoolStatusFilter,
              page: 1,
            }))
          }
          className="w-full md:w-auto bg-white border border-slate-300 rounded-lg px-3 py-2 text-xs"
        >
          <option value="active">Còn hạn lưu trữ</option>
          <option value="expiring_soon">Sắp hết hạn (30 ngày)</option>
          <option value="expired">Đã hết hạn</option>
          <option value="all">Tất cả</option>
        </select>
        <select
          aria-label="Sắp xếp"
          value={filters.sortPreset}
          onChange={(event) =>
            setFilters((current) => ({
              ...current,
              sortPreset: event.target.value as SortPreset,
              page: 1,
            }))
          }
          className="w-full md:w-auto bg-white border border-slate-300 rounded-lg px-3 py-2 text-xs"
        >
          {(Object.entries(SORT_PRESETS) as [SortPreset, (typeof SORT_PRESETS)[SortPreset]][]).map(([key, cfg]) => (
            <option key={key} value={key}>
              {cfg.label}
            </option>
          ))}
        </select>
      </div>

      <div className="bg-white border border-slate-200 rounded-2xl overflow-hidden shadow-xs">
        {listQuery.isPending ? (
          <p className="p-6 text-sm text-slate-500">Đang tải danh sách kho ứng viên tiềm năng...</p>
        ) : listQuery.isError || !data ? (
          <div className="p-6 space-y-3">
            <p className="text-sm text-rose-600">Không tải được danh sách kho ứng viên tiềm năng.</p>
            {listQuery.error && (
              <p className="text-xs text-slate-500">{describeTalentPoolError(listQuery.error)}</p>
            )}
            <Button variant="outline" size="sm" onClick={() => void listQuery.refetch()}>
              Thử lại
            </Button>
          </div>
        ) : data.items.length === 0 ? (
          <p className="p-6 text-sm text-slate-500">Chưa có ứng viên nào phù hợp bộ lọc hiện tại.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 border-b border-slate-200 text-slate-500 font-semibold">
                <tr>
                  <th className="py-3.5 px-6">Ứng viên</th>
                  <th className="py-3.5 px-4">Vị trí đã ứng tuyển</th>
                  <th className="py-3.5 px-4">Nguồn đồng ý</th>
                  <th className="py-3.5 px-4">Thời hạn lưu trữ</th>
                  <th className="py-3.5 px-6 text-right">Thao tác CV</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-slate-700">
                {data.items.map((item) => {
                  const cvUnavailable = item.isExpired || !item.cvMimeType;
                  const expiring = isExpiringSoon(item);
                  return (
                    <tr key={item.consentId} className="hover:bg-slate-50/70 transition-colors">
                      <td className="py-4 px-6">
                        <div className="font-bold text-slate-900 text-sm">{item.fullName}</div>
                        <div className="text-xs text-slate-500 mt-0.5">{item.email}</div>
                        <div className="text-xs text-slate-400">{item.phone}</div>
                      </td>
                      <td className="py-4 px-4 space-y-1">
                        <div className="font-semibold text-slate-800">
                          {item.jobTitle ?? <span className="text-slate-400 font-normal">Chưa gắn vị trí</span>}
                        </div>
                        <div className="flex flex-wrap items-center gap-1.5">
                          {item.applicationStatus && <StatusBadge status={item.applicationStatus} />}
                          {item.aiTotalScore !== null && (
                            <span className="text-xs font-semibold text-emerald-700 bg-emerald-50 border border-emerald-200 rounded px-1.5 py-0.5">
                              AI {item.aiTotalScore.toFixed(1)}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="py-4 px-4 text-slate-600">{SOURCE_LABELS[item.source] ?? item.source}</td>
                      <td className="py-4 px-4 space-y-1">
                        <div className="text-slate-500 flex items-center gap-1">
                          <Clock className="w-3 h-3 text-slate-400" />
                          <span>
                            {formatCompanyDate(item.consentedAt)} → {formatCompanyDate(item.expiresAt)}
                          </span>
                        </div>
                        <div>
                          {item.isExpired ? (
                            <Badge variant="danger">Hết hạn</Badge>
                          ) : expiring ? (
                            <Badge variant="warning">Sắp hết hạn</Badge>
                          ) : (
                            <Badge variant="success">Còn hạn</Badge>
                          )}
                        </div>
                      </td>
                      <td className="py-4 px-6 text-right">
                        <div className="inline-flex items-center gap-2">
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={cvUnavailable}
                            title={item.isExpired ? "Đã hết hạn lưu trữ theo NĐ 13/2023" : undefined}
                            onClick={() => setPreviewTarget(item)}
                            leftIcon={<Eye className="w-3.5 h-3.5" />}
                            aria-label={`Xem CV ${item.fullName}`}
                          >
                            Xem CV
                          </Button>
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={cvUnavailable}
                            isLoading={downloadingId === item.candidateId}
                            title={item.isExpired ? "Đã hết hạn lưu trữ theo NĐ 13/2023" : undefined}
                            onClick={() => void handleDownload(item)}
                            leftIcon={<Download className="w-3.5 h-3.5" />}
                            aria-label={`Tải CV ${item.fullName}`}
                          >
                            Tải CV
                          </Button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="flex items-center justify-end gap-3 text-xs text-slate-600">
        <span>
          Trang {filters.page} / {totalPages}
        </span>
        <Button
          variant="outline"
          size="sm"
          disabled={filters.page <= 1}
          onClick={() => setFilters((current) => ({ ...current, page: current.page - 1 }))}
        >
          Trang trước
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={!data || filters.page >= totalPages}
          onClick={() => setFilters((current) => ({ ...current, page: current.page + 1 }))}
        >
          Trang sau
        </Button>
      </div>

      {previewTarget && (
        <TalentPoolCvModal candidate={previewTarget} onClose={() => setPreviewTarget(null)} />
      )}
    </div>
  );
}
