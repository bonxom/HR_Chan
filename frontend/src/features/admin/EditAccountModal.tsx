import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Button } from "@/shared/components/ui/Button";
import { Input } from "@/shared/components/ui/Input";
import { Modal } from "@/shared/components/ui/Modal";
import { showToast } from "@/shared/components/ui/Toast";
import { useAuth } from "@/features/auth/AuthProvider";
import type { AuthAccount } from "@/features/auth/types";
import { describeAdminError, listDepartments, updateAccount } from "./api";
import type { AccountChanges } from "./types";

/** Sửa họ tên, email công ty, phòng ban của tài khoản nhân viên; chỉ gửi trường đã đổi. */
export function EditAccountModal({
  account,
  onClose,
  onSaved,
}: {
  account: AuthAccount;
  onClose: () => void;
  onSaved: () => void;
}) {
  const { authorized } = useAuth();
  const [fullName, setFullName] = useState(account.fullName);
  const [email, setEmail] = useState(account.email);
  const [departmentId, setDepartmentId] = useState<number | null>(account.departmentId ?? null);
  const [error, setError] = useState<string | null>(null);
  const departments = useQuery({
    queryKey: ["admin-departments"],
    queryFn: () => authorized((token) => listDepartments(token)),
    staleTime: 60_000,
  });

  const changes: AccountChanges = {};
  if (fullName.trim() !== account.fullName) changes.fullName = fullName.trim();
  if (email.trim().toLowerCase() !== account.email) changes.email = email.trim();
  if (departmentId !== (account.departmentId ?? null)) changes.departmentId = departmentId;
  const emailChanged = changes.email !== undefined;

  const save = useMutation({
    mutationFn: () =>
      authorized((token) => updateAccount(token, account.id, changes, account.updatedAt ?? "")),
    onSuccess: (result) => {
      onSaved();
      showToast({
        type: "success",
        message:
          result.emailDelivery === "queued"
            ? "Đã cập nhật. Email đặt mật khẩu đang chờ gửi tới địa chỉ mới."
            : "Đã cập nhật thông tin tài khoản.",
      });
    },
    onError: (err) => setError(describeAdminError(err)),
  });

  // Phòng ban đang gắn nhưng đã ngừng hoạt động vẫn hiển thị để không mất giá trị hiện tại.
  const options = departments.data ?? [];
  const keepCurrent =
    account.departmentId != null && !options.some((item) => item.id === account.departmentId);

  return (
    <Modal isOpen onClose={onClose} title={`Sửa thông tin — ${account.fullName}`}>
      <div className="space-y-4 p-6">
        <Input
          label="Họ và tên"
          name="edit-full-name"
          value={fullName}
          onChange={(event) => setFullName(event.target.value)}
        />
        <Input
          label="Email công ty"
          name="edit-email"
          type="email"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        {emailChanged && (
          <p role="alert" className="rounded-lg bg-amber-50 p-3 text-xs text-amber-900">
            Người dùng sẽ bị đăng xuất và phải đặt mật khẩu qua email mới.
          </p>
        )}
        <label className="block space-y-1 text-sm text-slate-700">
          <span className="text-xs font-semibold text-slate-600">Phòng ban</span>
          <select
            aria-label="Phòng ban"
            value={departmentId ?? ""}
            onChange={(event) =>
              setDepartmentId(event.target.value ? Number(event.target.value) : null)
            }
            className="w-full rounded-lg border border-slate-300 bg-white p-2"
          >
            <option value="">Không thuộc phòng ban</option>
            {keepCurrent && (
              <option value={account.departmentId ?? ""}>Phòng ban hiện tại (đã ngừng)</option>
            )}
            {options.map((department) => (
              <option key={department.id} value={department.id}>
                {department.name}
              </option>
            ))}
          </select>
          <span className="block text-xs text-slate-500">
            Không đổi được khi người này còn đợt thử việc chưa kết luận.
          </span>
        </label>
        {error && (
          <p role="alert" className="text-sm text-rose-600">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            Hủy
          </Button>
          <Button
            isLoading={save.isPending}
            disabled={Object.keys(changes).length === 0 || !fullName.trim() || !email.trim()}
            onClick={() => {
              setError(null);
              save.mutate();
            }}
          >
            Lưu thay đổi
          </Button>
        </div>
      </div>
    </Modal>
  );
}
