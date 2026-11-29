import { useState, type FC } from 'react';
import { Link } from 'react-router';
import { AlertTriangle, CalendarX2, ChevronLeft, ChevronRight, Info, MessageSquareQuote, Video } from 'lucide-react';
import { Button } from '@/shared/components/ui/Button';
import { Card } from '@/shared/components/ui/Card';
import { describeInterviewError, useInterviews } from './api';
import { InterviewStatusBadge, formatInterviewTime } from './display';
import type { Interview, InterviewQuery } from './types';

type TabKey = 'upcoming' | 'reschedule' | 'cancelled' | 'all';

const PAGE_SIZE = 20;

const dayFormatter = new Intl.DateTimeFormat('vi-VN', { weekday: 'long', day: '2-digit', month: '2-digit', year: 'numeric' });

function tabQuery(tab: TabKey, now: string, page: number): InterviewQuery {
  const base = { page, pageSize: PAGE_SIZE };
  switch (tab) {
    case 'upcoming':
      return { ...base, status: ['SCHEDULED', 'CONFIRMED'], startFrom: now, order: 'asc' };
    case 'reschedule':
      return { ...base, status: ['RESCHEDULE_REQUESTED'], order: 'asc' };
    case 'cancelled':
      return { ...base, status: ['CANCELLED'], order: 'desc' };
    default:
      return { ...base, order: 'desc' };
  }
}

const EMPTY_TEXT: Record<TabKey, string> = {
  upcoming: 'Không có buổi phỏng vấn nào sắp tới.',
  reschedule: 'Không có yêu cầu đổi lịch nào cần xử lý.',
  cancelled: 'Chưa có buổi phỏng vấn nào bị hủy.',
  all: 'Chưa có buổi phỏng vấn nào.',
};

function groupByDay(items: Interview[]) {
  const groups: { day: string; items: Interview[] }[] = [];
  for (const item of items) {
    const day = dayFormatter.format(new Date(item.startAt));
    const last = groups.at(-1);
    if (last && last.day === day) last.items.push(item);
    else groups.push({ day, items: [item] });
  }
  return groups;
}

const InterviewRow: FC<{ item: Interview }> = ({ item }) => (
  <li className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:gap-5">
    <div className="w-28 shrink-0 text-sm font-semibold tabular-nums text-ink">{formatInterviewTime(item)}</div>
    <div className="min-w-0 flex-1 space-y-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <p className="font-medium text-ink">{item.candidateName}</p>
        <InterviewStatusBadge status={item.status} />
      </div>
      <p className="text-[13px] text-ink-muted">
        <span>{item.jobTitle}</span>
        <span className="mx-1.5 text-line-strong">·</span>
        <span>{item.candidateEmail}</span>
      </p>
      <p className="text-xs text-ink-subtle">Người phỏng vấn: {item.interviewerName}</p>
      {item.rescheduleNote && (
        <p className="flex items-start gap-2 rounded-control bg-warning-soft/70 px-3 py-2 text-[13px] text-warning-ink">
          <MessageSquareQuote className="mt-0.5 h-4 w-4 shrink-0" />
          <span>Ứng viên: “{item.rescheduleNote}”</span>
        </p>
      )}
      {item.declineReason && (
        <p className="text-[13px] text-danger-ink">Lý do hủy: {item.declineReason}</p>
      )}
      {item.needsManualCalendarFix && (
        <p className="flex items-center gap-1.5 text-xs font-medium text-danger-ink">
          <AlertTriangle className="h-3.5 w-3.5" />
          <span>Cần sửa lịch thủ công</span>
        </p>
      )}
    </div>
    <div className="flex shrink-0 items-start gap-2 sm:flex-col sm:items-end">
      {item.meetLink && item.status !== 'CANCELLED' && (
        <a
          href={item.meetLink}
          target="_blank"
          rel="noreferrer"
          className="inline-flex h-8 items-center gap-1.5 rounded-control border border-line-strong bg-surface/80 px-3 text-[13px] font-medium text-ink hover:bg-surface"
        >
          <Video className="h-3.5 w-3.5" /> Vào phòng Meet
        </a>
      )}
      <Link to="/app/hr/applications" className="inline-flex h-8 items-center text-[13px] font-medium text-brand hover:underline">
        Xem hồ sơ
      </Link>
    </div>
  </li>
);

export const InterviewCalendar: FC = () => {
  // Fixed per visit so the "upcoming" query key stays stable between renders.
  const [now] = useState(() => new Date().toISOString());
  const [tab, setTab] = useState<TabKey>('upcoming');
  const [page, setPage] = useState(1);

  const query = useInterviews(tabQuery(tab, now, page));
  const reschedule = useInterviews({ status: ['RESCHEDULE_REQUESTED'], pageSize: 1 });
  const rescheduleCount = reschedule.data?.total;

  const tabs: { key: TabKey; label: string; count?: number }[] = [
    { key: 'upcoming', label: 'Sắp tới' },
    { key: 'reschedule', label: 'Cần xử lý đổi lịch', count: rescheduleCount },
    { key: 'cancelled', label: 'Đã hủy' },
    { key: 'all', label: 'Tất cả' },
  ];

  const data = query.data;
  const pageCount = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-ink">Lịch phỏng vấn</h1>
        <p className="mt-1 text-sm text-ink-muted">
          Các buổi phỏng vấn đã mời qua Pipeline và phản hồi của ứng viên.
        </p>
      </div>

      <p className="flex items-start gap-2 text-[13px] text-ink-muted">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-ink-subtle" />
        Đổi lịch, hủy lịch và chấm kết quả phỏng vấn chưa được hỗ trợ trên màn hình này.
      </p>

      <Card className="overflow-hidden p-0!">
        <div className="flex flex-wrap gap-x-5 border-b border-line px-5" role="tablist">
          {tabs.map((item) => (
            <button
              key={item.key}
              type="button"
              role="tab"
              aria-selected={tab === item.key}
              onClick={() => {
                setTab(item.key);
                setPage(1);
              }}
              className={`-mb-px flex cursor-pointer items-center gap-1.5 border-b-2 px-0.5 py-3 text-sm transition-colors ${
                tab === item.key ? 'border-brand font-medium text-ink' : 'border-transparent text-ink-muted hover:text-ink'
              }`}
            >
              {item.label}
              {item.count !== undefined && item.count > 0 && (
                <span className="rounded-full bg-warning-soft px-1.5 text-xs tabular-nums text-warning-ink">{item.count}</span>
              )}
            </button>
          ))}
        </div>

        {query.isPending ? (
          <ul className="divide-y divide-line" aria-label="Đang tải">
            {[0, 1, 2].map((index) => (
              <li key={index} className="flex gap-5 px-5 py-4">
                <span className="h-4 w-24 animate-pulse rounded bg-ink/5" />
                <span className="h-4 flex-1 animate-pulse rounded bg-ink/5" />
              </li>
            ))}
          </ul>
        ) : query.isError ? (
          <div className="flex flex-col items-center gap-3 px-6 py-12 text-center">
            <p role="alert" className="text-sm text-danger-ink">
              {describeInterviewError(query.error)}
            </p>
            <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
              Thử lại
            </Button>
          </div>
        ) : data && data.items.length === 0 ? (
          <div className="flex flex-col items-center px-6 py-14 text-center">
            <CalendarX2 className="mb-3 h-8 w-8 text-ink-subtle" />
            <p className="text-sm font-medium text-ink">{EMPTY_TEXT[tab]}</p>
          </div>
        ) : (
          data && (
            <div>
              {groupByDay(data.items).map((group) => (
                <section key={group.day}>
                  <h2 className="border-b border-line bg-ink/[0.025] px-5 py-2 text-xs font-medium capitalize text-ink-muted">
                    {group.day}
                  </h2>
                  <ul className="divide-y divide-line">
                    {group.items.map((item) => (
                      <InterviewRow key={item.id} item={item} />
                    ))}
                  </ul>
                </section>
              ))}
              {pageCount > 1 && (
                <div className="flex items-center justify-between border-t border-line px-5 py-3 text-[13px] text-ink-muted">
                  <span>
                    Trang {page}/{pageCount} · {data.total} buổi
                  </span>
                  <div className="flex gap-2">
                    <Button
                      variant="outline"
                      size="sm"
                      aria-label="Trang trước"
                      disabled={page <= 1}
                      onClick={() => setPage((value) => value - 1)}
                    >
                      <ChevronLeft className="h-4 w-4" />
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      aria-label="Trang sau"
                      disabled={page >= pageCount}
                      onClick={() => setPage((value) => value + 1)}
                    >
                      <ChevronRight className="h-4 w-4" />
                    </Button>
                  </div>
                </div>
              )}
            </div>
          )
        )}
      </Card>
    </div>
  );
};
