import { describe, expect, it } from 'vitest';
import { errorResponse, jsonResponse, stubFetch } from '@/test/apiStub';
import { ApiError } from '@/shared/services/client';
import { listApplications, getApplication } from './api';
import { applicationJson, pageJson, detailJson, resultJson, criterionJson } from './testFixtures';

describe('protected applications API', () => {
  it('maps the page and serializes trimmed literal search, group and pagination with bearer auth and cancellation', async () => {
    const { calls, fetchMock } = stubFetch({
      'GET /api/v1/applications': () => jsonResponse(pageJson),
    });
    const signal = new AbortController().signal;
    const page = await listApplications(
      'hr-token',
      { q: '  50%_ +  ', statusGroup: 'INTERVIEWS', page: 2, pageSize: 20 },
      signal,
    );
    expect(calls[0].path).toBe(
      '/api/v1/applications?q=50%25_+%2B&status_group=INTERVIEWS&page=2&page_size=20',
    );
    expect(calls[0].headers.authorization).toBe('Bearer hr-token');
    expect(fetchMock.mock.calls[0][1]?.signal).toBe(signal);
    expect(page).toMatchObject({
      total: 41,
      pageSize: 20,
      counts: { all: 41, pendingHrReview: 24, interviews: 12, probation: 5 },
    });
    expect(page.items[0]).toEqual({
      id: 42,
      candidateId: 7,
      candidateName: 'Ứng viên kiểm thử',
      candidateEmail: 'screening@example.test',
      candidatePhone: '0900000042',
      jobId: 9,
      jobTitle: 'Kỹ sư kiểm thử',
      departmentName: 'Kỹ thuật',
      status: 'PENDING_HR_REVIEW',
      submittedAt: '2026-11-25T03:00:00Z',
      version: 2,
      aiStatus: 'SCORED',
      aiTotalScore: 85.5,
      jobThreshold: 80,
      recommendation: 'INVITE_RECOMMENDED',
      aiFailureReason: null,
    });
  });
  it.each([
    ['0.00', 0],
    [null, null],
    ['69.99', 69.99],
  ])('preserves score %s and nullable thresholds', async (score, expected) => {
    stubFetch({
      'GET /api/v1/applications': () =>
        jsonResponse({
          ...pageJson,
          items: [{ ...applicationJson, ai_total_score: score, job_threshold: null }],
        }),
    });
    const page = await listApplications('token');
    expect(page.items[0].aiTotalScore).toBe(expected);
    expect(page.items[0].jobThreshold).toBeNull();
  });
  it('maps saved result provenance, criteria decimals and nullable evidence without recalculating', async () => {
    const signal = new AbortController().signal;
    const { fetchMock } = stubFetch({
      'GET /api/v1/applications/42': () => jsonResponse(detailJson),
    });
    const detail = await getApplication('token', 42, signal);
    expect(fetchMock.mock.calls[0][1]?.signal).toBe(signal);
    expect(detail).toMatchObject({
      criteriaSetId: 5,
      criteriaVersionNo: 3,
      reviewDueAt: null,
      aiResult: {
        schemaVersion: 1,
        promptVersion: 'cv-scorer-v1',
        model: 'test-model',
        scoredAt: '2026-11-25T03:01:00Z',
        criteriaSetId: 5,
        criteriaVersionNo: 3,
        jobThreshold: 80,
        recommendation: 'INVITE_RECOMMENDED',
        reasonCodes: ['threshold_met'],
        criteria: [
          {
            criterionId: 11,
            name: 'Python',
            weight: 60,
            threshold: 80,
            score: 85.51,
            contribution: 51.31,
            isMandatory: true,
            meetsMandatory: true,
            evidenceQuote: 'Built Python APIs <script>alert(1)</script>',
            explanation: 'Có kinh nghiệm phát triển API.',
          },
          {
            criterionId: 12,
            name: 'SQL',
            weight: 40,
            isMandatory: false,
            threshold: null,
            score: 85.49,
            contribution: 34.2,
            evidenceQuote: 'Worked with relational databases.',
            meetsMandatory: null,
          },
        ],
      },
    });
  });
  it('preserves old and failure envelopes and null mandatory configuration', async () => {
    stubFetch({
      'GET /api/v1/applications/42': () =>
        jsonResponse({
          ...detailJson,
          ai_result: {
            ...resultJson,
            criteria_version_no: null,
            job_threshold: null,
            criteria: [
              {
                ...criterionJson,
                threshold: null,
                score: '0.00',
                contribution: '0.00',
                evidence_quote: null,
                meets_mandatory: null,
              },
            ],
          },
        }),
    });
    const detail = await getApplication('token', 42);
    expect(detail.aiResult).toMatchObject({
      criteriaVersionNo: null,
      jobThreshold: null,
      criteria: [
        { score: 0, contribution: 0, threshold: null, evidenceQuote: null, meetsMandatory: null },
      ],
    });
    stubFetch({
      'GET /api/v1/applications/42': () => jsonResponse({ ...detailJson, ai_result: null }),
    });
    expect((await getApplication('token', 42)).aiResult).toBeNull();
  });
  it.each([401, 403, 404, 500])('retains protected API errors (%i)', async (status) => {
    stubFetch({
      'GET /api/v1/applications/42': () =>
        errorResponse(status, 'application_not_found', 'safe error'),
    });
    await expect(getApplication('token', 42)).rejects.toMatchObject({
      status,
      code: 'application_not_found',
    } satisfies Partial<ApiError>);
  });
});
