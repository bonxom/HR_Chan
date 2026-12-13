import { describe, expect, it } from "vitest";
import {
  fallbackExportFilename,
  formatAsOfVietnam,
  formatHours,
  formatPercent,
  formatRateSample,
  formatScore,
  funnelStageLabel,
  recommendationLabel,
  validateDateRange,
} from "./format";

describe("reports/format", () => {
  it("formats null and non-null rates, scores, hours, and rate samples", () => {
    expect(formatPercent(null)).toBe("Chưa có dữ liệu");
    expect(formatPercent("88.50")).toBe("88.50%");
    expect(formatRateSample({ sample_count: 1, is_small_sample: true })).toBe("n = 1");
    expect(formatRateSample({ sample_count: 0, is_small_sample: false })).toBe("n = 0");
    expect(formatScore(null)).toBe("Chưa có dữ liệu");
    expect(formatScore("74.25")).toBe("74.25");
    expect(formatHours(null)).toBe("Chưa có dữ liệu");
    expect(formatHours("12.50")).toBe("12.50 giờ");
  });

  it("validates date ranges (single-sided, reversed, 366-day max)", () => {
    expect(validateDateRange("2026-12-10", "2026-12-01")).toContain("không được lớn hơn");
    expect(validateDateRange("2026-12-01", "")).toContain("đầy đủ");
    expect(validateDateRange("", "2026-12-10")).toContain("đầy đủ");
    expect(validateDateRange("2025-12-09", "2026-12-10")).toContain("366");
    expect(validateDateRange("2025-12-10", "2026-12-10")).toBeNull();
    expect(validateDateRange("2026-11-11", "2026-12-10")).toBeNull();
  });

  it("formats as_of timestamp in Asia/Ho_Chi_Minh (UTC+7)", () => {
    const formatted = formatAsOfVietnam("2026-12-10T10:30:00Z");
    expect(formatted).toContain("10/12/2026");
    expect(formatted).toContain("17:30");
    expect(formatted).toContain("UTC+7");
  });

  it("produces fallback export filenames and Vietnamese labels", () => {
    expect(fallbackExportFilename("ai-screening", "xlsx", "2026-11-11", "2026-12-10")).toBe(
      "bao-cao-ai-screening-2026-11-11-den-2026-12-10.xlsx",
    );
    expect(recommendationLabel("INVITE_RECOMMENDED")).toBe("Đề xuất mời PV");
    expect(funnelStageLabel("INVITED")).toBe("Được mời phỏng vấn");
  });
});
