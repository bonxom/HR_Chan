import { apiRequest } from '@/shared/services/client';
import type { JobMatchInput, JobMatchJson, JobMatchResult } from './types';

// Gợi ý việc làm cho CV vừa tải lên (UC2.03); capability nằm trong body, không trên URL.
export async function findJobMatches(input: JobMatchInput): Promise<JobMatchResult> {
  const needs = input.needs.trim();
  const data = await apiRequest<JobMatchJson>('/api/v1/public/job-matches', {
    method: 'POST',
    body: {
      submission_id: input.submissionId,
      submission_token: input.submissionToken,
      ...(needs ? { needs } : {}),
    },
  });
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
