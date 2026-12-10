import React from "react";
import { CheckCircle2 } from "lucide-react";
import { Card } from "@/shared/components/ui/Card";
import { MockDataBanner } from "@/shared/components/ui/MockDataIndicator";

export const ProbationMockView: React.FC = () => {
  return (
    <div className="space-y-5">
      <MockDataBanner description="Báo cáo hiệu quả thử việc (UC1.14) hiện sử dụng dữ liệu tĩnh giả lập vì phân hệ Thử việc (Nhóm 4) chưa triển khai backend. Chức năng xuất báo cáo bị vô hiệu hóa ở tab này." />

      <Card className="space-y-4">
        <div className="flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4 text-teal-600" />
          <h3 className="text-sm font-bold text-ink">Hiệu quả Thử việc (UC1.14 — Dữ liệu mẫu)</h3>
        </div>

        <div className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-2">
          <div className="flex items-center justify-between rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <span className="text-slate-600">Tỷ lệ Đạt thử việc chính thức:</span>
            <span className="text-sm font-extrabold text-teal-700">83.3%</span>
          </div>
          <div className="flex items-center justify-between rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <span className="text-slate-600">Tỷ lệ nộp task đúng hạn:</span>
            <span className="text-sm font-extrabold text-emerald-700">92.0%</span>
          </div>
          <div className="flex items-center justify-between rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <span className="text-slate-600">Số task trung bình mỗi đợt thử việc:</span>
            <span className="text-sm font-extrabold text-slate-900">8 task</span>
          </div>
          <div className="flex items-center justify-between rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <span className="text-slate-600">Thời gian thử việc trung bình:</span>
            <span className="text-sm font-extrabold text-slate-900">60 ngày</span>
          </div>
        </div>
      </Card>
    </div>
  );
};
