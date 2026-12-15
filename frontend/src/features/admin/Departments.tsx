import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Building2 } from "lucide-react";
import { Badge } from "@/shared/components/ui/Badge";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { Input } from "@/shared/components/ui/Input";
import { showToast } from "@/shared/components/ui/Toast";
import { useAuth } from "@/features/auth/AuthProvider";
import { createDepartment, describeAdminError, listAllDepartments, renameDepartment } from "./api";
import type { ManagedDepartment } from "./types";

/** Phòng ban (bản tối thiểu): xem, thêm, đổi tên; không xóa hay tắt. */
export function Departments() {
  const { authorized } = useAuth();
  const queryClient = useQueryClient();
  const [newName, setNewName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ id: number; name: string } | null>(null);

  const departments = useQuery({
    queryKey: ["admin-departments", "all"],
    queryFn: () => authorized((token) => listAllDepartments(token)),
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["admin-departments"] });

  const create = useMutation({
    mutationFn: (name: string) => authorized((token) => createDepartment(token, name)),
    onSuccess: (department) => {
      setNewName("");
      void refresh();
      showToast({ type: "success", message: `Đã thêm ${department.name}.` });
    },
    onError: (err) => setError(describeAdminError(err)),
  });
  const rename = useMutation({
    mutationFn: ({ id, name }: { id: number; name: string }) =>
      authorized((token) => renameDepartment(token, id, name)),
    onSuccess: (department) => {
      setEditing(null);
      void refresh();
      showToast({ type: "success", message: `Đã đổi tên thành ${department.name}.` });
    },
    onError: (err) => setError(describeAdminError(err)),
  });

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-extrabold text-slate-900 flex items-center gap-2">
          <Building2 className="w-5 h-5 text-indigo-600" />
          Phòng ban
        </h2>
        <p className="text-xs text-slate-500 mt-1">
          Thêm hoặc đổi tên phòng ban. Không xóa phòng ban vì tin tuyển dụng, tài khoản và đợt thử
          việc đang tham chiếu tới.
        </p>
      </div>

      <Card className="p-4">
        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            setError(null);
            if (newName.trim()) create.mutate(newName.trim());
          }}
        >
          <div className="flex-1 min-w-[240px]">
            <Input
              label="Tên phòng ban mới"
              name="department-name"
              value={newName}
              maxLength={150}
              onChange={(event) => setNewName(event.target.value)}
            />
          </div>
          <Button type="submit" size="sm" isLoading={create.isPending} disabled={!newName.trim()}>
            Thêm
          </Button>
        </form>
        {error && (
          <p role="alert" className="mt-3 text-sm text-rose-600">
            {error}
          </p>
        )}
      </Card>

      <Card className="p-0 overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs text-slate-500">
            <tr>
              <th className="px-4 py-3">Tên phòng ban</th>
              <th className="px-4 py-3">Trạng thái</th>
              <th className="px-4 py-3 text-right">Thao tác</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {departments.isLoading && (
              <tr>
                <td colSpan={3} className="px-4 py-6 text-center text-slate-500">
                  Đang tải…
                </td>
              </tr>
            )}
            {departments.isError && (
              <tr>
                <td colSpan={3} role="alert" className="px-4 py-6 text-center text-rose-600">
                  {describeAdminError(departments.error)}
                </td>
              </tr>
            )}
            {(departments.data ?? []).map((department: ManagedDepartment) => (
              <tr key={department.id} data-testid={`department-row-${department.id}`}>
                <td className="px-4 py-3">
                  {editing?.id === department.id ? (
                    <Input
                      label="Tên mới"
                      name={`rename-${department.id}`}
                      value={editing.name}
                      maxLength={150}
                      onChange={(event) => setEditing({ id: department.id, name: event.target.value })}
                    />
                  ) : (
                    <span className="font-semibold text-slate-900">{department.name}</span>
                  )}
                </td>
                <td className="px-4 py-3">
                  <Badge variant={department.isActive ? "success" : "neutral"}>
                    {department.isActive ? "Đang hoạt động" : "Ngừng hoạt động"}
                  </Badge>
                </td>
                <td className="px-4 py-3">
                  <div className="flex justify-end gap-2">
                    {editing?.id === department.id ? (
                      <>
                        <Button size="sm" variant="outline" onClick={() => setEditing(null)}>
                          Hủy
                        </Button>
                        <Button
                          size="sm"
                          isLoading={rename.isPending}
                          disabled={!editing.name.trim()}
                          onClick={() => {
                            setError(null);
                            rename.mutate({ id: department.id, name: editing.name.trim() });
                          }}
                        >
                          Lưu
                        </Button>
                      </>
                    ) : (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => setEditing({ id: department.id, name: department.name })}
                      >
                        Đổi tên
                      </Button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
