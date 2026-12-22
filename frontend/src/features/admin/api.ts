import { ApiError, apiBlob, apiRequest, type BlobResult } from "@/shared/services/client";
import { mapAccount, type AccountDeliveryJson, type AccountReadJson } from "@/features/auth/types";
import type {
  AccountChanges,
  AccountDeliveryResult,
  AccountListFilters,
  AccountUpdateResult,
  AccountPage,
  AccountPageJson,
  AuditEventJson,
  AuditEventPage,
  AuditEventPageJson,
  AuditExportFormat,
  AuditFilters,
  CreateAccountInput,
  Department,
  EmailTemplate,
  Holiday,
  HolidayCreated,
  ManagedDepartment,
  PendingTrainee,
  PendingTraineeJson,
  ProbationAccount,
  ProbationAccountJson,
  SettingChange,
  SettingItem,
  TemplateContent,
  TemplatePreview,
  TraineeNextRole,
} from "./types";

export function describeAdminError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 429) return "Thao tác quá nhanh. Vui lòng thử lại sau ít phút.";
    if (error.status === 409 || error.status === 400 || error.status === 422) return error.message;
    if (error.status === 404) return "Không tìm thấy tài khoản.";
    if (error.status === 403) return "Bạn không có quyền thực hiện thao tác này.";
  }
  return "Không thể hoàn tất thao tác. Vui lòng thử lại.";
}

function queryString(values: Record<string, string | number | null | undefined>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  }
  const serialized = params.toString();
  return serialized ? `?${serialized}` : "";
}

export async function listAccounts(
  accessToken: string,
  filters: AccountListFilters = {},
): Promise<AccountPage> {
  const query = queryString({
    status: filters.status,
    account_type: filters.accountType,
    cursor: filters.cursor,
    limit: filters.limit,
  });
  const data = await apiRequest<AccountPageJson>(`/api/v1/accounts${query}`, { accessToken });
  return {
    items: data.items.map((item: AccountReadJson) => mapAccount(item)),
    nextCursor: data.next_cursor,
  };
}

function toDelivery(data: AccountDeliveryJson): AccountDeliveryResult {
  return { account: mapAccount(data.account), emailDelivery: data.email_delivery };
}

export async function createAccount(
  accessToken: string,
  input: CreateAccountInput,
): Promise<AccountDeliveryResult> {
  const data = await apiRequest<AccountDeliveryJson>("/api/v1/accounts", {
    method: "POST",
    accessToken,
    body: {
      full_name: input.fullName,
      email: input.email,
      account_type: input.accountType,
      roles: input.roles,
      ...(input.departmentId ? { department_id: input.departmentId } : {}),
    },
  });
  return toDelivery(data);
}

export async function replaceRoles(
  accessToken: string,
  accountId: string,
  roles: string[],
) {
  const data = await apiRequest<AccountReadJson>(`/api/v1/accounts/${accountId}/roles`, {
    method: "PUT",
    accessToken,
    body: { roles },
  });
  return mapAccount(data);
}

export async function lockAccount(accessToken: string, accountId: string, reason: string) {
  const data = await apiRequest<AccountReadJson>(`/api/v1/accounts/${accountId}/lock`, {
    method: "POST",
    accessToken,
    body: { reason },
  });
  return mapAccount(data);
}

export async function unlockAccount(
  accessToken: string,
  accountId: string,
): Promise<AccountDeliveryResult> {
  const data = await apiRequest<AccountDeliveryJson>(`/api/v1/accounts/${accountId}/unlock`, {
    method: "POST",
    accessToken,
  });
  return toDelivery(data);
}

export async function disableAccount(
  accessToken: string,
  accountId: string,
  reason: string,
) {
  const data = await apiRequest<AccountReadJson>(`/api/v1/accounts/${accountId}/disable`, {
    method: "POST",
    accessToken,
    body: { reason },
  });
  return mapAccount(data);
}

export async function resendInvitation(
  accessToken: string,
  accountId: string,
): Promise<AccountDeliveryResult> {
  const data = await apiRequest<AccountDeliveryJson>(
    `/api/v1/accounts/${accountId}/invitation`,
    { method: "POST", accessToken },
  );
  return toDelivery(data);
}

export async function listAuditEvents(
  accessToken: string,
  filters: AuditFilters = {},
): Promise<AuditEventPage> {
  const query = queryString({
    action: filters.action,
    actor_id: filters.actorId,
    target_type: filters.targetType,
    target_id: filters.targetId,
    from: filters.from,
    to: filters.to,
    cursor: filters.cursor,
    limit: filters.limit,
  });
  const data = await apiRequest<AuditEventPageJson>(`/api/v1/audit-events${query}`, {
    accessToken,
  });
  return {
    items: data.items.map((item: AuditEventJson) => ({
      id: item.id,
      actorId: item.actor_id,
      action: item.action,
      outcome: item.outcome,
      timestamp: item.timestamp,
      targetType: item.target_type,
      targetId: item.target_id,
      metadata: item.metadata,
    })),
    nextCursor: data.next_cursor,
  };
}

export async function listDepartments(accessToken: string): Promise<Department[]> {
  const data = await apiRequest<{ items: Department[] }>("/api/v1/admin/departments", { accessToken });
  return data.items;
}

export async function listPendingTrainees(accessToken: string): Promise<PendingTrainee[]> {
  const data = await apiRequest<{ items: PendingTraineeJson[] }>("/api/v1/admin/trainee-provisioning", {
    accessToken,
  });
  return data.items.map((item) => ({
    applicationId: item.application_id,
    version: item.version,
    candidateName: item.candidate_name,
    jobTitle: item.job_title,
    department: item.department,
    startDate: item.start_date,
    durationDays: item.duration_days,
    managerName: item.manager_name,
  }));
}

export async function provisionTrainee(
  accessToken: string,
  applicationId: number,
  input: { companyEmail: string; version: number },
): Promise<void> {
  await apiRequest<unknown>(`/api/v1/admin/trainee-provisioning/${applicationId}`, {
    method: "POST",
    accessToken,
    body: { company_email: input.companyEmail.trim(), version: input.version },
  });
}

export async function listProbationAccounts(accessToken: string): Promise<ProbationAccount[]> {
  const data = await apiRequest<{ items: ProbationAccountJson[] }>("/api/v1/admin/probation-accounts", {
    accessToken,
  });
  return data.items.map((item) => ({
    accountId: item.account_id,
    fullName: item.full_name,
    email: item.email,
    jobTitle: item.job_title,
    departmentName: item.department_name,
    endDate: item.end_date,
    concludedAt: item.concluded_at,
  }));
}

export async function assignTraineeRoles(
  accessToken: string,
  accountId: string,
  roles: TraineeNextRole[],
): Promise<void> {
  await apiRequest<unknown>(`/api/v1/admin/probation-accounts/${accountId}/roles`, {
    method: "POST",
    accessToken,
    body: { roles },
  });
}

export async function lockCompletedTrainee(accessToken: string, accountId: string): Promise<void> {
  await apiRequest<unknown>(`/api/v1/admin/probation-accounts/${accountId}/lock`, {
    method: "POST",
    accessToken,
  });
}

export async function updateAccount(
  accessToken: string,
  accountId: string,
  changes: AccountChanges,
  expectedUpdatedAt: string,
): Promise<AccountUpdateResult> {
  const body: Record<string, unknown> = {};
  if (changes.fullName !== undefined) body.full_name = changes.fullName;
  if (changes.email !== undefined) body.email = changes.email;
  if (changes.departmentId !== undefined) body.department_id = changes.departmentId;
  body.expected_updated_at = expectedUpdatedAt;
  const data = await apiRequest<{
    account: AccountReadJson;
    email_delivery: AccountDeliveryResult["emailDelivery"] | null;
  }>(`/api/v1/accounts/${accountId}`, { method: "PATCH", accessToken, body });
  return { account: mapAccount(data.account), emailDelivery: data.email_delivery };
}

interface ManagedDepartmentJson {
  id: number;
  name: string;
  is_active: boolean;
}

const toManaged = (item: ManagedDepartmentJson): ManagedDepartment => ({
  id: item.id,
  name: item.name,
  isActive: item.is_active,
});

export async function listAllDepartments(accessToken: string): Promise<ManagedDepartment[]> {
  const data = await apiRequest<{ items: ManagedDepartmentJson[] }>(
    "/api/v1/admin/departments?include_inactive=true",
    { accessToken },
  );
  return data.items.map(toManaged);
}

export async function createDepartment(accessToken: string, name: string): Promise<ManagedDepartment> {
  const data = await apiRequest<ManagedDepartmentJson>("/api/v1/admin/departments", {
    method: "POST",
    accessToken,
    body: { name },
  });
  return toManaged(data);
}

export async function renameDepartment(
  accessToken: string,
  departmentId: number,
  name: string,
): Promise<ManagedDepartment> {
  const data = await apiRequest<ManagedDepartmentJson>(`/api/v1/admin/departments/${departmentId}`, {
    method: "PATCH",
    accessToken,
    body: { name },
  });
  return toManaged(data);
}

export async function exportAuditEvents(
  accessToken: string,
  format: AuditExportFormat,
  filters: AuditFilters = {},
): Promise<BlobResult> {
  const query = queryString({
    format,
    action: filters.action,
    actor_id: filters.actorId,
    target_type: filters.targetType,
    target_id: filters.targetId,
    from: filters.from,
    to: filters.to,
  });
  return apiBlob(`/api/v1/audit-events/export${query}`, { accessToken });
}

/** Trang cấu hình: 404 và 503 đã có thông điệp riêng từ server nên hiện nguyên văn. */
export function describeSettingsError(error: unknown): string {
  if (error instanceof ApiError && (error.status === 404 || error.status === 503)) return error.message;
  return describeAdminError(error);
}

interface SettingItemJson extends Omit<SettingItem, "updatedAt" | "updatedBy"> {
  updated_at: string;
  updated_by: string | null;
}

const toSetting = ({ updated_at, updated_by, ...item }: SettingItemJson): SettingItem => ({
  ...item,
  updatedAt: updated_at,
  updatedBy: updated_by,
});

export async function listSettings(accessToken: string): Promise<SettingItem[]> {
  const data = await apiRequest<{ items: SettingItemJson[] }>("/api/v1/admin/settings", { accessToken });
  return data.items.map(toSetting);
}

export async function updateSettings(
  accessToken: string,
  changes: SettingChange[],
): Promise<SettingItem[]> {
  const data = await apiRequest<{ items: SettingItemJson[] }>("/api/v1/admin/settings", {
    method: "PATCH",
    accessToken,
    body: {
      changes: changes.map((change) => ({
        key: change.key,
        value: change.value,
        expected_updated_at: change.expectedUpdatedAt,
      })),
    },
  });
  return data.items.map(toSetting);
}

export async function listHolidays(accessToken: string, year: number): Promise<Holiday[]> {
  const data = await apiRequest<{ items: Holiday[] }>(`/api/v1/admin/holidays?year=${year}`, {
    accessToken,
  });
  return data.items;
}

export async function createHoliday(accessToken: string, holiday: Holiday): Promise<HolidayCreated> {
  const data = await apiRequest<
    Holiday & { affected_interviews: { count: number; start_times: string[] } }
  >("/api/v1/admin/holidays", { method: "POST", accessToken, body: holiday });
  return {
    date: data.date,
    name: data.name,
    affectedCount: data.affected_interviews.count,
    affectedStartTimes: data.affected_interviews.start_times,
  };
}

export async function deleteHoliday(accessToken: string, date: string): Promise<void> {
  await apiRequest<void>(`/api/v1/admin/holidays/${date}`, { method: "DELETE", accessToken });
}

interface EmailTemplateJson {
  code: string;
  subject: string;
  body: string;
  variables: string[];
  secret_variables: string[];
  is_default: boolean;
  updated_at: string;
  updated_by: string | null;
}

const toTemplate = (item: EmailTemplateJson): EmailTemplate => ({
  code: item.code,
  subject: item.subject,
  body: item.body,
  variables: item.variables,
  secretVariables: item.secret_variables,
  isDefault: item.is_default,
  updatedAt: item.updated_at,
  updatedBy: item.updated_by,
});

const templatePath = (code: string) => `/api/v1/admin/email-templates/${code}`;

export async function listEmailTemplates(accessToken: string): Promise<EmailTemplate[]> {
  const data = await apiRequest<{ items: EmailTemplateJson[] }>("/api/v1/admin/email-templates", {
    accessToken,
  });
  return data.items.map(toTemplate);
}

export async function updateEmailTemplate(
  accessToken: string,
  code: string,
  content: TemplateContent,
  expectedUpdatedAt: string,
): Promise<EmailTemplate> {
  const data = await apiRequest<EmailTemplateJson>(templatePath(code), {
    method: "PATCH",
    accessToken,
    body: { ...content, expected_updated_at: expectedUpdatedAt },
  });
  return toTemplate(data);
}

export async function resetEmailTemplate(
  accessToken: string,
  code: string,
  expectedUpdatedAt: string,
): Promise<EmailTemplate> {
  const data = await apiRequest<EmailTemplateJson>(`${templatePath(code)}/reset`, {
    method: "POST",
    accessToken,
    body: { expected_updated_at: expectedUpdatedAt },
  });
  return toTemplate(data);
}

export async function previewEmailTemplate(
  accessToken: string,
  code: string,
  content: TemplateContent,
): Promise<TemplatePreview> {
  const data = await apiRequest<{ subject: string; html_body: string }>(`${templatePath(code)}/preview`, {
    method: "POST",
    accessToken,
    body: content,
  });
  return { subject: data.subject, htmlBody: data.html_body };
}

export async function sendTestEmail(
  accessToken: string,
  code: string,
  content: TemplateContent,
): Promise<void> {
  await apiRequest(`${templatePath(code)}/test`, { method: "POST", accessToken, body: content });
}
