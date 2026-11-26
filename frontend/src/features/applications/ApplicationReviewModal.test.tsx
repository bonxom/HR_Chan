import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { errorResponse, jsonResponse, stubFetch } from '@/test/apiStub';
import { mockStore } from '@/shared/services/mockStore';
import * as toast from '@/shared/components/ui/Toast';
import { ApplicationReviewModal } from './ApplicationReviewModal';
import {
  criterionJson,
  detailJson,
  renderApplications,
  resultJson,
  sessionRoutes,
} from './testFixtures';
const real = (id: number | null = 42, isOpen = true) => (
  <ApplicationReviewModal mode="real" applicationId={id} isOpen={isOpen} onClose={() => {}} />
);
describe('saved application review', () => {
  it('renders saved criteria version, contributions, score bars, explanations and plain text quotes with disabled decisions', async () => {
    const mutation = vi.spyOn(mockStore, 'updateApplicationStatus');
    const success = vi.spyOn(toast, 'showToast');
    stubFetch({
      ...sessionRoutes(),
      'GET /api/v1/applications/42': () => jsonResponse(detailJson),
    });
    renderApplications(real());
    const dialog = await screen.findByRole('dialog');
    expect(await within(dialog).findByText('Python')).toBeVisible();
    for (const text of [
      'Phiên bản tiêu chí: 3',
      'Trọng số: 60%',
      'Đóng góp: 51.31đ',
      'Đạt tiêu chí bắt buộc',
      'Có kinh nghiệm phát triển API.',
      'Built Python APIs <script>alert(1)</script>',
      'Ngưỡng đạt: 80',
    ])
      expect(within(dialog).getByText(text)).toBeVisible();
    expect(dialog.querySelector('script')).toBeNull();
    expect(within(dialog).getByRole('progressbar', { name: 'Điểm Python' })).toHaveAttribute(
      'aria-valuenow',
      '85.51',
    );
    expect(within(dialog).getByRole('button', { name: 'Từ chối hồ sơ' })).toBeDisabled();
    const approve = within(dialog).getByRole('button', { name: 'Duyệt Đạt & Mời Phỏng vấn' });
    expect(approve).toBeDisabled();
    expect(approve).toHaveAccessibleDescription(
      'Chức năng quyết định hồ sơ sẽ được triển khai ở giai đoạn tiếp theo.',
    );
    await userEvent.click(approve);
    expect(mutation).not.toHaveBeenCalled();
    expect(success).not.toHaveBeenCalled();
  });
  it('labels mandatory failures, missing thresholds and optional rows separately and preserves zero', async () => {
    stubFetch({
      ...sessionRoutes(),
      'GET /api/v1/applications/42': () =>
        jsonResponse({
          ...detailJson,
          ai_total_score: '0.00',
          ai_result: {
            ...resultJson,
            recommendation: 'REVIEW_REQUIRED',
            reason_codes: ['mandatory_threshold_missing'],
            criteria: [
              {
                ...criterionJson,
                score: '0.00',
                contribution: '0.00',
                evidence_quote: null,
                meets_mandatory: false,
              },
              {
                ...criterionJson,
                criterion_id: 12,
                name: 'SQL',
                weight: '20.00',
                threshold: null,
                score: '0.00',
                contribution: '0.00',
                evidence_quote: null,
                meets_mandatory: null,
              },
              {
                ...criterionJson,
                criterion_id: 13,
                name: 'Giao tiếp',
                weight: '20.00',
                threshold: '0.00',
                score: '0.00',
                contribution: '0.00',
                evidence_quote: null,
                is_mandatory: false,
                meets_mandatory: null,
              },
            ],
          },
        }),
    });
    renderApplications(real());
    expect(await screen.findByText('Chưa đạt tiêu chí bắt buộc')).toBeVisible();
    for (const text of [
      'Chưa xác định ngưỡng bắt buộc',
      'Tiêu chí không bắt buộc',
      'Ngưỡng đạt: 0',
      'Chưa cấu hình ngưỡng cho tiêu chí bắt buộc.',
    ])
      expect(screen.getByText(text)).toBeVisible();
    expect(screen.getAllByText('0 / 100')).toHaveLength(4);
    expect(screen.getAllByText('Không tìm thấy bằng chứng trong CV')).toHaveLength(3);
  });
  it.each([
    {
      ai_status: 'PENDING',
      status: 'SCORING',
      ai_total_score: null,
      recommendation: null,
      ai_result: null,
      text: 'Đang chấm điểm',
    },
    { ai_result: null, text: 'Chưa có kết quả AI' },
    {
      ai_status: 'FAILED',
      ai_total_score: null,
      recommendation: 'REVIEW_REQUIRED',
      ai_failure_reason: 'provider_unavailable',
      ai_result: {
        ...resultJson,
        recommendation: 'REVIEW_REQUIRED',
        reason_codes: ['provider_unavailable'],
        criteria: [],
      },
      text: 'Dịch vụ AI tạm thời không khả dụng.',
    },
    {
      ai_status: 'NEEDS_REVIEW',
      ai_total_score: null,
      recommendation: 'REVIEW_REQUIRED',
      ai_result: { ...resultJson, reason_codes: ['unverified_evidence'], criteria: [] },
      text: 'Không thể xác minh bằng chứng trong CV.',
    },
  ])('shows processing/unavailable/failure states: $text', async ({ text, ...overrides }) => {
    stubFetch({
      ...sessionRoutes(),
      'GET /api/v1/applications/42': () => jsonResponse({ ...detailJson, ...overrides }),
    });
    renderApplications(real());
    expect(await screen.findByText(text)).toBeVisible();
    expect(screen.queryByText('0 / 100')).not.toBeInTheDocument();
    expect(screen.queryByText('Python')).not.toBeInTheDocument();
  });
  it('loads and retries missing detail without simulated data', async () => {
    let resolve!: (response: Response) => void;
    let first = true;
    stubFetch({
      ...sessionRoutes(),
      'GET /api/v1/applications/42': () =>
        first
          ? new Promise<Response>((r) => {
              resolve = r;
            })
          : jsonResponse(detailJson),
    });
    renderApplications(real());
    expect(screen.getByRole('status')).toHaveTextContent('Đang tải hồ sơ');
    await waitFor(() => expect(resolve).toBeTypeOf('function'));
    await act(async () => resolve(errorResponse(404, 'application_not_found', 'missing')));
    expect(await screen.findByRole('alert')).toHaveTextContent('Không tìm thấy hồ sơ.');
    first = false;
    await userEvent.click(screen.getByRole('button', { name: 'Thử lại' }));
    expect(await screen.findByText('Python')).toBeVisible();
  });
  it('cancels obsolete detail and rejects a late response after switching identity', async () => {
    let oldSignal: AbortSignal | null | undefined;
    let resolveOld!: (response: Response) => void;
    const routes = stubFetch(sessionRoutes());
    const base = routes.fetchMock.getMockImplementation()!;
    routes.fetchMock.mockImplementation(async (input, init) => {
      if (String(input).endsWith('/applications/42')) {
        oldSignal = init?.signal;
        return new Promise<Response>((r) => {
          resolveOld = r;
        });
      }
      if (String(input).endsWith('/applications/43'))
        return jsonResponse({
          ...detailJson,
          id: 43,
          candidate_name: 'Ứng viên mới',
          ai_result: null,
        });
      return base(input, init);
    });
    const view = renderApplications(real());
    await waitFor(() => expect(oldSignal).toBeTruthy());
    view.rerender(real(43));
    expect(oldSignal?.aborted).toBe(true);
    expect(await screen.findByText('Ứng viên mới', { exact: false })).toBeVisible();
    await act(async () => resolveOld(jsonResponse(detailJson)));
    expect(screen.queryByText('Python')).not.toBeInTheDocument();
    view.rerender(real(43, false));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(
      view.client
        .getQueryCache()
        .findAll({ queryKey: ['applications', 'detail'] })
        .every((q) => q.getObserversCount() === 0),
    ).toBe(true);
  });
  it('does not fetch closed detail and reloads when reopened', async () => {
    const { calls } = stubFetch({
      ...sessionRoutes(),
      'GET /api/v1/applications/42': () => jsonResponse(detailJson),
    });
    const view = renderApplications(real(42, false));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(calls.some((c) => c.path.endsWith('/applications/42'))).toBe(false);
    view.rerender(real());
    await screen.findByText('Python');
    view.rerender(real(42, false));
    view.rerender(real());
    await screen.findByText('Python');
    await waitFor(() =>
      expect(calls.filter((c) => c.path.endsWith('/applications/42')).length).toBe(2),
    );
  });
  it('hides cached evidence when detail access is revoked during background refresh', async () => {
    let denied = false;
    stubFetch({
      ...sessionRoutes(),
      'GET /api/v1/applications/42': () =>
        denied ? errorResponse(403, 'forbidden', 'denied') : jsonResponse(detailJson),
    });
    const { client } = renderApplications(real());
    await screen.findByText('Python');
    denied = true;
    await act(async () => {
      await client.invalidateQueries();
    });
    expect(await screen.findByRole('alert')).toHaveTextContent('Bạn không có quyền xem hồ sơ.');
    expect(screen.queryByText('Python')).not.toBeInTheDocument();
    expect(
      screen.queryByText('Built Python APIs <script>alert(1)</script>'),
    ).not.toBeInTheDocument();
  });
  it('retains demo decisions only through explicit demo mode without protected detail requests', async () => {
    const mutation = vi.spyOn(mockStore, 'updateApplicationStatus').mockImplementation(() => {});
    vi.spyOn(toast, 'showToast').mockImplementation(() => 'test');
    const onClose = vi.fn();
    const { calls } = stubFetch(sessionRoutes());
    renderApplications(
      <ApplicationReviewModal
        mode="demo"
        isOpen
        onClose={onClose}
        application={{
          id: 8,
          candidateName: 'Demo Person',
          jobTitle: 'Demo Job',
          department: 'Demo',
          status: 'PENDING_HR_REVIEW',
          scores: [],
          submittedAt: '2026-11-25T03:00:00Z',
        }}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /Duyệt Đạt & Mời Phỏng vấn/ }));
    expect(mutation).toHaveBeenCalledWith(8, 'INTERVIEW_INVITED', expect.any(String));
    expect(onClose).toHaveBeenCalledOnce();
    expect(calls.some((c) => c.path.includes('/applications/'))).toBe(false);
  });
});
