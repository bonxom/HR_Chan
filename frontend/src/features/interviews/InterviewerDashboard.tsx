import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { ClipboardCheck, Eye, Video } from "lucide-react";
import { useAuth } from "@/features/auth/AuthProvider";
import { formatCompanyDate, formatCompanyTime } from "@/features/applications/format";
import { Button } from "@/shared/components/ui/Button";
import { listInterviews } from "./api";
import { ListState, PAGE_SIZE, Pager, StatusBadge, useClampPage } from "./InterviewCalendar";
import { InterviewProfileModal } from "./InterviewerEvaluationModal";
import type { InterviewSummary } from "./types";

function byDay(items: InterviewSummary[]) {
  const groups = new Map<string, InterviewSummary[]>();
  for (const item of items) {
    const day = formatCompanyDate(item.startAt);
    groups.set(day, [...(groups.get(day) ?? []), item]);
  }
  return [...groups.entries()];
}

// Lịch của người phỏng vấn: chuẩn bị và tham dự buổi sắp tới; chấm điểm ở trang riêng.
export function InterviewerDashboard() {
  const { authorized } = useAuth();
  const [page, setPage] = useState(1);
  const [openId, setOpenId] = useState<number | null>(null);
  const query = useQuery({
    queryKey: ["interviews", "mine", "upcoming", page],
    queryFn: () => authorized((token) => listInterviews(token, "mine", { page, pageSize: PAGE_SIZE, view: "upcoming" })),
  });

  useClampPage(page, query.data?.total, setPage);
  // Buổi quá hạn nhập kết quả đã kết thúc nên không nằm trong lịch sắp tới: chỉ báo số lượng.
  const overdue = useQuery({
    queryKey: ["interviews", "mine", "overdue-count"],
    queryFn: () => authorized((token) => listInterviews(token, "mine", { page: 1, pageSize: 1, view: "overdue" })),
  });
  const overdueCount = overdue.data?.total ?? 0;
  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-extrabold text-slate-900">Lịch phỏng vấn của tôi</h2>
        <p className="text-xs text-slate-500 mt-1">
          Các buổi sắp tới và đang diễn ra: xem hồ sơ ứng viên trước giờ phỏng vấn và vào phòng Meet.
        </p>
      </div>

      {overdue.isError ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900"
        >
          <span>Không tải được số buổi quá hạn nhập kết quả.</span>
          <Button variant="outline" size="sm" onClick={() => void overdue.refetch()}>
            Thử lại
          </Button>
        </div>
      ) : (
        overdueCount > 0 && (
          <Link
            to="/app/interviewer/evaluations"
            className="block p-3 text-sm font-semibold text-rose-700 bg-rose-50 border border-rose-200 rounded-xl hover:underline"
          >
            Bạn có {overdueCount} buổi quá hạn nhập kết quả. Chấm điểm ngay
          </Link>
        )
      )}

      <div className="bg-white border border-slate-200 rounded-2xl overflow-hidden">
        <ListState query={query} empty="Không có buổi phỏng vấn sắp tới.">
          {(data) => (
            <div className="divide-y divide-slate-100">
              {byDay(data.items).map(([day, items]) => (
                <section key={day} className="p-4 space-y-2">
                  <h3 className="text-sm font-bold text-slate-800">Ngày {day}</h3>
                  <ul className="space-y-2">
                    {items.map((item) => (
                      <li
                        key={item.id}
                        className="flex flex-wrap items-center justify-between gap-3 p-3 border border-slate-200 rounded-xl text-xs"
                      >
                        <div className="flex items-center gap-4">
                          <span className="font-bold text-slate-900 whitespace-nowrap">
                            {formatCompanyTime(item.startAt)}–{formatCompanyTime(item.endAt)}
                          </span>
                          <div>
                            <div className="font-bold text-slate-900">{item.candidateName}</div>
                            <div className="text-slate-500">{item.jobTitle}</div>
                          </div>
                          <StatusBadge status={item.status} />
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                          {item.calendarProvider === "fake" && <span className="text-amber-800">Lịch mô phỏng cũ — cần HR cập nhật phòng họp.</span>}
                          {item.meetLink && (
                            <a
                              href={item.meetLink}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex items-center gap-1 font-medium text-emerald-700 hover:underline"
                            >
                              <Video className="w-3.5 h-3.5" /> Vào phòng Meet
                            </a>
                          )}
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => setOpenId(item.id)}
                            leftIcon={<Eye className="w-3.5 h-3.5" />}
                            aria-label={`Xem hồ sơ ${item.candidateName}`}
                          >
                            Xem hồ sơ
                          </Button>
                          {item.canEnterResult && (
                            <Link
                              to={`/app/interviewer/evaluations?interview=${item.id}`}
                              aria-label={`Chấm điểm ${item.candidateName}`}
                              className="inline-flex items-center gap-1 h-8 px-3 rounded-control bg-brand text-white font-medium hover:bg-brand-hover"
                            >
                              <ClipboardCheck className="w-3.5 h-3.5" /> Chấm điểm
                            </Link>
                          )}
                        </div>
                      </li>
                    ))}
                  </ul>
                </section>
              ))}
            </div>
          )}
        </ListState>
      </div>

      <Pager page={page} total={query.data?.total} onPage={setPage} />

      {openId !== null && <InterviewProfileModal interviewId={openId} onClose={() => setOpenId(null)} />}
    </div>
  );
}
