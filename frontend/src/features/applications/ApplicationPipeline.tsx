import { useState } from 'react';
import { Search, Eye, Users, Clock, CheckCircle2 } from 'lucide-react';
import { StatusBadge } from '@/shared/components/ui/Badge';
import { Button } from '@/shared/components/ui/Button';
import { Card } from '@/shared/components/ui/Card';
import { ApplicationReviewModal } from './ApplicationReviewModal';
import { QueryFeedback } from './QueryFeedback';
import { ScreeningSummary } from './ScreeningSummary';
import { isApplicationAccessError } from './api';
import { useApplications } from './queries';
import type { StatusGroup } from './types';

export function ApplicationPipeline() {
  const [search, setSearch] = useState('');
  const [statusGroup, setStatusGroup] = useState<StatusGroup>('ALL');
  const [page, setPage] = useState(1);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const query = useApplications({ q: search.trim(), statusGroup, page, pageSize: 20 });
  const data = isApplicationAccessError(query.error) ? undefined : query.data;
  const counts = data?.counts;
  const pages = Math.max(1, Math.ceil((data?.total ?? 0) / (data?.pageSize ?? 20)));
  const tabs: { value: StatusGroup; label: string }[] = [
    { value: 'ALL', label: 'Tất cả' },
    { value: 'PENDING_HR_REVIEW', label: `Chờ HR duyệt (${counts?.pendingHrReview ?? '—'})` },
    { value: 'INTERVIEWS', label: 'Phỏng vấn' },
    { value: 'PROBATION', label: 'Thử việc' },
  ];
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-4">
        {[
          {
            label: 'Tổng số hồ sơ',
            value: counts?.all,
            Icon: Users,
            tone: 'text-slate-700 bg-slate-100',
          },
          {
            label: 'Chờ HR xét duyệt',
            value: counts?.pendingHrReview,
            Icon: Clock,
            tone: 'text-amber-700 bg-amber-50',
          },
          {
            label: 'Đang phỏng vấn',
            value: counts?.interviews,
            Icon: CheckCircle2,
            tone: 'text-sky-700 bg-sky-50',
          },
          {
            label: 'Đang thử việc',
            value: counts?.probation,
            Icon: Users,
            tone: 'text-teal-700 bg-teal-50',
          },
        ].map(({ label, value, Icon, tone }) => (
          <Card key={label} className="flex items-center justify-between border-slate-200 p-4">
            <div>
              <span className="text-xs font-semibold uppercase text-slate-500">{label}</span>
              <div className="mt-1 text-2xl font-extrabold text-slate-900">{value ?? '—'}</div>
            </div>
            <div className={`flex h-10 w-10 items-center justify-center rounded-xl ${tone}`}>
              <Icon className="h-5 w-5" />
            </div>
          </Card>
        ))}
      </div>
      <div className="flex flex-col items-center justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs md:flex-row">
        <div className="relative w-full flex-1">
          <Search className="absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            type="search"
            aria-label="Tìm hồ sơ"
            maxLength={200}
            placeholder="Tìm theo tên, email, điện thoại, vị trí tuyển dụng..."
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
              setSelectedId(null);
            }}
            className="w-full rounded-xl border border-slate-200 bg-slate-50 py-2 pl-10 pr-4 text-xs focus:outline-none focus:ring-2 focus:ring-emerald-500"
          />
        </div>
        <div
          className="flex w-full items-center gap-1.5 overflow-x-auto md:w-auto"
          aria-label="Nhóm trạng thái"
        >
          {tabs.map((tab) => (
            <button
              key={tab.value}
              type="button"
              aria-pressed={statusGroup === tab.value}
              onClick={() => {
                setStatusGroup(tab.value);
                setPage(1);
                setSelectedId(null);
              }}
              className={`cursor-pointer whitespace-nowrap rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${statusGroup === tab.value ? 'bg-slate-900 text-white' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'}`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>
      <QueryFeedback
        loading={query.isPending}
        error={query.error}
        retry={() => void query.refetch()}
      />
      {data && (
        <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 font-semibold text-slate-500">
                <tr>
                  <th className="px-6 py-3.5">Ứng viên &amp; Liên hệ</th>
                  <th className="px-4 py-3.5">Vị trí ứng tuyển</th>
                  <th className="px-4 py-3.5">Điểm AI</th>
                  <th className="px-4 py-3.5">Ngày nộp</th>
                  <th className="px-4 py-3.5">Trạng thái hồ sơ</th>
                  <th className="px-6 py-3.5 text-right">Chi tiết</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-slate-700">
                {data.items.map((app) => (
                  <tr key={app.id} className="transition-colors hover:bg-slate-50/70">
                    <td className="px-6 py-4">
                      <div className="text-sm font-bold text-slate-900">{app.candidateName}</div>
                      <div className="mt-0.5 text-slate-500">
                        {app.candidateEmail}
                        {app.candidatePhone !== null && <> • {app.candidatePhone}</>}
                      </div>
                    </td>
                    <td className="px-4 py-4">
                      <div className="font-semibold text-slate-800">{app.jobTitle}</div>
                      <div className="text-slate-500">{app.departmentName}</div>
                    </td>
                    <td className="px-4 py-4">
                      <ScreeningSummary application={app} />
                    </td>
                    <td className="px-4 py-4 font-medium text-slate-500">
                      {new Date(app.submittedAt).toLocaleDateString('vi-VN')}
                    </td>
                    <td className="px-4 py-4">
                      <StatusBadge status={app.status} />
                    </td>
                    <td className="px-6 py-4 text-right">
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => setSelectedId(app.id)}
                        leftIcon={<Eye className="h-3.5 w-3.5" />}
                      >
                        Xét duyệt &amp; Giải trình
                      </Button>
                    </td>
                  </tr>
                ))}
                {data.items.length === 0 && (
                  <tr>
                    <td colSpan={6} className="p-10 text-center text-slate-500">
                      Không có hồ sơ phù hợp.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3 text-xs text-slate-600">
        <span>
          Trang {page} / {pages} • {data?.total ?? '—'} hồ sơ
        </span>
        <div className="flex gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={page === 1 || query.isFetching}
            onClick={() => setPage((p) => p - 1)}
          >
            Trang trước
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={!data || page >= pages || query.isFetching}
            onClick={() => setPage((p) => p + 1)}
          >
            Trang sau
          </Button>
        </div>
      </div>
      <ApplicationReviewModal
        mode="real"
        applicationId={selectedId}
        isOpen={selectedId !== null}
        onClose={() => setSelectedId(null)}
      />
    </div>
  );
}
