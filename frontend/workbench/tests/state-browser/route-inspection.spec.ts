import { expect, test, type Page } from '@playwright/test';

const empty = { type: 'FeatureCollection', features: [] };
const line = { type: 'FeatureCollection', features: [{ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: [[116, 40], [116.001, 40]] } }] };
async function setup(page: Page, count = 4) {
  const statuses = new Map<string, string>();
  const notes = new Map<string, string | null>();
  const batches: string[][] = [];
  const reads: string[] = [];
  const item = (id: string) => ({ route_id: id, movement: 'departure', stand_ref: id === 'BACKGROUND' ? 'BG' : id.slice(1).padStart(3, '0'),
    runway_ref: '01', runway_interface_node: 'N', matches_current_graph: true, graph_id: 'graph',
    status: statuses.get(id) ?? 'candidate', note: notes.get(id) ?? null, total_length_m: 100, edge_count: 2, flight_count: 1 });
  const filtered = (status: string | null) => Array.from({ length: count }, (_, index) => `R${index + 1}`).filter(id => !status || item(id).status === status);
  await page.setViewportSize({ width: 1600, height: 1200 });
  await page.addInitScript(() => localStorage.setItem('airport-workbench:table:v1:routes:graph', JSON.stringify({ pageSize: 100, filters: { status: 'candidate' } })));
  await page.route('**/api/state', route => route.fulfill({ json: { graph_id: 'graph', revision: 1, flight_mode: true, edges: empty, nodes: empty, stand_clusters: [] } }));
  await page.route('**/api/routes?**', route => {
    const params = new URL(route.request().url()).searchParams;
    const ids = filtered(params.get('status'));
    const currentPage = Number(params.get('page') ?? 1);
    return route.fulfill({ json: { items: ids.slice((currentPage - 1) * 100, currentPage * 100).map(item), total: ids.length,
      page: currentPage, page_size: 100, total_pages: Math.ceil(ids.length / 100), current_graph_id: 'graph',
      status_counts: { candidate: count - statuses.size, verified: [...statuses.values()].filter(value => value === 'verified').length, rejected: 0 } } });
  });
  await page.route('**/api/route-selection?**', route => { const ids = filtered(new URL(route.request().url()).searchParams.get('status')); return route.fulfill({ json: { route_ids: ids, count: ids.length } }); });
  await page.route('**/api/routes/*/geometry', route => {
    const id = new URL(route.request().url()).pathname.split('/')[3]; reads.push(id);
    return route.fulfill({ json: { route: item(id), path: line } });
  });
  await page.route('**/api/routes/compact-batch', route => {
    const ids = route.request().postDataJSON().route_ids as string[]; batches.push(ids);
    return route.fulfill({ json: { items: ids.map(id => ({ route: item(id), edges: [] })) } });
  });
  await page.route('**/api/routes/*/flights?**', route => route.fulfill({ json: { items: [], total: 0 } }));
  await page.route(/\/api\/routes\/R[0-9]+$/, route => {
    const id = new URL(route.request().url()).pathname.split('/')[3];
    const body = route.request().postDataJSON();
    statuses.set(id, body.status);
    if (body.note !== undefined) notes.set(id, body.note);
    return route.fulfill({ json: item(id) });
  });
  const flight = { flight_key: 'F1', flight_id: 'F1', flight_number: 'F1', movement_type: 'departure',
    stand_position: '009', runway: '01', start_time: '2024-01-01T00:00:00Z', end_time: '2024-01-01T00:01:00Z',
    source: 'test', inconsistent_fields: [], point_count: 20, effective_point_count: 20, is_issue: false, od_candidates: [], match: { status: 'success' } };
  await page.route('**/api/flights?**', route => route.fulfill({ json: { items: [flight], total: 1, page: 1, total_pages: 1, page_size: 20, graph_id: 'graph', dataset_max_points: 20, stand_options: [], runway_options: [] } }));
  await page.route('**/api/flights/*/geometry', route => route.fulfill({ json: { flight_key: 'F1', flight_id: 'F1', flight: line, path: null, match: flight.match } }));
  await page.route('**/api/flight-selection?**', route => route.fulfill({ json: { flight_keys: ['F1'], count: 1 } }));
  await page.route('**/api/match-issues', route => route.fulfill({ json: { flight_keys: [], count: 0 } }));
  await page.goto('/tests/state-browser/harness.html?route-inspection');
  await expect(page.locator('tr[data-route-id]')).toHaveCount(Math.min(count, 100));
  await page.getByRole('button', { name: 'seed route canvas' }).click();
  return { batches, reads, statuses, item };
}

test('route table review retains the current row and camera while manual canvas stays unchanged', async ({ page }) => {
  await setup(page);
  const table = page.getByTestId('route-table');
  const rail = page.getByTestId('route-rail');
  await table.getByRole('button', { name: '巡检路径', exact: true }).click();
  await expect(page.getByTestId('route-current')).toHaveText('R1');
  await expect(page.getByTestId('route-layout')).toHaveText('map,routes');
  await expect(page.getByTestId('route-focus')).toHaveText('1');
  await expect(rail.locator('[data-route-id]')).toHaveCount(4);
  const renders = await page.getByTestId('route-map-renders').textContent();
  await table.getByPlaceholder('搜索机位、跑道、路径 ID 或备注…').fill('draft');
  await expect(page.getByTestId('route-map-renders')).toHaveText(renders!);
  await page.getByRole('button', { name: 'pan route camera' }).click();
  const camera = await page.getByTestId('route-camera').textContent();
  await page.getByRole('button', { name: 'pan route camera' }).focus();
  await page.keyboard.press('v');
  const row = table.locator('tr[data-route-id="R1"]');
  await expect(row).toContainText('已不符合筛选');
  await expect(row.getByRole('checkbox')).toBeDisabled();
  await expect(row).toHaveAttribute('data-current', 'true');
  await expect(page.getByTestId('route-focus')).toHaveText('1');
  await expect(page.getByTestId('route-camera')).toHaveText(camera!);
  await page.keyboard.press('x');
  await expect(row.getByRole('button', { name: '编辑路径 R1 状态' })).toContainText('异常');
  await expect(page.getByTestId('route-current')).toHaveText('R1');
  await expect(page.getByTestId('route-camera')).toHaveText(camera!);
  await row.getByRole('button', { name: '编辑路径 R1 备注' }).click();
  await page.getByPlaceholder('备注', { exact: true }).fill('继续核查');
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(row).toContainText('继续核查');
  await expect(page.getByTestId('route-focus')).toHaveText('1');
  await expect(page.getByTestId('route-camera')).toHaveText(camera!);
  await page.getByRole('button', { name: 'pan route camera' }).focus();
  await page.keyboard.press('ArrowDown');
  await expect(page.getByTestId('route-current')).toHaveText('R2');
  await table.locator('tr[data-route-id="R3"]').getByRole('cell').nth(2).click();
  await expect(page.getByTestId('route-current')).toHaveText('R3');
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('route-active')).toHaveText('false');
  await expect(page.getByTestId('route-manual')).toHaveText('BACKGROUND');
  await expect(page.getByTestId('route-manual-isolated')).toHaveText('BACKGROUND');
  await expect(page.getByTestId('route-visible')).toHaveText('BACKGROUND');
});

test('route page projection batches missing geometry, pins explicitly, pages and excludes flight inspection', async ({ page }) => {
  test.setTimeout(45_000);
  const { batches, reads } = await setup(page, 102);
  const table = page.getByTestId('route-table');
  const rail = page.getByTestId('route-rail');
  await rail.getByRole('tab', { name: /路径/ }).click();
  await rail.getByRole('button', { name: '表格巡检', exact: true }).click();
  await expect(page.getByTestId('route-current')).toHaveText('R1');
  await expect(page.getByTestId('route-focus')).toHaveText('1');
  await expect(rail.locator('[data-route-id]')).toHaveCount(100);
  const initialReads = reads.length;
  await rail.getByRole('button', { name: '全部', exact: true }).click();
  await expect.poll(() => batches.length).toBe(1);
  expect(batches[0]).toHaveLength(99);
  await expect.poll(async () => (await page.getByTestId('route-visible').textContent())!.split(',').length).toBe(100);
  expect(reads).toHaveLength(initialReads);
  await rail.locator('[data-route-id="R90"]').getByRole('button').first().click();
  await expect(page.getByTestId('route-visible')).toHaveText('R90');
  await rail.locator('[data-route-id="R90"]').getByRole('button', { name: /^加入地图/ }).click();
  await expect(page.getByTestId('route-manual')).toHaveText('BACKGROUND,R90');
  await expect(page.getByTestId('route-manual-isolated')).toHaveText('BACKGROUND');
  await expect(rail.locator('[data-route-id="R90"]').getByRole('button', { name: /^已加入地图/ })).toBeDisabled();
  await page.keyboard.press('l');
  await expect(page.getByTestId('route-inspected')).toHaveText('R90');
  await page.keyboard.press('f');
  await expect(page.getByTestId('route-comparison')).toHaveText('R90');
  await page.getByRole('button', { name: 'auto overlay routes' }).click();
  await page.keyboard.press('ArrowDown');
  await expect(page.getByTestId('route-inspected')).toHaveText('R91');
  await expect(page.getByTestId('route-comparison')).toHaveText('R91');
  await page.keyboard.press('PageDown');
  await expect(page.getByTestId('route-current')).toHaveText('R101');
  await expect(rail.locator('[data-route-id]')).toHaveCount(2);
  await rail.getByRole('button', { name: '上一页', exact: true }).click();
  await expect(page.getByTestId('route-current')).toHaveText('R1');
  await page.getByTestId('flight-table').getByRole('button', { name: '巡检航班', exact: true }).click();
  await expect(page.getByTestId('route-active')).toHaveText('false');
  await expect(page.getByTestId('flight-active')).toHaveText('true');
  await table.getByRole('button', { name: '巡检路径', exact: true }).click();
  await expect(page.getByTestId('flight-active')).toHaveText('false');
  await expect(page.getByTestId('route-active')).toHaveText('true');
  await table.getByRole('button', { name: '退出巡检', exact: true }).click();
  await expect(page.getByTestId('route-manual')).toHaveText('BACKGROUND,R90');
  await expect(page.getByTestId('route-manual-isolated')).toHaveText('BACKGROUND');
});


test('late review completion cannot retain an old row after changing pages', async ({ page }) => {
  test.setTimeout(30_000);
  const { statuses, item } = await setup(page, 102);
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  let started = false;
  await page.route(/\/api\/routes\/R1$/, async route => {
    started = true;
    await held;
    statuses.set('R1', 'verified');
    await route.fulfill({ json: item('R1') });
  });
  const table = page.getByTestId('route-table');
  const rail = page.getByTestId('route-rail');
  await table.getByRole('button', { name: '巡检路径', exact: true }).click();
  await expect(page.getByTestId('route-current')).toHaveText('R1');
  await page.keyboard.press('v');
  await expect.poll(() => started).toBe(true);
  await page.keyboard.press('PageDown');
  await expect(page.getByTestId('route-current')).toHaveText('R101');
  release();
  await expect(page.getByTestId('route-current')).toHaveText('R102');
  await expect(table.locator('tr[data-route-id="R1"]')).toHaveCount(0);
  await expect(rail.locator('[data-route-id="R1"]')).toHaveCount(0);
  await expect(page.getByTestId('route-manual')).toHaveText('BACKGROUND');
  await expect(page.getByTestId('route-manual-isolated')).toHaveText('BACKGROUND');
});
