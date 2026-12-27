import { Lock, MailPlus, Pencil, ShieldBan, Unlock, UserCog } from "lucide-react";
import { Badge } from "@/shared/components/ui/Badge";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import type { AccountStatus, AuthAccount } from "@/features/auth/types";
import { describeAdminError } from "./api";
import { ROLE_LABELS } from "./UserModals";

export const STATUS_LABELS: Record<AccountStatus, string> = {
  PENDING_SETUP: "Chờ thiết lập",
  ACTIVE: "Đang hoạt động",
  LOCKED: "Đã khóa",
  PASSWORD_RESET_REQUIRED: "Cần đặt lại mật khẩu",
  DISABLED: "Đã vô hiệu hóa",
};

export const STATUS_VARIANTS: Record<
  AccountStatus,
  "success" | "warning" | "danger" | "info" | "neutral" | "purple"
> = {
  PENDING_SETUP: "info",
  ACTIVE: "success",
  LOCKED: "warning",
  PASSWORD_RESET_REQUIRED: "purple",
  DISABLED: "neutral",
};

export interface UserTableProps {
  accounts: AuthAccount[];
  currentAccountId: string | null | undefined;
  isLoading: boolean;
  isError: boolean;
  error: unknown;
  hasNextPage: boolean | undefined;
  isFetchingNextPage: boolean;
  onFetchNextPage: () => void;
  onEdit: (account: AuthAccount) => void;
  onEditRoles: (account: AuthAccount) => void;
  onResend: (account: AuthAccount) => void;
  onUnlock: (account: AuthAccount) => void;
  onLock: (account: AuthAccount) => void;
  onDisable: (account: AuthAccount) => void;
}

export function UserTable({
  accounts,
  currentAccountId,
  isLoading,
  isError,
  error,
  hasNextPage,
  isFetchingNextPage,
  onFetchNextPage,
  onEdit,
  onEditRoles,
  onResend,
  onUnlock,
  onLock,
  onDisable,
}: UserTableProps) {
  return (
    <Card className="p-0 overflow-hidden">
      <table className="w-full text-sm">
        <thead className="bg-slate-50 text-left text-xs text-slate-500">
          <tr>
            <th className="px-4 py-3">Tài khoản</th>
            <th className="px-4 py-3">Loại</th>
            <th className="px-4 py-3">Vai trò</th>
            <th className="px-4 py-3">Trạng thái</th>
            <th className="px-4 py-3 text-right">Thao tác</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {isLoading && (
            <tr>
              <td colSpan={5} className="px-4 py-6 text-center text-slate-500">
                Đang tải danh sách tài khoản…
              </td>
            </tr>
          )}
          {isError && (
            <tr>
              <td colSpan={5} className="px-4 py-6 text-center text-rose-600" role="alert">
                {describeAdminError(error)}
              </td>
            </tr>
          )}
          {!isLoading && accounts.length === 0 && (
            <tr>
              <td colSpan={5} className="px-4 py-6 text-center text-slate-500">
                Chưa có tài khoản phù hợp.
              </td>
            </tr>
          )}
          {accounts.map((account) => {
            const isSelf = account.id === currentAccountId;
            const canResend =
              account.status === "PENDING_SETUP" ||
              account.status === "PASSWORD_RESET_REQUIRED";
            return (
              <tr key={account.id} data-testid={`account-row-${account.email}`}>
                <td className="px-4 py-3">
                  <div className="font-semibold text-slate-900">{account.fullName}</div>
                  <div className="text-xs text-slate-500">{account.email}</div>
                </td>
                <td className="px-4 py-3 text-xs text-slate-600">
                  {account.accountType === "ADMIN" ? "Quản trị" : "Nhân viên"}
                </td>
                <td className="px-4 py-3 text-xs text-slate-600">
                  {account.roles.length
                    ? account.roles.map((role) => ROLE_LABELS[role] ?? role).join(", ")
                    : "—"}
                </td>
                <td className="px-4 py-3">
                  <Badge variant={STATUS_VARIANTS[account.status] ?? "neutral"}>
                    {STATUS_LABELS[account.status]}
                  </Badge>
                </td>
                <td className="px-4 py-3">
                  <div className="flex flex-wrap justify-end gap-2">
                    {account.accountType === "EMPLOYEE" && account.status !== "DISABLED" && (
                      <Button
                        size="sm"
                        variant="ghost"
                        leftIcon={<UserCog className="w-3.5 h-3.5" />}
                        onClick={() => onEdit(account)}
                      >
                        Sửa
                      </Button>
                    )}
                    {account.accountType === "EMPLOYEE" && account.status !== "DISABLED" && (
                      <Button
                        size="sm"
                        variant="ghost"
                        leftIcon={<Pencil className="w-3.5 h-3.5" />}
                        onClick={() => onEditRoles(account)}
                      >
                        Vai trò
                      </Button>
                    )}
                    {canResend && (
                      <Button
                        size="sm"
                        variant="ghost"
                        leftIcon={<MailPlus className="w-3.5 h-3.5" />}
                        onClick={() => onResend(account)}
                      >
                        Gửi lại lời mời
                      </Button>
                    )}
                    {account.status === "LOCKED" && (
                      <Button
                        size="sm"
                        variant="outline"
                        leftIcon={<Unlock className="w-3.5 h-3.5" />}
                        onClick={() => onUnlock(account)}
                      >
                        Mở khóa
                      </Button>
                    )}
                    {account.status === "ACTIVE" && (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={isSelf}
                        leftIcon={<Lock className="w-3.5 h-3.5" />}
                        onClick={() => onLock(account)}
                      >
                        Khóa
                      </Button>
                    )}
                    {account.status !== "DISABLED" && (
                      <Button
                        size="sm"
                        variant="danger"
                        disabled={isSelf}
                        leftIcon={<ShieldBan className="w-3.5 h-3.5" />}
                        onClick={() => onDisable(account)}
                      >
                        Vô hiệu hóa
                      </Button>
                    )}
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {hasNextPage && (
        <div className="p-4 border-t border-slate-100 text-center">
          <Button
            variant="outline"
            size="sm"
            isLoading={isFetchingNextPage}
            onClick={() => onFetchNextPage()}
          >
            Tải thêm
          </Button>
        </div>
      )}
    </Card>
  );
}
