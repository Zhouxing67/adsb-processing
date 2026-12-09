import { test, expect } from '@playwright/test';
import type { Page } from '@playwright/test';

const empty = { type: 'FeatureCollection', features: [] };
const progress = { complete: true, total: 1, running: 0, waiting: 0, failed: 0, success: 1, error: null };
const matched = { flight_key: 'A', task_id: 'run-1', status: 'success' };
function detail(key: string, page: number, expanded: boolean) {
  return {
    summary: { flight_key: key, flight_id: key, flight_number: key }, all_fields: expanded,
    observation_columns: ['record_index'], observations: [{ record_index: `${key}-${page}-${expanded}` }],
    observation_page: page, observation_pages: 2, observation_total: 2,
    fields: {}, inconsistent_fields: {}, match: { status: 'unmatched', diagnostics: null },
  };
}
async function setup(page: Page) {
  await page.route('**/api/state', route => route.fulfill({ json: { flight_mode: true, graph_id: 'graph', revision: 1 } }));
  await page.route('**/api/match-issues', route => route.fulfill({ json: { count: 0, flight_keys: [] } }));
  await page.route('**/api/matches**', route => route.fulfill({ json: { graph_id: 'g', progress, tasks: [] } }));
}

test('editor subscriptions ignore navigation, route inspection and unrelated editor fields', async ({ page }) => {
  await setup(page);
  await page.goto('/tests/state-browser/harness.html');
  await expect(page.getByTestId('editor-tool')).toHaveText('inspect');
  const initialRenders = await page.getByTestId('editor-renders').textContent();
  await page.getByRole('button', { name: 'navigate routes' }).click();
  await expect(page.getByTestId('current-view')).toHaveText('routes');
  await page.getByRole('button', { name: 'open coverage' }).click();
  await expect(page.getByTestId('coverage-open')).toHaveText('true');
  await page.getByRole('button', { name: 'open search' }).click();
  await expect(page.getByTestId('editor-renders')).toHaveText(initialRenders!);
  await page.getByRole('button', { name: 'draw tool' }).click();
  await expect(page.getByTestId('editor-tool')).toHaveText('draw');
  await expect(page.getByTestId('editor-renders')).not.toHaveText(initialRenders!);
});

test('late detail responses cannot replace the most recently opened flight; paging and fields use separate queries', async ({ page }) => {
  await setup(page);
  let releaseA!: () => void;
  const aReady = new Promise<void>(resolve => { releaseA = resolve; });
  let aRequests = 0;
  await page.route('**/api/flights/*?**', async route => {
    const url = new URL(route.request().url());
    const key = url.pathname.split('/').at(-1)!;
    if (key === 'A') { aRequests += 1; await aReady; }
    await route.fulfill({ json: detail(key, Number(url.searchParams.get('observation_page')), url.searchParams.get('all_fields') === 'true') });
  });
  await page.goto('/tests/state-browser/harness.html');
  await page.getByRole('button', { name: 'open A' }).click();
  await expect.poll(() => aRequests).toBe(1);
  await page.getByRole('button', { name: 'open B' }).click();
  await expect(page.getByTestId('detail-key')).toHaveText('B');
  const aResponse = page.waitForResponse(response => new URL(response.url()).pathname === '/api/flights/A');
  releaseA();
  await aResponse;
  await expect(page.getByTestId('detail-key')).toHaveText('B');
  await page.getByRole('button', { name: '下一页', exact: true }).click();
  await expect(page.getByRole('cell', { name: 'B-2-false', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '显示全部字段' }).click();
  await expect(page.getByRole('cell', { name: 'B-1-true', exact: true })).toBeVisible();
});

for (const failWrite of [false, true]) test(`matching polls only the current task and settles ${failWrite ? 'write failure' : 'success'}`, async ({ page }) => {
  await setup(page);
  let reads = 0;
  let geometryRequests = 0;
  let releaseStatus!: () => void;
  const settled = new Promise<void>(resolve => { releaseStatus = resolve; });
  await page.route('**/api/matches**', async route => {
    if (route.request().method() === 'POST') {
      return route.fulfill({ json: { task_id: 'run-1', queued_count: 1 } });
    }
    reads += 1;
    expect(new URL(route.request().url()).search).toBe('');
    await settled;
    return route.fulfill({ json: {
      graph_id: 'g', progress: { ...progress, error: failWrite ? 'pg write failed' : null },
    } });
  });
  await page.route('**/api/flights/A/geometry', route => {
    geometryRequests += 1;
    return route.fulfill({ json: { flight_key: 'A', flight_id: 'A', flight: empty, path: null, match: matched } });
  });
  await page.goto('/tests/state-browser/harness.html');
  await expect(page.getByTestId('tracking')).toHaveText('false');
  expect(reads).toBe(0);
  await page.getByRole('button', { name: 'display A' }).click();
  await page.getByRole('button', { name: 'match A' }).click();
  await expect(page.getByTestId('tracking')).toHaveText('true');
  await expect.poll(() => reads).toBe(1);
  expect(geometryRequests).toBe(0);
  releaseStatus();
  await expect(page.getByTestId('tracking')).toHaveText('false');
  await expect(page.getByTestId('catalogue-invalidated')).toHaveText('true');
  await expect(page.getByTestId('geometry-status')).toHaveText('success');
  await expect(page.getByTestId('complete')).toHaveText('undefined');
  if (failWrite) await expect(page.getByTestId('error')).toContainText('pg write failed');
  expect(geometryRequests).toBe(1);
});

test('failed observation paging preserves the last page and can retry the same target', async ({ page }) => {
  await setup(page);
  let pageTwoAttempts = 0;
  await page.route('**/api/flights/B?**', route => {
    const url = new URL(route.request().url());
    const requestedPage = Number(url.searchParams.get('observation_page'));
    if (requestedPage === 2 && ++pageTwoAttempts === 1) return route.fulfill({ status: 503, json: {} });
    return route.fulfill({ json: detail('B', requestedPage, false) });
  });
  await page.goto('/tests/state-browser/harness.html');
  await page.getByRole('button', { name: 'open B' }).click();
  await expect(page.getByRole('cell', { name: 'B-1-false', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '下一页', exact: true }).click();
  await expect(page.getByRole('alert')).toBeVisible();
  await expect(page.getByRole('cell', { name: 'B-1-false', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '下一页', exact: true }).click();
  await expect(page.getByRole('cell', { name: 'B-2-false', exact: true })).toBeVisible();
  expect(pageTwoAttempts).toBe(2);
});
