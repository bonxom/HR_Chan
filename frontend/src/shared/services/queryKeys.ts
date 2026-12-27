import type { QueryClient } from "@tanstack/react-query";

export const queryKeys = {
  applications: {
    all: ["applications"] as const,
    list: (filters?: unknown) =>
      filters === undefined ? (["applications", "list"] as const) : (["applications", "list", filters] as const),
    detail: (id: number) => ["application", id] as const,
  },
  interviews: {
    all: ["interviews"] as const,
    allList: (filters: unknown) => ["interviews", "all", filters] as const,
    mine: (view: string, page?: number) =>
      page === undefined ? (["interviews", "mine", view] as const) : (["interviews", "mine", view, page] as const),
  },
  jobs: {
    all: ["jobs"] as const,
    detail: (id?: number) => (id === undefined ? (["job"] as const) : (["job", id] as const)),
    filterOptions: ["jobs", "filter-options"] as const,
    criteriaVersions: ["criteria-versions"] as const,
  },
  departments: ["departments"] as const,
  interviewers: ["interviewers"] as const,
};

export function invalidateAfterApplicationDecision(
  queryClient: QueryClient,
  applicationId: number,
  options: { includeInterviews?: boolean } = {},
): Promise<void[]> {
  const tasks: Promise<void>[] = [
    queryClient.invalidateQueries({ queryKey: queryKeys.applications.all }),
  ];
  queryClient.removeQueries({ queryKey: queryKeys.applications.detail(applicationId) });
  if (options.includeInterviews) {
    tasks.push(queryClient.invalidateQueries({ queryKey: queryKeys.interviews.all }));
  }
  return Promise.all(tasks);
}
