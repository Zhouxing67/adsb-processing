import { test, expect } from '@playwright/test';

const empty = { type: 'FeatureCollection', features: [] };

test.beforeEach(async ({ page }) => {
  await page.route('**/api/route-selection?**', route => route.fulfill({ json: { route_ids: ['R1'], count: 1 } }));
  await page.route('**/api/state', route => route.fulfill({ json: { flight_mode: true, graph_id: 'graph', revision: 1 } }));
  await page.route('**/api/flights?**', route => {
    const routeId = new URL(route.request().url()).searchParams.get('route_id');
    return route.fulfill({ json: { items: [{ flight_key: `${routeId}1`, flight_id: `${routeId}1` }] } });
  });
});

test('comparison geometry shares Query updates and late responses cannot restore cleared selection', async ({ page }) => {
  let release!: () => void;
  const slow = new Promise<void>(resolve => { release = resolve; });
  let started = false;
  let status = 'unmatched';
  await page.route('**/api/flights/*/geometry', async route => {
    const key = new URL(route.request().url()).pathname.split('/')[3];
    if (key === 'A1') { started = true; await slow; }
    await route.fulfill({ json: { flight_key: key, flight_id: key, flight: empty, path: null, match: { status } } });
  });
  await page.goto('/tests/state-browser/harness.html?inspection');
  await page.getByRole('button', { name: 'compare A', exact: true }).click();
  await expect.poll(() => started).toBe(true);
  await page.getByRole('button', { name: 'compare B', exact: true }).click();
  await expect(page.getByTestId('comparison-keys')).toHaveText('B1');
  release();
  await expect(page.getByTestId('comparison-route')).toHaveText('B');
  await expect(page.getByTestId('comparison-keys')).toHaveText('B1');
  status = 'success';
  await page.getByRole('button', { name: 'refresh geometry' }).click();
  await expect(page.getByTestId('comparison-status')).toHaveText('success');
  await page.getByRole('button', { name: 'clear routes' }).click();
  await expect(page.getByTestId('comparison-keys')).toBeEmpty();
  await page.getByRole('button', { name: 'inspect A' }).click();
  await expect(page.getByTestId('comparison-keys')).toBeEmpty();
});

test('review invalidates anomaly Query and renders the reloaded database status', async ({ page }) => {
  let status = 'candidate';
  let detections = 0;
  await page.route('**/api/routes/detect-anomalies', route => {
    detections += 1;
    return route.fulfill({ json: { checked_count: 1, anomalous_count: 1, items: [{ route_id: 'R1', status }] } });
  });
  await page.route('**/api/routes/R1', route => {
    status = 'verified';
    return route.fulfill({ json: { route_id: 'R1', status } });
  });
  await page.goto('/tests/state-browser/harness.html?inspection');
  await page.getByRole('button', { name: 'detect anomalies' }).click();
  await expect(page.getByTestId('anomaly-status')).toHaveText('candidate');
  await page.getByRole('button', { name: 'verify route' }).click();
  await expect(page.getByTestId('anomaly-status')).toHaveText('verified');
  await expect(page.getByTestId('anomaly-fetching')).toHaveText('false');
  expect(detections).toBe(2);
});


test('comparison references stay stable across unrelated renders and respond to query changes', async ({ page }) => {
  let release!: () => void;
  const waiting = new Promise<void>(resolve => { release = resolve; });
  let started = false;
  await page.route('**/api/flights/A1/geometry', async route => {
    started = true;
    await waiting;
    await route.fulfill({ json: {
      flight_key: 'A1', flight_id: 'A1', flight: empty, path: null, match: { status: 'success' },
    } });
  });
  await page.goto('/tests/state-browser/harness.html?inspection');
  const capture = page.getByRole('button', { name: 'capture references' });
  const rerender = page.getByRole('button', { name: 'rerender', exact: true });
  const expectStable = async () => {
    await expect(page.getByTestId('trajectory-reference-stable')).toHaveText('true');
    await expect(page.getByTestId('pending-reference-stable')).toHaveText('true');
    await expect(page.getByTestId('keys-reference-stable')).toHaveText('true');
  };
  await capture.click();
  await rerender.click();
  await expectStable();
  await page.getByRole('button', { name: 'compare A', exact: true }).click();
  await expect.poll(() => started).toBe(true);
  await capture.click();
  await rerender.click();
  await expectStable();
  release();
  await expect(page.getByTestId('comparison-status')).toHaveText('success');
  await expect(page.getByTestId('trajectory-reference-stable')).toHaveText('false');
  await expect(page.getByTestId('pending-reference-stable')).toHaveText('false');
  await capture.click();
  await rerender.click();
  await expectStable();
});


test('detection activates anomaly observers only after the request has populated Query cache', async ({ page }) => {
  let requests = 0;
  let release!: () => void;
  const waiting = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/routes/detect-anomalies', async route => {
    requests += 1;
    await waiting;
    await route.fulfill({ json: {
      checked_count: 1, anomalous_count: 1, items: [{ route_id: 'R1', status: 'candidate' }],
    } });
  });
  await page.goto('/tests/state-browser/harness.html?inspection');
  await page.getByRole('button', { name: 'select anomaly route' }).click();
  await expect(page.getByTestId('anomaly-selection-blocked')).toHaveText('false');
  await page.getByRole('button', { name: 'run anomaly detection' }).click();
  await expect.poll(() => requests).toBe(1);
  await expect(page.getByTestId('selected-anomaly-ids')).toBeEmpty();
  release();
  await expect(page.getByTestId('selected-anomaly-ids')).toHaveText('R1');
  await expect(page.getByTestId('anomaly-status')).toHaveText('candidate');
  await expect(page.getByTestId('anomaly-fetching')).toHaveText('false');
  expect(requests).toBe(1);
});


test('review shortcuts keep the current route and inspection stops at both boundaries', async ({ page }) => {
  const reviews: Array<{ routeId: string; status: string }> = [];
  await page.route('**/api/routes/R1', async route => {
    const { status } = route.request().postDataJSON();
    reviews.push({ routeId: 'R1', status });
    await route.fulfill({ json: { route_id: 'R1', status, total_length_m: 100, flight_count: 0, note: null } });
  });
  await page.goto('/tests/state-browser/harness.html?inspection');
  await page.getByRole('button', { name: 'open inspection rail' }).click();
  const previous = page.getByRole('button', { name: '上一条', exact: true });
  const next = page.getByRole('button', { name: '下一条', exact: true });
  await expect(previous).toBeDisabled();
  await page.keyboard.press('ArrowLeft');
  await expect(page.getByTestId('isolated-route')).toHaveText('R1');
  await page.keyboard.press('v');
  await expect.poll(() => reviews.length).toBe(1);
  await expect(page.getByTestId('isolated-route')).toHaveText('R1');
  // Wait for the completed review, rather than an enabled button from the preceding render.
  await expect(page.getByText('已通过', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '通过路径 R1' })).toBeEnabled();
  await page.keyboard.press('x');
  await expect.poll(() => reviews.length).toBe(2);
  expect(reviews.map(item => item.status)).toEqual(['verified', 'rejected']);
  await expect(page.getByTestId('isolated-route')).toHaveText('R1');
  await next.click();
  await expect(page.getByTestId('isolated-route')).toHaveText('R2');
  await expect(next).toBeDisabled();
  await page.keyboard.press('ArrowRight');
  await expect(page.getByTestId('isolated-route')).toHaveText('R2');
  await previous.click();
  await expect(page.getByTestId('isolated-route')).toHaveText('R1');
});


test('manual comparison ignores a failed automatic catalogue query', async ({ page }) => {
  let catalogueReads = 0;
  await page.route('**/api/flights?**', route => {
    catalogueReads++;
    return route.fulfill({ status: 503, json: {} });
  });
  await page.route('**/api/flights/A1/geometry', route => route.fulfill({ json: {
    flight_key: 'A1', flight_id: 'A1', flight_number: 'CA123', flight: empty,
    path: null, match: { status: 'success' },
  } }));
  await page.goto('/tests/state-browser/harness.html?inspection');
  await page.getByRole('button', { name: 'compare A', exact: true }).click();
  await expect(page.getByTestId('comparison-error')).toHaveText('请求失败');
  const automaticReads = catalogueReads;
  await page.getByRole('button', { name: 'select manual A1', exact: true }).click();
  await expect(page.getByTestId('comparison-keys')).toHaveText('A1');
  await expect(page.getByTestId('comparison-error')).toBeEmpty();
  expect(catalogueReads).toBe(automaticReads);
});
