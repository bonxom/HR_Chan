import { ApiError, apiBlob, apiRequest } from "@/shared/services/client";
import type {
  ConclusionResult,
  PlanDraft,
  PlanDraftJson,
  PlanTaskInput,
  Probation,
  ProbationDetail,
  ProbationDetailJson,
  ProbationJson,
  ProbationTask,
  ReviewResult,
  SubmissionInput,
  TaskInput,
  TaskJson,
} from "./types";

const MANAGER = "/api/v1/manager";
const TRAINEE = "/api/v1/trainee";
export type ProbationRole = "manager" | "trainee";

export function describeProbationError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 413) return "Tệp vượt quá dung lượng tối đa 10 MB.";
    if ([400, 409, 422, 429, 502, 503].includes(error.status)) return error.message;
    if (error.status === 404) return "Không tìm thấy đợt thử việc hoặc task.";
    if (error.status === 403) return "Bạn không có quyền thực hiện thao tác này.";
  }
  return "Không thể hoàn tất thao tác. Vui lòng thử lại.";
}

export function mapTask(data: TaskJson): ProbationTask {
  return {
    id: data.id,
    title: data.title,
    description: data.description,
    dueAt: data.due_at,
    createdAt: data.created_at,
    version: data.version,
    attachments: data.attachments.map((a) => ({
      index: a.index,
      fileName: a.file_name,
      sizeBytes: a.size_bytes,
      mimeType: a.mime_type,
    })),
    submission: data.submission
      ? {
          contentLink: data.submission.content_link,
          fileName: data.submission.file_name,
          sizeBytes: data.submission.size_bytes,
          note: data.submission.note,
          submittedAt: data.submission.submitted_at,
          late: data.submission.late,
          revision: data.submission.revision,
          result: data.submission.result,
          reviewComment: data.submission.review_comment,
          reviewedAt: data.submission.reviewed_at,
        }
      : null,
  };
}

function mapProbation(data: ProbationJson): Probation {
  return {
    id: data.id,
    traineeName: data.trainee_name,
    traineeEmail: data.trainee_email,
    jobTitle: data.job_title,
    departmentName: data.department_name,
    startDate: data.start_date,
    endDate: data.end_date,
    status: data.status,
    concludedAt: data.concluded_at,
    conclusionNote: data.conclusion_note,
    version: data.version,
    summary: {
      total: data.summary.total,
      passed: data.summary.passed,
      failed: data.summary.failed,
      pendingReview: data.summary.pending_review,
      notSubmitted: data.summary.not_submitted,
      overdue: data.summary.overdue,
      late: data.summary.late,
    },
    conclusion: {
      opensOn: data.conclusion.opens_on,
      canConclude: data.conclusion.can_conclude,
      blockedReason: data.conclusion.blocked_reason,
    },
  };
}

function mapDetail(data: ProbationDetailJson): ProbationDetail {
  return { ...mapProbation(data), tasks: data.tasks.map(mapTask) };
}

// ---- manager ----------------------------------------------------------------------------

export async function listManagerProbations(token: string): Promise<Probation[]> {
  const data = await apiRequest<{ items: ProbationJson[] }>(`${MANAGER}/probations`, { accessToken: token });
  return data.items.map(mapProbation);
}

export async function getManagerProbation(token: string, probationId: number): Promise<ProbationDetail> {
  return mapDetail(
    await apiRequest<ProbationDetailJson>(`${MANAGER}/probations/${probationId}`, { accessToken: token }),
  );
}

function taskBody(input: TaskInput) {
  return { title: input.title, description: input.description || null, due_at: input.dueAt };
}

export async function createTask(token: string, probationId: number, input: TaskInput): Promise<ProbationTask> {
  return mapTask(
    await apiRequest<TaskJson>(`${MANAGER}/probations/${probationId}/tasks`, {
      method: "POST",
      accessToken: token,
      body: taskBody(input),
    }),
  );
}

export function mapPlanDraft(data: PlanDraftJson): PlanDraft {
  return {
    probationId: data.probation_id,
    phases: data.phases.map((phase) => ({
      key: phase.key,
      label: phase.label,
      startsOn: phase.starts_on,
      endsOn: phase.ends_on,
      tasks: phase.tasks.map((task) => ({
        title: task.title,
        description: task.description,
        acceptanceCriteria: task.acceptance_criteria,
        focusArea: task.focus_area,
        dueAt: task.due_at,
      })),
    })),
    focusAreas: data.focus_areas,
    focusAvailable: data.focus_available,
    model: data.model,
    generatedAt: data.generated_at,
  };
}

/** Ask the agent for a phased plan; the draft is not stored. */
export async function draftPlan(token: string, probationId: number): Promise<PlanDraft> {
  return mapPlanDraft(
    await apiRequest<PlanDraftJson>(`${MANAGER}/probations/${probationId}/plan-draft`, {
      method: "POST",
      accessToken: token,
    }),
  );
}

/** Assign the approved tasks together: all or none, one email to the trainee. */
export async function assignPlan(token: string, probationId: number, tasks: PlanTaskInput[]): Promise<ProbationTask[]> {
  const data = await apiRequest<{ items: TaskJson[] }>(`${MANAGER}/probations/${probationId}/tasks/batch`, {
    method: "POST",
    accessToken: token,
    body: {
      tasks: tasks.map((task) => ({
        title: task.title,
        description: task.description || null,
        acceptance_criteria: task.acceptanceCriteria,
        due_at: task.dueAt,
      })),
    },
  });
  return data.items.map(mapTask);
}

export async function updateTask(
  token: string,
  taskId: number,
  input: TaskInput,
  version: number,
): Promise<ProbationTask> {
  return mapTask(
    await apiRequest<TaskJson>(`${MANAGER}/probation-tasks/${taskId}`, {
      method: "PATCH",
      accessToken: token,
      body: { ...taskBody(input), version },
    }),
  );
}

export async function deleteTask(token: string, taskId: number, reason: string, version: number): Promise<void> {
  await apiRequest<void>(`${MANAGER}/probation-tasks/${taskId}`, {
    method: "DELETE",
    accessToken: token,
    body: { reason, version },
  });
}

export async function addAttachment(token: string, taskId: number, file: File): Promise<ProbationTask> {
  const form = new FormData();
  form.append("file", file);
  return mapTask(
    await apiRequest<TaskJson>(`${MANAGER}/probation-tasks/${taskId}/attachments`, {
      method: "POST",
      accessToken: token,
      body: form,
    }),
  );
}

export async function removeAttachment(token: string, taskId: number, index: number): Promise<ProbationTask> {
  return mapTask(
    await apiRequest<TaskJson>(`${MANAGER}/probation-tasks/${taskId}/attachments/${index}`, {
      method: "DELETE",
      accessToken: token,
    }),
  );
}

export async function reviewSubmission(
  token: string,
  taskId: number,
  input: { result: ReviewResult; comment: string; revision: number },
): Promise<ProbationTask> {
  return mapTask(
    await apiRequest<TaskJson>(`${MANAGER}/probation-tasks/${taskId}/review`, {
      method: "POST",
      accessToken: token,
      body: { result: input.result, comment: input.comment || null, revision: input.revision },
    }),
  );
}

export async function concludeProbation(
  token: string,
  probationId: number,
  input: { result: ConclusionResult; note: string; version: number },
): Promise<ProbationDetail> {
  return mapDetail(
    await apiRequest<ProbationDetailJson>(`${MANAGER}/probations/${probationId}/conclusion`, {
      method: "POST",
      accessToken: token,
      body: input,
    }),
  );
}

// ---- trainee ----------------------------------------------------------------------------

export async function getTraineeProbation(token: string): Promise<ProbationDetail> {
  return mapDetail(await apiRequest<ProbationDetailJson>(`${TRAINEE}/probation`, { accessToken: token }));
}

export async function submitTask(token: string, taskId: number, input: SubmissionInput): Promise<ProbationTask> {
  const form = new FormData();
  if (input.link.trim()) form.append("link", input.link.trim());
  if (input.note.trim()) form.append("note", input.note.trim());
  if (input.revision !== null) form.append("revision", String(input.revision));
  if (input.file) form.append("file", input.file);
  else if (input.removeFile) form.append("remove_file", "true");
  return mapTask(
    await apiRequest<TaskJson>(`${TRAINEE}/probation-tasks/${taskId}/submission`, {
      method: "PUT",
      accessToken: token,
      body: form,
    }),
  );
}

// ---- downloads --------------------------------------------------------------------------

export interface FileDownload {
  blob: Blob;
  filename: string;
}

export async function downloadAttachment(
  token: string,
  role: ProbationRole,
  taskId: number,
  index: number,
  fallback: string,
): Promise<FileDownload> {
  const base = role === "manager" ? MANAGER : TRAINEE;
  const { blob, filename } = await apiBlob(`${base}/probation-tasks/${taskId}/attachments/${index}`, {
    accessToken: token,
  });
  return { blob, filename: filename ?? fallback };
}

export async function downloadSubmissionFile(
  token: string,
  role: ProbationRole,
  taskId: number,
  fallback: string,
): Promise<FileDownload> {
  const base = role === "manager" ? MANAGER : TRAINEE;
  const { blob, filename } = await apiBlob(`${base}/probation-tasks/${taskId}/submission/file`, {
    accessToken: token,
  });
  return { blob, filename: filename ?? fallback };
}
