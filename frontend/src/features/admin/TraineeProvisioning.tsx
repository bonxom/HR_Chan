import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { UserPlus } from "lucide-react";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { Input } from "@/shared/components/ui/Input";
import { showToast } from "@/shared/components/ui/Toast";
import { useAuth } from "@/features/auth/AuthProvider";
import { ApiError } from "@/shared/services/client";
import { describeAdminError, listPendingTrainees, provisionTrainee } from "./api";
import type { PendingTrainee } from "./types";

/** "2026-12-14" → "14/12/2026". */
function plainDate(value: string): string {
  const [year, month, day] = value.split("-");
  return `${day}/${month}/${year}`;
}

// Admin chỉ thấy thông tin cần để cấp tài khoản (không CV, không điểm).
export function TraineeProvisioning() {
  const { authorized } = useAuth();
  const queryClient = useQueryClient();
  const [target, setTarget] = useState<PendingTrainee | null>(null);
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);

  const listQuery = useQuery({
    queryKey: ["trainee-provisioning"],
    queryFn: () => authorized((token) => listPendingTrainees(token)),
    staleTime: 0,
  });

  const mutation = useMutation({
    mutationFn: (item: PendingTrainee) =>
      authorized((token) =>
        provisionTrainee(token, item.applicationId, { companyEmail: email, version: item.version }),
      ),
    retry: false,
    onSuccess: () => {
      setTarget(null);
      setEmail("");
      void queryClient.invalidateQueries({ queryKey: ["trainee-provisioning"] });
      void queryClient.invalidateQueries({ queryKey: ["accounts"] });
      showToast({
        type: "success",
        message: "Đã cấp tài khoản thử việc. Email đặt mật khẩu đang chờ gửi tới nhân viên.",
      });
    },
    onError: (failure) => {
      setError(describeAdminError(failure));
      if (failure instanceof ApiError && failure.status === 409 && failure.code !== "duplicate_email") {
        setTarget(null);
        void queryClient.invalidateQueries({ queryKey: ["trainee-provisioning"] });
      }
    },
  });

  const submit = () => {
    if (!target || mutation.isPending) return;
    if (!email.trim()) {
      setError("Vui lòng nhập email công ty.");
      return;
    }
    setError(null);
    mutation.mutate(target);
  };

  const items = listQuery.data ?? [];
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Cấp tài khoản thử việc</h1>
        <p className="text-sm text-slate-500">
          Ứng viên đã đồng ý lời mời thử việc. Nhập email công ty để tạo tài khoản; hệ thống gửi đường dẫn
          đặt mật khẩu, không gửi mật khẩu.
        </p>
      </div>
      {error && !target && (
        <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
          {error}
        </p>
      )}
      <Card className="overflow-x-auto">
        {listQuery.isPending ? (
          <p className="p-6 text-sm text-slate-500">Đang tải...</p>
        ) : listQuery.isError ? (
          <p className="p-6 text-sm text-rose-600">{describeAdminError(listQuery.error)}</p>
        ) : items.length === 0 ? (
          <p className="p-6 text-sm text-slate-500">Không có hồ sơ nào đang chờ cấp tài khoản.</p>
        ) : (
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs uppercase text-slate-500">
              <tr>
                <th className="p-3">Họ và tên</th>
                <th className="p-3">Vị trí</th>
                <th className="p-3">Phòng ban</th>
                <th className="p-3">Ngày bắt đầu</th>
                <th className="p-3">Quản lý</th>
                <th className="p-3" />
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.applicationId} className="border-t border-slate-100 align-top">
                  <td className="p-3 font-semibold text-slate-900">{item.candidateName}</td>
                  <td className="p-3">{item.jobTitle}</td>
                  <td className="p-3">{item.department}</td>
                  <td className="p-3">
                    {plainDate(item.startDate)}
                    <span className="block text-xs text-slate-500">{item.durationDays} ngày</span>
                  </td>
                  <td className="p-3">{item.managerName}</td>
                  <td className="p-3">
                    {target?.applicationId === item.applicationId ? (
                      <div className="w-72 space-y-2">
                        <Input
                          label="Email công ty"
                          name={`company-email-${item.applicationId}`}
                          type="email"
                          value={email}
                          onChange={(event) => setEmail(event.target.value)}
                          helperText="Chỉ chấp nhận email trên tên miền công ty."
                        />
                        {error && (
                          <p role="alert" className="text-xs text-rose-600">
                            {error}
                          </p>
                        )}
                        <div className="flex justify-end gap-2">
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={mutation.isPending}
                            onClick={() => {
                              setTarget(null);
                              setError(null);
                            }}
                          >
                            Hủy
                          </Button>
                          <Button size="sm" isLoading={mutation.isPending} onClick={submit}>
                            Tạo tài khoản
                          </Button>
                        </div>
                      </div>
                    ) : (
                      <Button
                        size="sm"
                        leftIcon={<UserPlus className="h-4 w-4" />}
                        disabled={mutation.isPending}
                        onClick={() => {
                          setTarget(item);
                          setEmail("");
                          setError(null);
                        }}
                      >
                        Cấp tài khoản
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
