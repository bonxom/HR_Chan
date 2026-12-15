import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Lock, UserCheck } from "lucide-react";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { showToast } from "@/shared/components/ui/Toast";
import { useAuth } from "@/features/auth/AuthProvider";
import { assignTraineeRoles, describeAdminError, listProbationAccounts, lockCompletedTrainee } from "./api";
import type { ProbationAccount, TraineeNextRole } from "./types";

const ROLE_OPTIONS: { value: TraineeNextRole; label: string }[] = [
  { value: "HR", label: "HR" },
  { value: "INTERVIEWER", label: "Người phỏng vấn" },
  { value: "DEPT_MANAGER", label: "Quản lý bộ phận" },
];
const QUERY_KEY = ["probation-accounts"];

/** "2026-12-14" → "14/12/2026". */
function plainDate(value: string): string {
  const [year, month, day] = value.slice(0, 10).split("-");
  return `${day}/${month}/${year}`;
}

type Action = { kind: "roles" | "lock"; item: ProbationAccount };

// Tài khoản thử việc Đạt, "Chờ Admin xử lý": gán vai trò mới hoặc khóa (Hoàn thành thử việc).
// Admin chỉ thấy thông tin tài khoản, không thấy nhận xét hay kết quả task.
export function ProbationAccounts() {
  const { authorized } = useAuth();
  const queryClient = useQueryClient();
  const [action, setAction] = useState<Action | null>(null);
  const [roles, setRoles] = useState<TraineeNextRole[]>([]);
  const [error, setError] = useState<string | null>(null);

  const listQuery = useQuery({
    queryKey: QUERY_KEY,
    queryFn: () => authorized((token) => listProbationAccounts(token)),
    staleTime: 0,
  });

  const mutation = useMutation({
    mutationFn: (current: Action) =>
      authorized((token) =>
        current.kind === "roles"
          ? assignTraineeRoles(token, current.item.accountId, roles)
          : lockCompletedTrainee(token, current.item.accountId),
      ),
    retry: false,
    onSuccess: (_data, current) => {
      setAction(null);
      void queryClient.invalidateQueries({ queryKey: QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: ["accounts"] });
      showToast({
        type: "success",
        message:
          current.kind === "roles"
            ? `Đã gán vai trò mới cho ${current.item.fullName}.`
            : `Đã khóa tài khoản ${current.item.fullName} (Hoàn thành thử việc).`,
      });
    },
    onError: (failure) => {
      setError(describeAdminError(failure));
      void queryClient.invalidateQueries({ queryKey: QUERY_KEY });
    },
  });

  const open = (kind: Action["kind"], item: ProbationAccount) => {
    setAction({ kind, item });
    setRoles([]);
    setError(null);
  };

  const confirm = () => {
    if (!action || mutation.isPending) return;
    if (action.kind === "roles" && roles.length === 0) {
      setError("Chọn ít nhất một vai trò.");
      return;
    }
    setError(null);
    mutation.mutate(action);
  };

  const toggle = (role: TraineeNextRole) =>
    setRoles((current) => (current.includes(role) ? current.filter((r) => r !== role) : [...current, role]));

  const items = listQuery.data ?? [];
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Tài khoản thử việc chờ xử lý</h1>
        <p className="text-sm text-slate-500">
          Nhân viên đã hoàn thành thử việc. Gán vai trò nghiệp vụ mới để tiếp tục làm việc, hoặc khóa tài khoản với
          lý do "Hoàn thành thử việc".
        </p>
      </div>
      {error && !action && (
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
          <p className="p-6 text-sm text-slate-500">Không có tài khoản thử việc nào chờ xử lý.</p>
        ) : (
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs uppercase text-slate-500">
              <tr>
                <th className="p-3">Họ và tên</th>
                <th className="p-3">Email công ty</th>
                <th className="p-3">Vị trí</th>
                <th className="p-3">Phòng ban</th>
                <th className="p-3">Kết thúc thử việc</th>
                <th className="p-3" />
              </tr>
            </thead>
            <tbody>
              {items.map((item) => {
                const current = action?.item.accountId === item.accountId ? action : null;
                return (
                  <tr key={item.accountId} className="border-t border-slate-100 align-top">
                    <td className="p-3 font-semibold text-slate-900">{item.fullName}</td>
                    <td className="p-3">{item.email}</td>
                    <td className="p-3">{item.jobTitle}</td>
                    <td className="p-3">{item.departmentName}</td>
                    <td className="p-3">{plainDate(item.endDate)}</td>
                    <td className="p-3">
                      {current ? (
                        <div className="w-72 space-y-2">
                          {current.kind === "roles" ? (
                            <fieldset className="space-y-1">
                              <legend className="text-xs font-semibold text-slate-600">Vai trò mới</legend>
                              {ROLE_OPTIONS.map((option) => (
                                <label key={option.value} className="flex items-center gap-2 text-sm">
                                  <input
                                    type="checkbox"
                                    checked={roles.includes(option.value)}
                                    onChange={() => toggle(option.value)}
                                  />
                                  {option.label}
                                </label>
                              ))}
                            </fieldset>
                          ) : (
                            <p className="text-sm text-slate-700">
                              Khóa tài khoản của {item.fullName} với lý do "Hoàn thành thử việc"? Mọi phiên đăng nhập
                              sẽ kết thúc.
                            </p>
                          )}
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
                                setAction(null);
                                setError(null);
                              }}
                            >
                              Hủy
                            </Button>
                            <Button size="sm" isLoading={mutation.isPending} onClick={confirm}>
                              {current.kind === "roles" ? "Lưu vai trò" : "Xác nhận khóa"}
                            </Button>
                          </div>
                        </div>
                      ) : (
                        <div className="flex flex-wrap justify-end gap-2">
                          <Button
                            size="sm"
                            leftIcon={<UserCheck className="h-4 w-4" />}
                            disabled={mutation.isPending}
                            onClick={() => open("roles", item)}
                          >
                            Gán vai trò
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            leftIcon={<Lock className="h-4 w-4" />}
                            disabled={mutation.isPending}
                            onClick={() => open("lock", item)}
                          >
                            Khóa
                          </Button>
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
