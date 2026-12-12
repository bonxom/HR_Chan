import { apiRequest } from '@/shared/services/client';
import type { JobMatchInput, JobMatchJson, JobMatchResult } from './types';

// Không tự thử lại: mỗi lần gọi dùng một token CAPTCHA và tính vào giới hạn theo IP.
export async function findJobMatches(input: JobMatchInput): Promise<JobMatchResult> {
  const form = new FormData();
  if (input.needs.trim()) form.append('needs', input.needs.trim());
  if (input.file) form.append('file', input.file, input.file.name);
  form.append('captcha_token', input.captchaToken);
  const data = await apiRequest<JobMatchJson>('/api/v1/public/job-matches', { method: 'POST', body: form });
  return {
    status: data.status,
    items: data.items.map((item) => ({
      jobId: item.job_id,
      title: item.title,
      departmentName: item.department_name,
      workMode: item.work_mode,
      location: item.location,
      deadline: item.deadline,
      fitLevel: item.fit_level,
      reasons: item.reasons,
      missingRequirements: item.missing_requirements,
    })),
  };
}
