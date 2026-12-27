import type { Dispatch, SetStateAction } from "react";
import type { UseQueryResult } from "@tanstack/react-query";
import { Button } from "@/shared/components/ui/Button";
import { Input } from "@/shared/components/ui/Input";
import { Modal } from "@/shared/components/ui/Modal";
import type { AccountType, AuthAccount, EmployeeRole } from "@/features/auth/types";
import { EditAccountModal } from "./EditAccountModal";
import type { CreateAccountInput, Department } from "./types";

type Setter<T> = Dispatch<SetStateAction<T>>;

// Vai trò Nhân viên thử việc chỉ cấp qua Cấp tài khoản thử việc, nên không có ở đây.
export const EMPLOYEE_ROLES: EmployeeRole[] = ["HR", "INTERVIEWER", "DEPT_MANAGER"];

export const ROLE_LABELS: Record<EmployeeRole, string> = {
  HR: "Tuyển dụng (HR)",
  INTERVIEWER: "Người phỏng vấn",
  DEPT_MANAGER: "Quản lý bộ phận",
  PROBATION: "Thử việc",
};

export function applyRoleSelection(
  current: EmployeeRole[],
  role: EmployeeRole,
  checked: boolean,
): EmployeeRole[] {
  if (!checked) return current.filter((item) => item !== role);
  if (role === "PROBATION") return ["PROBATION"];
  const withoutProbation = current.filter((item) => item !== "PROBATION");
  return withoutProbation.includes(role) ? withoutProbation : [...withoutProbation, role];
}

function RoleCheckboxes({
  value,
  onChange,
  namePrefix,
}: {
  value: EmployeeRole[];
  onChange: (roles: EmployeeRole[]) => void;
  namePrefix: string;
}) {
  return (
    <fieldset className="space-y-2">
      <legend className="text-xs font-semibold text-slate-600">
        Vai trò nghiệp vụ
      </legend>
      {EMPLOYEE_ROLES.map((role) => (
        <label key={role} className="flex items-center gap-2 text-sm text-slate-700">
          <input
            type="checkbox"
            name={`${namePrefix}-${role}`}
            checked={value.includes(role)}
            onChange={(event) => onChange(applyRoleSelection(value, role, event.target.checked))}
          />
          {ROLE_LABELS[role]}
        </label>
      ))}
      <p className="text-xs text-slate-500">
        Nhân viên cần ít nhất một vai trò. Vai trò Thử việc chỉ cấp qua Cấp tài khoản thử việc.
      </p>
    </fieldset>
  );
}

export interface UserModalsProps {
  editTarget: AuthAccount | null;
  onCloseEdit: () => void;
  onEditSaved: () => void;
  createOpen: boolean;
  onCloseCreate: () => void;
  form: CreateAccountInput;
  setForm: Setter<CreateAccountInput>;
  departmentsQuery: UseQueryResult<Department[]>;
  formError: string | null;
  setFormError: (error: string | null) => void;
  createPending: boolean;
  submitCreate: () => void;
  roleTarget: AuthAccount | null;
  roleDraft: EmployeeRole[];
  setRoleDraft: Setter<EmployeeRole[]>;
  rolesPending: boolean;
  onConfirmRoles: () => void;
  onCloseRole: () => void;
  reasonAction: { account: AuthAccount; kind: "lock" | "disable" } | null;
  onCloseReason: () => void;
  reason: string;
  setReason: Setter<string>;
  reasonPending: boolean;
  submitReason: () => void;
}

export function UserModals(props: UserModalsProps) {
  const {
    editTarget,
    onCloseEdit,
    onEditSaved,
    createOpen,
    onCloseCreate,
    form,
    setForm,
    departmentsQuery,
    formError,
    setFormError,
    createPending,
    submitCreate,
    roleTarget,
    roleDraft,
    setRoleDraft,
    rolesPending,
    onConfirmRoles,
    onCloseRole,
    reasonAction,
    onCloseReason,
    reason,
    setReason,
    reasonPending,
    submitReason,
  } = props;

  return (
    <>
      {editTarget && (
        <EditAccountModal
          account={editTarget}
          onClose={onCloseEdit}
          onSaved={onEditSaved}
        />
      )}

      <Modal isOpen={createOpen} onClose={onCloseCreate} title="Tạo tài khoản mới">
        <div className="space-y-4 p-6">
          <Input
            label="Họ và tên"
            name="full-name"
            value={form.fullName}
            onChange={(event) => setForm((current) => ({ ...current, fullName: event.target.value }))}
          />
          <Input
            label="Email công ty"
            name="email"
            type="email"
            value={form.email}
            onChange={(event) => setForm((current) => ({ ...current, email: event.target.value }))}
            helperText="Chỉ chấp nhận email trên tên miền sis.hust.edu.vn."
          />
          <fieldset className="space-y-2">
            <legend className="text-xs font-semibold text-slate-600">
              Loại tài khoản
            </legend>
            {(["EMPLOYEE", "ADMIN"] as AccountType[]).map((type) => (
              <label key={type} className="flex items-center gap-2 text-sm text-slate-700">
                <input
                  type="radio"
                  name="account-type"
                  value={type}
                  checked={form.accountType === type}
                  onChange={() =>
                    setForm((current) => ({
                      ...current,
                      accountType: type,
                      roles: type === "ADMIN" ? [] : current.roles.length ? current.roles : ["HR"],
                    }))
                  }
                />
                {type === "ADMIN" ? "Quản trị (không có vai trò nghiệp vụ)" : "Nhân viên"}
              </label>
            ))}
          </fieldset>
          {form.accountType === "EMPLOYEE" && (
            <RoleCheckboxes
              value={form.roles}
              onChange={(roles) => setForm((current) => ({ ...current, roles }))}
              namePrefix="create-role"
            />
          )}
          {form.accountType === "EMPLOYEE" && (
            <label className="block space-y-1 text-sm text-slate-700">
              <span className="text-xs font-semibold text-slate-600">Phòng ban</span>
              <select
                aria-label="Phòng ban"
                value={form.departmentId ?? ""}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    departmentId: event.target.value ? Number(event.target.value) : null,
                  }))
                }
                className="w-full rounded-lg border border-slate-300 bg-white p-2"
              >
                <option value="">Không thuộc phòng ban</option>
                {(departmentsQuery.data ?? []).map((department) => (
                  <option key={department.id} value={department.id}>
                    {department.name}
                  </option>
                ))}
              </select>
              <span className="block text-xs text-slate-500">
                Trưởng bộ phận cần có phòng ban để được chọn làm quản lý khi gửi lời mời thử việc.
              </span>
            </label>
          )}
          {formError && (
            <p role="alert" className="text-sm text-rose-600">
              {formError}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={onCloseCreate}>
              Hủy
            </Button>
            <Button isLoading={createPending} onClick={submitCreate}>
              Tạo &amp; gửi lời mời
            </Button>
          </div>
        </div>
      </Modal>

      <Modal
        isOpen={roleTarget !== null}
        onClose={onCloseRole}
        title={`Thay thế vai trò — ${roleTarget?.fullName ?? ""}`}
      >
        <div className="space-y-4 p-6">
          <RoleCheckboxes value={roleDraft} onChange={setRoleDraft} namePrefix="edit-role" />
          {formError && (
            <p role="alert" className="text-sm text-rose-600">
              {formError}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={onCloseRole}>
              Hủy
            </Button>
            <Button
              isLoading={rolesPending}
              onClick={() => {
                if (!roleTarget) return;
                if (roleDraft.length === 0) {
                  setFormError("Nhân viên cần ít nhất một vai trò nghiệp vụ.");
                  return;
                }
                onConfirmRoles();
              }}
            >
              Lưu vai trò
            </Button>
          </div>
        </div>
      </Modal>

      <Modal
        isOpen={reasonAction !== null}
        onClose={onCloseReason}
        title={
          reasonAction?.kind === "lock"
            ? `Khóa tài khoản — ${reasonAction.account.fullName}`
            : `Vô hiệu hóa — ${reasonAction?.account.fullName ?? ""}`
        }
      >
        <div className="space-y-4 p-6">
          <Input
            label="Lý do (bắt buộc)"
            name="reason"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            helperText="Lý do được ghi vào nhật ký kiểm toán."
          />
          {formError && (
            <p role="alert" className="text-sm text-rose-600">
              {formError}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={onCloseReason}>
              Hủy
            </Button>
            <Button
              variant={reasonAction?.kind === "disable" ? "danger" : "primary"}
              isLoading={reasonPending}
              onClick={submitReason}
            >
              Xác nhận
            </Button>
          </div>
        </div>
      </Modal>
    </>
  );
}
