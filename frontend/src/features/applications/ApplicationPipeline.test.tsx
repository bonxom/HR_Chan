import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { focusManager } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { accountJson } from '@/test/fixtures';
import { errorResponse, jsonResponse, stubFetch } from '@/test/apiStub';
import { ApplicationPipeline } from './ApplicationPipeline';
import {
  applicationJson,
  detailJson,
  pageJson,
  renderApplications,
  sessionRoutes,
} from './testFixtures';

afterEach(() => {
  vi.useRealTimers();
  focusManager.setFocused(undefined);
});
function setup(response = pageJson) {
  return stubFetch({
    ...sessionRoutes(),
    'GET /api/v1/applications': () => jsonResponse(response),
    'GET /api/v1/applications/42': () => jsonResponse(detailJson),
  });
}
describe('real HR pipeline', () => {
  it('renders server-wide metrics, saved score, threshold and recommendation and opens protected detail', async () => {
    const user = userEvent.setup();
    const { calls } = setup();
    renderApplications(<ApplicationPipeline />);
    expect(await screen.findByText('85.5 / 100')).toBeVisible();
    expect(screen.getByText('Ngưỡng 80')).toBeVisible();
    expect(screen.getByText('✨ Gợi ý: Mời phỏng vấn')).toBeVisible();
    expect(screen.getByText('41')).toBeVisible();
    expect(screen.getByText('24')).toBeVisible();
    expect(screen.getByText('12')).toBeVisible();
    expect(screen.getByText('5')).toBeVisible();
    expect(screen.queryByTestId('mock-data-banner')).not.toBeInTheDocument();
    expect(calls.filter((c) => c.path === '/api/v1/applications/42')).toHaveLength(0);
    await user.click(screen.getByRole('button', { name: /Xét duyệt & Giải trình/ }));
    expect(await screen.findByText('Built Python APIs <script>alert(1)</script>')).toBeVisible();
    expect(calls.find((c) => c.path === '/api/v1/applications/42')?.headers.authorization).toBe(
      'Bearer hr-token',
    );
  });
  it('pages on the server and resets page on search/group changes, retaining search-wide counts', async () => {
    const user = userEvent.setup();
    const { calls } = setup();
    renderApplications(<ApplicationPipeline />);
    await screen.findByText('85.5 / 100');
    await user.click(screen.getByRole('button', { name: 'Trang sau' }));
    await waitFor(() => expect(calls.at(-1)?.path).toContain('page=2'));
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: '  090%_  ' } });
    await waitFor(() => expect(calls.at(-1)?.path).toContain('q=090%25_&status_group=ALL&page=1'));
    await user.click(await screen.findByRole('button', { name: /Chờ HR duyệt \(24\)/ }));
    await waitFor(() =>
      expect(calls.at(-1)?.path).toContain('status_group=PENDING_HR_REVIEW&page=1'),
    );
    expect(await screen.findByText('12')).toBeVisible();
    await user.click(screen.getByRole('button', { name: 'Phỏng vấn' }));
    await waitFor(() => expect(calls.at(-1)?.path).toContain('status_group=INTERVIEWS'));
    await user.click(screen.getByRole('button', { name: 'Thử việc' }));
    await waitFor(() => expect(calls.at(-1)?.path).toContain('status_group=PROBATION'));
    expect(screen.getByRole('searchbox')).toHaveAttribute('maxlength', '200');
  });
  it('distinguishes zero, pending, legacy missing results and failures without deriving badges from a score', async () => {
    setup({
      ...pageJson,
      items: [
        {
          ...applicationJson,
          id: 1,
          ai_total_score: '0.00',
          job_threshold: '0.00',
          recommendation: 'REVIEW_REQUIRED',
        },
        {
          ...applicationJson,
          id: 2,
          status: 'SCORING',
          ai_status: 'PENDING',
          ai_total_score: null,
          recommendation: null,
        },
        { ...applicationJson, id: 3, ai_total_score: null, recommendation: null },
        {
          ...applicationJson,
          id: 4,
          ai_status: 'FAILED',
          ai_total_score: null,
          recommendation: 'REVIEW_REQUIRED',
          ai_failure_reason: 'llm_not_configured',
        },
      ],
    });
    renderApplications(<ApplicationPipeline />);
    expect(await screen.findByText('0 / 100')).toBeVisible();
    expect(screen.getByText('Ngưỡng 0')).toBeVisible();
    expect(screen.getByText('Đang chấm điểm')).toBeVisible();
    expect(screen.getByText('Chưa có kết quả AI')).toBeVisible();
    expect(screen.getByText('Chưa cấu hình dịch vụ AI.')).toBeVisible();
    expect(screen.getAllByText('Cần HR đánh giá')).toHaveLength(2);
    expect(screen.queryByText('✨ Gợi ý: Mời phỏng vấn')).not.toBeInTheDocument();
  });
  it.each([
    ['INVITE_RECOMMENDED', '85.50', '✨ Gợi ý: Mời phỏng vấn'],
    ['CONSIDER', '70.00', '⚠ Cần cân nhắc'],
    ['LOW_SCORE', '69.99', '⛔ Điểm thấp'],
    ['REVIEW_REQUIRED', '99.99', 'Cần HR đánh giá'],
  ] as const)(
    'renders saved %s rather than inferring recommendations from scores',
    async (recommendation, score, label) => {
      setup({
        ...pageJson,
        items: [{ ...applicationJson, ai_total_score: score, recommendation }],
      });
      renderApplications(<ApplicationPipeline />);
      expect(await screen.findByText(label)).toBeVisible();
      expect(screen.getByText(`${Number(score)} / 100`)).toBeVisible();
    },
  );
  it('refreshes an expired protected request once and uses the renewed bearer token', async () => {
    let refreshes = 0;
    const { calls } = stubFetch({
      ...sessionRoutes(),
      'POST /api/v1/auth/refresh': () =>
        jsonResponse({
          access_token: ++refreshes === 1 ? 'hr-token' : 'renewed-token',
          token_type: 'bearer',
          expires_in: 300,
          account: accountJson(),
        }),
      'GET /api/v1/applications': (request) =>
        request.headers.authorization === 'Bearer hr-token'
          ? errorResponse(401, 'invalid_session', 'expired')
          : jsonResponse(pageJson),
    });
    renderApplications(<ApplicationPipeline />);
    expect(await screen.findByText('85.5 / 100')).toBeVisible();
    expect(refreshes).toBe(2);
    expect(
      calls
        .filter((c) => c.path.startsWith('/api/v1/applications?'))
        .map((c) => c.headers.authorization),
    ).toEqual(['Bearer hr-token', 'Bearer renewed-token']);
  });
  it('clears the list and shows session expiry if refreshing a protected 401 fails', async () => {
    let refreshes = 0;
    stubFetch({
      ...sessionRoutes(),
      'POST /api/v1/auth/refresh': () =>
        ++refreshes === 1
          ? jsonResponse({
              access_token: 'hr-token',
              token_type: 'bearer',
              expires_in: 300,
              account: accountJson(),
            })
          : errorResponse(401, 'invalid_session', 'expired'),
      'GET /api/v1/applications': () => errorResponse(401, 'invalid_session', 'expired'),
    });
    renderApplications(<ApplicationPipeline />);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.',
    );
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
    expect(refreshes).toBe(2);
  });
  it('aborts obsolete list queries when the search changes', async () => {
    let signal: AbortSignal | null | undefined;
    let resolveOld!: (response: Response) => void;
    const { fetchMock } = stubFetch(sessionRoutes());
    const base = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (input, init) => {
      if (String(input).includes('/applications?')) {
        if (String(input).includes('q=new'))
          return jsonResponse({
            ...pageJson,
            items: [{ ...applicationJson, candidate_name: 'New search result' }],
          });
        signal = init?.signal;
        return new Promise<Response>((resolve) => {
          resolveOld = resolve;
        });
      }
      return base(input, init);
    });
    renderApplications(<ApplicationPipeline />);
    await waitFor(() => expect(signal).toBeTruthy());
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'new' } });
    expect(signal?.aborted).toBe(true);
    expect(await screen.findByText('New search result')).toBeVisible();
    await act(async () => resolveOld(jsonResponse(pageJson)));
    expect(screen.queryByText('Ứng viên kiểm thử')).not.toBeInTheDocument();
  });
  it('shows loading then empty state with zero counts and no pagination beyond the end', async () => {
    let resolve!: (response: Response) => void;
    stubFetch({
      ...sessionRoutes(),
      'GET /api/v1/applications': () =>
        new Promise<Response>((r) => {
          resolve = r;
        }),
    });
    renderApplications(<ApplicationPipeline />);
    expect(screen.getByRole('status')).toHaveTextContent('Đang tải hồ sơ');
    await waitFor(() => expect(resolve).toBeTypeOf('function'));
    await act(async () =>
      resolve(
        jsonResponse({
          ...pageJson,
          items: [],
          total: 0,
          counts: { all: 0, pending_hr_review: 0, interviews: 0, probation: 0 },
        }),
      ),
    );
    expect(await screen.findByText('Không có hồ sơ phù hợp.')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Trang trước' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Trang sau' })).toBeDisabled();
  });
  it.each([
    [403, 'Bạn không có quyền xem hồ sơ.'],
    [500, 'Không thể tải hồ sơ. Vui lòng thử lại.'],
  ])('shows %i with retry', async (status, message) => {
    let failed = true;
    stubFetch({
      ...sessionRoutes(),
      'GET /api/v1/applications': () =>
        failed ? errorResponse(status as number, 'denied', 'backend') : jsonResponse(pageJson),
    });
    renderApplications(<ApplicationPipeline />);
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    failed = false;
    await userEvent.click(screen.getByRole('button', { name: 'Thử lại' }));
    expect(await screen.findByText('85.5 / 100')).toBeVisible();
  });
  it('shows expired session when refresh cannot authorize the list', async () => {
    stubFetch({
      ...sessionRoutes(),
      'POST /api/v1/auth/refresh': () => errorResponse(401, 'invalid_session', 'expired'),
    });
    renderApplications(<ApplicationPipeline />);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.',
    );
  });
  it('polls every 15 seconds while visible and refetches immediately on focus', async () => {
    const { calls } = setup();
    const view = renderApplications(<ApplicationPipeline />);
    await screen.findByText('85.5 / 100');
    const listCalls = () => calls.filter((c) => c.path.startsWith('/api/v1/applications?')).length;
    const initial = listCalls();
    vi.useFakeTimers();
    focusManager.setFocused(true);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(15_000);
    });
    expect(listCalls()).toBeGreaterThan(initial);
    focusManager.setFocused(false);
    const hidden = listCalls();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(listCalls()).toBe(hidden);
    await act(async () => {
      focusManager.setFocused(true);
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(listCalls()).toBeGreaterThan(hidden);
    view.unmount();
  });
  it('hides cached private rows when a background request loses HR permission', async () => {
    let denied = false;
    stubFetch({
      ...sessionRoutes(),
      'GET /api/v1/applications': () =>
        denied ? errorResponse(403, 'forbidden', 'denied') : jsonResponse(pageJson),
    });
    const { client } = renderApplications(<ApplicationPipeline />);
    await screen.findByText('Ứng viên kiểm thử');
    denied = true;
    await act(async () => {
      await client.invalidateQueries();
    });
    expect(await screen.findByRole('alert')).toHaveTextContent('Bạn không có quyền xem hồ sơ.');
    expect(screen.queryByText('Ứng viên kiểm thử')).not.toBeInTheDocument();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });
  it('keeps saved rows visible with a retry alert if background refresh fails', async () => {
    let failed = false;
    stubFetch({
      ...sessionRoutes(),
      'GET /api/v1/applications': () =>
        failed ? errorResponse(500, 'error', 'failed') : jsonResponse(pageJson),
    });
    const { client } = renderApplications(<ApplicationPipeline />);
    await screen.findByText('85.5 / 100');
    failed = true;
    await act(async () => {
      await client.invalidateQueries();
    });
    expect(await screen.findByRole('alert')).toBeVisible();
    expect(within(screen.getByRole('table')).getByText('85.5 / 100')).toBeVisible();
  });
});
