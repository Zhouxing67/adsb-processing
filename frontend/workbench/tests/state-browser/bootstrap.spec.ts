import { expect, test } from '@playwright/test';

test('an already running backend without state graph_id can load flights and accept an unset point maximum', async ({ page }) => {
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  let identityRequests = 0;
  let catalogueRequests = 0;
  await page.route('**/api/state', route => route.fulfill({ json: { flight_mode: true, revision: 1, stand_clusters: [] } }));
  await page.route('**/api/match-issues', route => route.fulfill({ json: { flight_keys: [], count: 0 } }));
  await page.route('**/api/matches', async route => {
    identityRequests += 1;
    await held;
    await route.fulfill({ json: { graph_id: 'running-graph', progress: {} } });
  });
  await page.route('**/api/flights?**', route => {
    catalogueRequests += 1;
    const params = new URL(route.request().url()).searchParams;
    expect(params.get('min_points')).toBe('0');
    expect(params.has('max_points')).toBe(false);
    return route.fulfill({ json: {
      items: [{ flight_key: 'A', flight_id: 'F1', flight_number: 'F1', movement_type: 'arrival',
        stand_position: '009', runway: '01', start_time: '2024-01-01T00:00:00Z', point_count: 20,
        is_issue: false, od_candidates: [], match: { status: 'success', diagnostics: null } }],
      total: 188778, total_pages: 9439, page: 1, page_size: 20, graph_id: 'running-graph',
      dataset_max_points: 168, stand_options: ['009'], runway_options: ['01'],
    } });
  });
  await page.goto('/tests/state-browser/harness.html?flight-inspection');
  await expect.poll(() => identityRequests).toBe(1);
  await page.getByRole('button', { name: '过滤', exact: true }).click();
  await expect(page.getByText('观测点数必须是非负整数', { exact: true })).toHaveCount(0);
  release();
  await expect(page.getByRole('row').filter({ has: page.getByRole('button', { name: 'F1', exact: true }) })).toHaveCount(1);
  await expect.poll(() => catalogueRequests).toBeGreaterThan(0);
});
