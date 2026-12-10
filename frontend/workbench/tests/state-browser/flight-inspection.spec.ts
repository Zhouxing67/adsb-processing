import { expect, test } from '@playwright/test';

test('flight inspection shares table order and cursor, supports all 100 rows and pages without changing selection', async ({ page }) => {
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  let delayed = false;
  const empty = { type: 'FeatureCollection', features: [] };
  const item = (index: number) => ({
    flight_key: `K${index}`, flight_id: `F${index}`, flight_number: `F${index}`, movement_type: 'departure',
    stand_position: '009', runway: '01', start_time: '2024-01-01T00:00:00Z', end_time: '2024-01-01T00:01:00Z',
    source: 'test', inconsistent_fields: [], point_count: 20, effective_point_count: 20,
    is_issue: false, od_candidates: [], match: { status: 'success', diagnostics: null },
  });
  await page.addInitScript(() => localStorage.setItem('airport-workbench:table:v1:flights:graph', JSON.stringify({ pageSize: 100 })));
  await page.route('**/api/state', route => route.fulfill({ json: { flight_mode: true, graph_id: 'graph', revision: 1, stand_clusters: [] } }));
  await page.route('**/api/match-issues', route => route.fulfill({ json: { flight_keys: [], count: 0 } }));
  await page.route('**/api/flights?**', route => {
    const params = new URL(route.request().url()).searchParams;
    const second = params.get('page') === '2';
    const filtered = params.get('q') === 'B';
    const ids = filtered ? [201] : second ? [101, 102] : Array.from({ length: 100 }, (_, index) => index + 1);
    return route.fulfill({ json: {
      items: ids.map(item), total: filtered ? 1 : 102, total_pages: filtered ? 1 : 2, page: second && !filtered ? 2 : 1,
      page_size: 100, graph_id: 'graph', dataset_max_points: 100, stand_options: [], runway_options: [],
    } });
  });
  await page.route('**/api/flight-selection?**', route => route.fulfill({ json: { flight_keys: Array.from({ length: 102 }, (_, index) => `K${index + 1}`), count: 102 } }));
  await page.route('**/api/flights/*/geometry', async route => {
    const key = new URL(route.request().url()).pathname.split('/')[3];
    if (key === 'K102') { delayed = true; await held; }
    await route.fulfill({ json: { flight_key: key, flight_id: key, flight: empty, path: null, match: { status: 'success' } } });
  });
  await page.goto('/tests/state-browser/harness.html?flight-inspection');
  await page.getByRole('button', { name: 'add background' }).click();
  await expect(page.getByRole('row')).toHaveCount(101);
  await page.getByRole('button', { name: '巡检航班', exact: true }).click();
  const rail = page.getByTestId('inspection-rail');
  const tableRow = (key: string) => page.locator(`tr[data-flight-key="${key}"]`);
  const current = page.getByTestId('inspection-current');
  await expect(current).toHaveText('K1');
  await expect(page.getByTestId('inspection-layout')).toHaveText('map,flights');
  await expect(rail.locator('[data-flight-key]')).toHaveCount(100);
  await rail.getByRole('button', { name: /90 F90/ }).click();
  await expect(current).toHaveText('K90');
  await expect(tableRow('K90')).toHaveAttribute('data-current', 'true');
  await expect(page.getByTestId('inspection-isolated')).toHaveText('K90');
  await tableRow('K50').getByRole('checkbox').check();
  await expect(current).toHaveText('K90');
  await expect(page.getByText('已选 1 条', { exact: true })).toBeVisible();
  await tableRow('K95').getByRole('button', { name: '巡检此航班' }).click();
  await expect(rail.locator('[data-flight-key="K95"]')).toHaveAttribute('data-current', 'true');
  await rail.getByRole('button', { name: /100 F100/ }).click();
  await page.keyboard.press('ArrowDown');
  await expect(current).toHaveText('K100');
  await page.keyboard.press('ArrowUp');
  await expect(current).toHaveText('K99');
  await rail.getByRole('button', { name: '下一页', exact: true }).click();
  await expect(current).toHaveText('K101');
  await expect(rail.locator('[data-flight-key]')).toHaveCount(2);
  await expect(page.getByText('已选 1 条', { exact: true })).toBeVisible();
  await rail.getByRole('button', { name: /2 F102/ }).click();
  await expect.poll(() => delayed).toBe(true);
  await rail.getByRole('button', { name: /1 F101/ }).click();
  release();
  await expect(page.getByTestId('inspection-isolated')).toHaveText('K101');
  await page.getByRole('button', { name: 'filter B', exact: true }).click();
  await expect(current).toHaveText('K201');
  await expect(rail.locator('[data-flight-key]')).toHaveCount(1);
  await expect(page.getByText('已选 0 条', { exact: true })).toBeVisible();
  await expect(page.getByTestId('inspection-background')).toHaveText('true');
  await rail.getByRole('button', { name: '退出巡检', exact: true }).click();
  await expect(rail.locator('[data-flight-key]')).toHaveCount(0);
  await expect(tableRow('K201')).toHaveCount(1);
});
