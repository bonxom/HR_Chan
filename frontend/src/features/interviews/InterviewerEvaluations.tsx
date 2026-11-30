import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { useAuth } from "@/features/auth/AuthProvider";
import { formatCompanyDateTime } from "@/features/applications/format";
import { listInterviews } from "./api";
import { GradingAction, ListState, OverdueBadge, PAGE_SIZE, Pager, ResultCell, useClampPage } from "./InterviewCalendar";
import { InterviewGradingModal } from "./InterviewerEvaluationModal";

type Tab = "to_grade" | "graded";
const TABS: { id: Tab; label: string; empty: string }[] = [
  { id: "to_grade", label: "Chờ chấm", empty: "Không có buổi nào chờ chấm." },
  { id: "graded", label: "Đã chấm", empty: "Chưa có buổi nào đã chấm." },
];

// Chấm điểm phỏng vấn: hàng chờ chấm và kết quả đã chấm; ?interview= mở thẳng phiếu chấm.
export function InterviewerEvaluations() {
  const { authorized } = useAuth();
  const [tab, setTab] = useState<Tab>("to_grade");
  const [page, setPage] = useState(1);
  const [searchParams, setSearchParams] = useSearchParams();
  const openId = Number(searchParams.get("interview")) || null;
  const query = useQuery({
    queryKey: ["interviews", "mine", tab, page],
    queryFn: () => authorized((token) => listInterviews(token, "mine", { page, pageSize: PAGE_SIZE, view: tab })),
  });
  useClampPage(page, query.data?.total, setPage);
  const current = TABS.find((item) => item.id === tab)!;
  const open = (id: number | null) =>
    setSearchParams((params) => {
      if (id === null) params.delete("interview");
      else params.set("interview", String(id));
      return params;
    });

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-extrabold text-slate-900">Chấm điểm phỏng vấn</h2>
        <p className="text-xs text-slate-500 mt-1">
          Chấm theo từng tiêu chí của tin tuyển dụng sau giờ bắt đầu buổi phỏng vấn. Kết quả đã lưu không sửa được.
        </p>
      </div>

      <div role="tablist" className="flex gap-2">
        {TABS.map((item) => (
          <button
            key={item.id}
            role="tab"
            aria-selected={tab === item.id}
            onClick={() => {
              setTab(item.id);
              setPage(1);
            }}
            className={`px-4 py-2 rounded-xl text-xs font-semibold border ${
              tab === item.id ? "bg-brand text-white border-brand" : "bg-white text-slate-600 border-slate-200"
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      <div className="bg-white border border-slate-200 rounded-2xl overflow-hidden">
        <ListState query={query} empty={current.empty}>
          {(data) => (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 border-b border-slate-200 text-slate-500 font-semibold">
                  <tr>
                    <th className="py-3 px-5">Thời gian</th>
                    <th className="py-3 px-4">Ứng viên</th>
                    <th className="py-3 px-4">Kết quả</th>
                    <th className="py-3 px-5 text-right">Thao tác</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-slate-700">
                  {data.items.map((item) => (
                    <tr key={item.id}>
                      <td className="py-3 px-5 whitespace-nowrap">{formatCompanyDateTime(item.startAt)}</td>
                      <td className="py-3 px-4">
                        <div className="font-bold text-slate-900">{item.candidateName}</div>
                        <div className="text-slate-500">{item.jobTitle}</div>
                      </td>
                      <td className="py-3 px-4">
                        <ResultCell item={item} />
                        <div>
                          <OverdueBadge item={item} />
                        </div>
                      </td>
                      <td className="py-3 px-5 text-right">
                        <GradingAction item={item} onOpen={() => open(item.id)} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </ListState>
      </div>

      <Pager page={page} total={query.data?.total} onPage={setPage} />

      {openId !== null && <InterviewGradingModal interviewId={openId} onClose={() => open(null)} />}
    </div>
  );
}
