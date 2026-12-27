import { useMemo, useState } from "react";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { UserPlus } from "lucide-react";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { showToast } from "@/shared/components/ui/Toast";
import { isDevBuild } from "@/configs/env";
import { useAuth } from "@/features/auth/AuthProvider";
import type { AuthAccount, EmployeeRole } from "@/features/auth/types";
import {
  createAccount, listDepartments, describeAdminError, disableAccount, listAccounts,
  lockAccount, replaceRoles, resendInvitation, unlockAccount,
} from "./api";
import type { AccountListFilters, CreateAccountInput } from "./types";
import { STATUS_LABELS, UserTable } from "./UserTable";
import { UserModals, applyRoleSelection } from "./UserModals";

export { applyRoleSelection };

// Development only: the local mailbox keeps the reset link easy to find.
const MAILBOX_HINT = isDevBuild ? " (dev: mở Mailpit http://127.0.0.1:8025 để lấy liên kết)" : "";
const emptyForm: CreateAccountInput = { fullName: "", email: "", accountType: "EMPLOYEE", roles: ["HR"], departmentId: null };
const FILTERS: { key: "status" | "accountType"; label: string; options: [string, string][] }[] = [
  { key: "status", label: "Trạng thái", options: Object.entries(STATUS_LABELS) },
  { key: "accountType", label: "Loại tài khoản", options: [["EMPLOYEE", "Nhân viên"], ["ADMIN", "Quản trị"]] },
];
const QUEUED = "queued";

export function UserManagement() {
  const { account: currentAccount, authorized } = useAuth();
  const queryClient = useQueryClient();
  const [filters, setFilters] = useState<AccountListFilters>({});
  const [createOpen, setCreateOpen] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [deliveryWarning, setDeliveryWarning] = useState<string | null>(null);
  const [roleTarget, setRoleTarget] = useState<AuthAccount | null>(null);
  const [editTarget, setEditTarget] = useState<AuthAccount | null>(null);
  const [reasonAction, setReasonAction] = useState<{ account: AuthAccount; kind: "lock" | "disable" } | null>(null);
  const [reason, setReason] = useState("");
  const [form, setForm] = useState<CreateAccountInput>(emptyForm);
  const [roleDraft, setRoleDraft] = useState<EmployeeRole[]>([]);

  const departmentsQuery = useQuery({
    queryKey: ["admin-departments"],
    queryFn: () => authorized((token) => listDepartments(token)),
    enabled: createOpen,
    staleTime: 60_000,
  });

  const accountsQuery = useInfiniteQuery({
    queryKey: ["accounts", filters.status ?? null, filters.accountType ?? null],
    queryFn: ({ pageParam }) =>
      authorized((token) =>
        listAccounts(token, { status: filters.status, accountType: filters.accountType, cursor: pageParam ?? undefined }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.nextCursor,
  });

  const accounts = useMemo(() => accountsQuery.data?.pages.flatMap((page) => page.items) ?? [], [accountsQuery.data]);
  const refreshAccounts = () => queryClient.invalidateQueries({ queryKey: ["accounts"] });
  const failForm = (error: unknown) => setFormError(describeAdminError(error));
  const failToast = (error: unknown) => showToast({ type: "error", message: describeAdminError(error) });
  const resetReason = () => { setReasonAction(null); setReason(""); };
  const notify = (message: string) => showToast({ type: "success", message });
  const warnOnFail = (failed: string | null) => setDeliveryWarning(failed);

  const createMutation = useMutation({
    mutationFn: (input: CreateAccountInput) => authorized((token) => createAccount(token, input)),
    onSuccess: (result) => {
      setCreateOpen(false);
      warnOnFail(result.emailDelivery === "failed"
        ? `Đã tạo tài khoản ${result.account.email} nhưng email lời mời chưa gửi được. Hãy dùng "Gửi lại lời mời" cho tài khoản đang chờ thiết lập.`
        : null);
      setForm(emptyForm);
      void refreshAccounts();
      notify(result.emailDelivery === QUEUED
        ? "Đã tạo tài khoản. Email lời mời đang chờ gửi và sẽ được gửi trong ít phút."
        : "Đã tạo tài khoản và gửi lời mời thiết lập mật khẩu.");
    },
    onError: failForm,
  });

  const rolesMutation = useMutation({
    mutationFn: ({ id, roles }: { id: string; roles: EmployeeRole[] }) => authorized((token) => replaceRoles(token, id, roles)),
    onSuccess: () => { setRoleTarget(null); void refreshAccounts(); notify("Đã cập nhật vai trò nghiệp vụ."); },
    onError: failForm,
  });

  const lockMutation = useMutation({
    mutationFn: ({ id, value }: { id: string; value: string }) => authorized((token) => lockAccount(token, id, value)),
    onSuccess: () => { resetReason(); void refreshAccounts(); notify("Đã khóa tài khoản và thu hồi các phiên đăng nhập."); },
    onError: failForm,
  });

  const unlockMutation = useMutation({
    mutationFn: (id: string) => authorized((token) => unlockAccount(token, id)),
    onSuccess: (result) => {
      warnOnFail(result.emailDelivery === "failed"
        ? "Đã mở khóa nhưng email đặt lại mật khẩu chưa gửi được. Hãy thử lại sau ít phút."
        : null);
      void refreshAccounts();
      notify(result.emailDelivery === QUEUED
        ? "Đã mở khóa tài khoản. Email đặt lại mật khẩu đang chờ gửi."
        : "Đã mở khóa tài khoản.");
    },
    onError: failToast,
  });

  const disableMutation = useMutation({
    mutationFn: ({ id, value }: { id: string; value: string }) => authorized((token) => disableAccount(token, id, value)),
    onSuccess: () => { resetReason(); void refreshAccounts(); notify("Đã vô hiệu hóa tài khoản."); },
    onError: failForm,
  });

  const resendMutation = useMutation({
    mutationFn: (id: string) => authorized((token) => resendInvitation(token, id)),
    onSuccess: (result) => {
      warnOnFail(result.emailDelivery === "failed" ? "Email vẫn chưa gửi được. Vui lòng thử lại sau." : null);
      notify(result.emailDelivery === QUEUED
        ? "Email đang chờ gửi và sẽ được gửi trong ít phút."
        : "Đã gửi lại email.");
    },
    onError: failToast,
  });

  const notice = resendMutation.isSuccess
    ? `Đã gửi email đặt lại mật khẩu.${MAILBOX_HINT}`
    : unlockMutation.isSuccess
      ? `Đã mở khóa; người dùng phải đặt lại mật khẩu.${MAILBOX_HINT}`
      : null;

  const dismissNotice = () => { resendMutation.reset(); unlockMutation.reset(); };
  const openCreate = () => { setFormError(null); setCreateOpen(true); };

  const submitCreate = () => {
    setFormError(null);
    const roles = form.accountType === "ADMIN" ? [] : form.roles;
    if (!form.fullName.trim() || !form.email.trim()) return setFormError("Vui lòng nhập họ tên và email.");
    if (form.accountType === "EMPLOYEE" && roles.length === 0) {
      return setFormError("Nhân viên cần ít nhất một vai trò nghiệp vụ.");
    }
    createMutation.mutate({ ...form, roles, departmentId: form.accountType === "ADMIN" ? null : form.departmentId });
  };

  const submitReason = () => {
    if (!reasonAction) return;
    if (!reason.trim()) return setFormError("Bắt buộc nhập lý do.");
    const value = reason.trim();
    if (reasonAction.kind === "lock") lockMutation.mutate({ id: reasonAction.account.id, value });
    else disableMutation.mutate({ id: reasonAction.account.id, value });
  };

  const openEditRoles = (account: AuthAccount) => { setFormError(null); setRoleDraft(account.roles); setRoleTarget(account); };
  const openReason = (account: AuthAccount, kind: "lock" | "disable") => {
    setFormError(null); setReason(""); setReasonAction({ account, kind });
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-extrabold text-slate-900">Quản lý Tài khoản &amp; Phân quyền</h2>
          <p className="text-xs text-slate-500 mt-1">Tạo tài khoản, thay thế vai trò, khóa/mở khóa và vô hiệu hóa tài khoản nội bộ.</p>
        </div>
        <Button onClick={openCreate} leftIcon={<UserPlus className="w-4 h-4" />}>Thêm tài khoản mới</Button>
      </div>

      {notice && (
        <div role="status" className="flex items-start justify-between gap-3 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-900">
          <span>{notice}</span>
          <button type="button" className="text-xs font-semibold text-sky-700 hover:underline" onClick={dismissNotice}>Đóng</button>
        </div>
      )}

      {deliveryWarning && (
        <div role="alert" className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">{deliveryWarning}</div>
      )}

      <Card className="p-4">
        <div className="flex flex-wrap items-center gap-3 text-xs">
          {FILTERS.map(({ key, label, options }) => (
            <label key={key} className="flex items-center gap-2 text-slate-600">
              {label}
              <select
                aria-label={`Lọc theo ${label.toLowerCase()}`}
                className="bg-white border border-slate-300 rounded-lg px-2 py-1.5"
                value={filters[key] ?? ""}
                onChange={(event) => setFilters((current) => ({ ...current, [key]: event.target.value || undefined }))}
              >
                <option value="">Tất cả</option>
                {options.map(([value, optionLabel]) => <option key={value} value={value}>{optionLabel}</option>)}
              </select>
            </label>
          ))}
        </div>
      </Card>

      <UserTable
        accounts={accounts}
        currentAccountId={currentAccount?.id}
        isLoading={accountsQuery.isLoading}
        isError={accountsQuery.isError}
        error={accountsQuery.error}
        hasNextPage={accountsQuery.hasNextPage}
        isFetchingNextPage={accountsQuery.isFetchingNextPage}
        onFetchNextPage={() => void accountsQuery.fetchNextPage()}
        onEdit={setEditTarget}
        onEditRoles={openEditRoles}
        onResend={(account) => resendMutation.mutate(account.id)}
        onUnlock={(account) => unlockMutation.mutate(account.id)}
        onLock={(account) => openReason(account, "lock")}
        onDisable={(account) => openReason(account, "disable")}
      />

      <UserModals
        editTarget={editTarget}
        onCloseEdit={() => setEditTarget(null)}
        onEditSaved={() => { setEditTarget(null); void refreshAccounts(); }}
        createOpen={createOpen}
        onCloseCreate={() => setCreateOpen(false)}
        form={form}
        setForm={setForm}
        departmentsQuery={departmentsQuery}
        formError={formError}
        setFormError={setFormError}
        createPending={createMutation.isPending}
        submitCreate={submitCreate}
        roleTarget={roleTarget}
        roleDraft={roleDraft}
        setRoleDraft={setRoleDraft}
        rolesPending={rolesMutation.isPending}
        onConfirmRoles={() => roleTarget && rolesMutation.mutate({ id: roleTarget.id, roles: roleDraft })}
        onCloseRole={() => setRoleTarget(null)}
        reasonAction={reasonAction}
        onCloseReason={() => setReasonAction(null)}
        reason={reason}
        setReason={setReason}
        reasonPending={lockMutation.isPending || disableMutation.isPending}
        submitReason={submitReason}
      />
    </div>
  );
}
