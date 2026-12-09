import { ApiError } from '@/shared/services/client';

export function describeAiUsageError(error: unknown): string | null {
  if (!(error instanceof ApiError)) return null;
  if (error.code === 'ai_budget_exceeded') return 'Ngân sách AI hiện không đủ cho yêu cầu này. Vui lòng liên hệ quản trị viên hoặc thử lại sau.';
  if (error.code === 'ai_budget_unverifiable') return 'Chức năng AI chưa sẵn sàng. Vui lòng liên hệ quản trị viên.';
  if (error.code === 'ai_accounting_unavailable') return 'Chức năng AI tạm thời chưa sẵn sàng. Vui lòng thử lại sau.';
  return null;
}
