import { describe, expect, it } from "vitest";
import { jsonResponse, stubFetch } from "@/test/apiStub";
import { exportReport, getAiScreeningReport, getFunnelReport, getReportFilters } from "./api";

describe("reports/api", () => {
  it("serializes filters for ai-screening and funnel requests", async () => {
    const { calls } = stubFetch({
      "GET /api/v1/reports/filters": () =>
        jsonResponse({
          default_from_date: "2026-11-11",
          default_to_date: "2026-12-10",
          departments: [],
          jobs: [],
        }),
      "GET /api/v1/reports/ai-screening": () => jsonResponse({ as_of: "2026-12-10T10:00:00Z" }),
      "GET /api/v1/reports/funnel": () => jsonResponse({ as_of: "2026-12-10T10:00:00Z" }),
    });

    await getReportFilters("tok");
    await getAiScreeningReport("tok", {
      fromDate: "2026-11-11",
      toDate: "2026-12-10",
      departmentId: 1,
      jobId: 10,
      criteriaSetId: 21,
      groupBy: "criteria_version",
    });
    await getFunnelReport("tok", {
      fromDate: "2026-11-11",
      toDate: "2026-12-10",
      departmentId: 1,
      jobId: 10,
      criteriaSetId: 21,
      groupBy: "criteria_version",
    });

    expect(calls[0].path).toBe("/api/v1/reports/filters");
    expect(calls[1].path).toBe(
      "/api/v1/reports/ai-screening?from_date=2026-11-11&to_date=2026-12-10&department_id=1&job_id=10&criteria_set_id=21&group_by=criteria_version",
    );
    // Funnel must never send criteria_set_id or group_by.
    expect(calls[2].path).toBe(
      "/api/v1/reports/funnel?from_date=2026-11-11&to_date=2026-12-10&department_id=1&job_id=10",
    );
  });

  it("extracts exact server filename from Content-Disposition filename* in exportReport", async () => {
    const filename = "bao-cao-ai-screening-2026-11-11-den-2026-12-10.xlsx";
    const { calls } = stubFetch({
      "GET /api/v1/reports/ai-screening/export": () =>
        new Response(new Uint8Array([80, 75, 3, 4]), {
          status: 200,
          headers: {
            "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "Content-Disposition": `attachment; filename="${filename}"; filename*=UTF-8''${filename}`,
          },
        }),
    });

    const result = await exportReport("tok", "ai-screening", "xlsx", {
      fromDate: "2026-11-11",
      toDate: "2026-12-10",
      departmentId: null,
      jobId: null,
      criteriaSetId: null,
      groupBy: "job",
    });

    expect(calls[0].path).toBe(
      "/api/v1/reports/ai-screening/export?format=xlsx&from_date=2026-11-11&to_date=2026-12-10&group_by=job",
    );
    expect(result.filename).toBe(filename);
    expect(result.blob.size).toBe(4);
  });
});
