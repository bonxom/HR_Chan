import type {
  AccountReadJson,
  AccountStatus,
  AccountType,
  AuthAccount,
  EmployeeRole,
} from "@/features/auth/types";

export interface AccountListFilters {
  status?: AccountStatus;
  accountType?: AccountType;
  cursor?: string | null;
  limit?: number;
}

export interface AccountPage {
  items: AuthAccount[];
  nextCursor: string | null;
}

export interface AccountPageJson {
  items: AccountReadJson[];
  next_cursor: string | null;
}

export interface CreateAccountInput {
  fullName: string;
  email: string;
  accountType: AccountType;
  roles: EmployeeRole[];
  /** Phòng ban của nhân viên (Trưởng bộ phận cần có để được chọn khi gửi lời mời thử việc). */
  departmentId?: number | null;
}

export interface Department {
  id: number;
  name: string;
}

/** Phòng ban kèm trạng thái, cho trang quản lý phòng ban. */
export interface ManagedDepartment extends Department {
  isActive: boolean;
}

/** Chỉ các trường Admin đổi; trường không có thì giữ nguyên. */
export interface AccountChanges {
  fullName?: string;
  email?: string;
  departmentId?: number | null;
}

export interface AccountUpdateResult {
  account: AuthAccount;
  emailDelivery: EmailDelivery | null;
}

export type AuditExportFormat = "xlsx" | "pdf";

/** Hồ sơ đã đồng ý thử việc, chờ Admin cấp tài khoản; không có CV hay điểm. */
export interface PendingTraineeJson {
  application_id: number;
  version: number;
  candidate_name: string;
  job_title: string;
  department: string;
  start_date: string;
  duration_days: number;
  manager_name: string;
}

export interface PendingTrainee {
  applicationId: number;
  version: number;
  candidateName: string;
  jobTitle: string;
  department: string;
  startDate: string;
  durationDays: number;
  managerName: string;
}

// "queued": thư đã vào hàng đợi và worker sẽ gửi sau; chưa phải đã gửi.
export type EmailDelivery = "sent" | "failed" | "queued";

export interface AccountDeliveryResult {
  account: AuthAccount;
  emailDelivery: EmailDelivery;
}

export type AuditOutcome = "SUCCESS" | "FAILURE";

export interface AuditEvent {
  id: string;
  actorId: string | null;
  action: string;
  outcome: AuditOutcome;
  timestamp: string;
  targetType: string | null;
  targetId: string | null;
  metadata: Record<string, unknown>;
}

export interface AuditEventJson {
  id: string;
  actor_id: string | null;
  action: string;
  outcome: AuditOutcome;
  timestamp: string;
  target_type: string | null;
  target_id: string | null;
  metadata: Record<string, unknown>;
}

export interface AuditEventPage {
  items: AuditEvent[];
  nextCursor: string | null;
}

export interface AuditEventPageJson {
  items: AuditEventJson[];
  next_cursor: string | null;
}

export interface AuditFilters {
  action?: string;
  actorId?: string;
  targetType?: string;
  targetId?: string;
  from?: string;
  to?: string;
  cursor?: string | null;
  limit?: number;
}

// Tài khoản thử việc Đạt, "Chờ Admin xử lý" (đợt D2).
export interface ProbationAccountJson {
  account_id: string;
  full_name: string;
  email: string;
  job_title: string;
  department_name: string;
  end_date: string;
  concluded_at: string;
}

export interface ProbationAccount {
  accountId: string;
  fullName: string;
  email: string;
  jobTitle: string;
  departmentName: string;
  endDate: string;
  concludedAt: string;
}

export type TraineeNextRole = "HR" | "INTERVIEWER" | "DEPT_MANAGER";

export interface WorkingHours {
  start: string;
  end: string;
}

export interface SettingItem {
  key: string;
  value: number | WorkingHours;
  default: number | WorkingHours;
  min: number | null;
  max: number | null;
  decimals: number;
  unit: string | null;
  updatedAt: string;
  updatedBy: string | null;
}

export interface SettingChange {
  key: string;
  value: number | WorkingHours;
  expectedUpdatedAt: string;
}

export interface Holiday {
  date: string;
  name: string;
}

export interface HolidayCreated extends Holiday {
  affectedCount: number;
  affectedStartTimes: string[];
}

export interface EmailTemplate {
  code: string;
  subject: string;
  body: string;
  variables: string[];
  secretVariables: string[];
  isDefault: boolean;
  updatedAt: string;
  updatedBy: string | null;
}

export interface TemplateContent {
  subject: string;
  body: string;
}

export interface TemplatePreview {
  subject: string;
  htmlBody: string;
}
