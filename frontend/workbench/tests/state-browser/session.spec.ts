import { test, expect } from '@playwright/test';
import type { Page } from '@playwright/test';

const empty = { type: 'FeatureCollection', features: [] };
const progress = { complete: true, total: 1, running: 0, waiting: 0, failed: 0, success: 1, error: null };
const matched = { flight_key: 'A', task_id: 'run-1', status: 'success' };
function detail(key: string, expanded: boolean) {
  return {
    summary: { flight_key: key, flight_id: key, flight_number: key }, all_fields: expanded,
    observation_columns: ['flight_id'], observations: [{ observation_id: '1', flight_id: `${key}-${expanded}` }],
    observation_total: 1,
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

test('late detail responses cannot replace the most recently opened flight; fields use separate queries', async ({ page }) => {
  await setup(page);
  let releaseA!: () => void;
  const aReady = new Promise<void>(resolve => { releaseA = resolve; });
  let aRequests = 0;
  await page.route('**/api/flights/*?**', async route => {
    const url = new URL(route.request().url());
    const key = url.pathname.split('/').at(-1)!;
    if (key === 'A') { aRequests += 1; await aReady; }
    await route.fulfill({ json: detail(key, url.searchParams.get('all_fields') === 'true') });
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
  await expect(page.getByRole('button', { name: '下一页', exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: '原始观测记录' }).click();
  await expect(page.getByRole('cell', { name: 'B-true', exact: true })).toBeVisible();
});

for (const failWrite of [false, true]) test(`matching polls only the current task and settles ${failWrite ? 'write failure' : 'success'}`, async ({ page }) => {
  await setup(page);
  let reads = 0;
  let geometryRequests = 0;
  let releaseStatus!: () => void;
  const settled = new Promise<void>(resolve => { releaseStatus = resolve; });
  await page.route('**/api/matches**', async route => {
    if (route.request().method() === 'POST') {
      return route.fulfill({ json: { task_id: 'run-1', queued: ['A'], queued_count: 1 } });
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

test('failed field expansion can retry without enabling observation actions', async ({ page }) => {
  await setup(page);
  let attempts = 0;
  await page.route('**/api/flights/B?**', route => {
    const expanded = new URL(route.request().url()).searchParams.get('all_fields') === 'true';
    if (expanded && ++attempts === 1) return route.fulfill({ status: 503, json: {} });
    return route.fulfill({ json: detail('B', expanded) });
  });
  await page.goto('/tests/state-browser/harness.html');
  await page.getByRole('button', { name: 'open B' }).click();
  await page.getByRole('button', { name: '原始观测记录' }).click();
  await expect(page.getByText('请求失败', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '重试', exact: true }).click();
  await expect(page.getByRole('cell', { name: 'B-true', exact: true })).toBeVisible();
});

test('completion batches only queued map users and a late batch cannot restore a cleared map', async ({ page }) => {
  await setup(page);
  const batches: string[][] = [];
  const singles: string[] = [];
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/state', route => route.fulfill({ json: {
    flight_mode: true, graph_id: 'graph', revision: 1, edges: empty, nodes: empty,
  } }));
  await page.route('**/api/matches', route => route.fulfill({ json: route.request().method() === 'POST'
    ? { task_id: 'batch', queued_count: 3, queued: ['A', 'B', 'D'] }
    : { graph_id: 'graph', progress } }));
  await page.route('**/api/flights/*/geometry', route => {
    singles.push(route.request().url());
    return route.abort();
  });
  await page.route('**/api/flights/geometry-batch', async route => {
    const keys: string[] = route.request().postDataJSON().flight_keys;
    batches.push(keys);
    await gate;
    await route.fulfill({ json: { items: keys.map(key => ({
      flight_id: key, flight_key: key, trajectory: [], path_edges: null, match: { ...matched, flight_key: key },
    })) } });
  });
  await page.goto('/tests/state-browser/harness.html');
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
  await click('display A');
  await click('compare A');
  await expect(page.getByTestId('comparison-status')).toHaveText('unmatched');
  await click('match group');
  await expect.poll(() => batches).toEqual([['A', 'B']]);
  await click('clear map');
  release();
  await expect(page.getByTestId('tracking')).toHaveText('false');
  await expect(page.getByTestId('comparison-status')).toHaveText('success');
  await expect(page.getByTestId('geometry-status')).toBeEmpty();
  expect(singles).toEqual([]);
  expect(batches).toHaveLength(1);
});
