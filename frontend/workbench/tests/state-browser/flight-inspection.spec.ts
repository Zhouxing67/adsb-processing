import { chooseMapSource } from './map-source';
import { expect, test } from '@playwright/test';

test('flight inspection shares table order and cursor, supports all 100 rows and pages without changing selection', async ({ page }) => {
  test.setTimeout(30_000);
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  let delayed = false;
  const batchKeys: string[][] = [];
  let geometryReads = 0;
  let stand = '009';
  const version = '2026-01-01T12:00:00Z';
  const submitted: unknown[] = [];
  const writes: unknown[] = [];
  await page.route('**/api/matches', route => {
    submitted.push(route.request().postDataJSON());
    return route.fulfill({ json: { queued_count: 1, task_id: 'test' } });
  });
  await page.route('**/api/od-backfill/preview', route => {
    const [key] = route.request().postDataJSON().flight_keys;
    return route.fulfill({ json: [{ flight_key: key, stand, runway: '01', decoded_stand: '017',
      match_updated_at: version, token: 'snapshot' }] });
  });
  await page.route('**/api/od-backfill', route => {
    writes.push(route.request().postDataJSON());
    return route.fulfill({ json: { updated: 1, skipped: 0, invalidated: 0, invalidated_keys: [], preserved: 1 } });
  });
  const empty = { type: 'FeatureCollection', features: [] };
  const item = (index: number) => ({
    flight_key: `K${index}`, flight_id: `F${index}`, flight_number: `F${index}`, movement_type: 'departure',
    stand_position: stand, runway: '01', start_time: '2024-01-01T00:00:00Z', end_time: '2024-01-01T00:01:00Z',
    source: 'test', inconsistent_fields: [], point_count: 20, effective_point_count: 20,
    is_issue: false, match: { status: 'success', diagnostics: null },
  });
  await page.addInitScript(() => localStorage.setItem('airport-workbench:table:v1:flights:graph', JSON.stringify({ pageSize: 100 })));
  await page.route('**/api/state', route => route.fulfill({ json: { flight_mode: true, graph_id: 'graph', revision: 1, stand_clusters: [], edges: empty, nodes: empty } }));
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
  await page.route('**/api/flights/geometry-batch', route => {
    const { flight_keys } = route.request().postDataJSON() as { flight_keys: string[] };
    batchKeys.push(flight_keys);
    return route.fulfill({ json: { items: flight_keys.map(key => ({
      flight_key: key, flight_id: key, trajectory: [[116, 40], [116.001, 40]], origin: [116, 40],
      path_edges: null, match: { status: 'success', updated_at: version },
    })) } });
  });
  await page.route('**/api/flights/K1?**', route => route.fulfill({ json: { summary: item(1), match: item(1).match } }));
  await page.route('**/api/flights/stands/batch', route => { stand = '010'; return route.fulfill({ json: { updated: 1, invalidated_keys: ['K1'] } }); });
  await page.route('**/api/flights/*/geometry', async route => {
    geometryReads++;
    const key = new URL(route.request().url()).pathname.split('/')[3];
    if (key === 'K102') { delayed = true; await held; }
    await route.fulfill({ json: { flight_key: key, flight_id: key, flight: { type: 'FeatureCollection', features: [{ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: [[116, 40], [116.001, 40]] } }] }, path: null, match: { status: 'success', updated_at: version } } });
  });
  await page.goto('/tests/state-browser/harness.html?flight-inspection');
  await page.getByRole('button', { name: 'add background' }).click();
  await expect(page.getByRole('row')).toHaveCount(101);
  await chooseMapSource(page, '航班', '跟随表格');
  const rail = page.getByTestId('inspection-rail');
  const tableRow = (key: string) => page.locator(`tr[data-flight-key="${key}"]`);
  const current = page.getByTestId('inspection-current');
  await page.route('**/api/flights/K2/surface?**', route => route.fulfill({ json: {
    graph_id: 'graph', timing: null, physical: null, candidate: null,
    relations: { track_role: 'secondary', shared_flight: 'CA1234', paired_flight: null },
  } }));
  await tableRow('K2').getByRole('button', { name: '地面详情' }).click();
  const dialog = page.getByRole('dialog', { name: '地面详情' });
  await expect(dialog.getByText('共轨从记录')).toBeVisible();
  await expect(dialog.getByText('CA1234')).toBeVisible();
  await dialog.getByRole('button', { name: '关闭地面详情' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(rail.locator('[data-flight-key="K2"]').getByRole('button', { name: '地面详情' })).toBeVisible();
  await expect(tableRow('K2')).toHaveAttribute('data-current', 'false');
  for (const width of [240, 304, 320, 336, 480]) {
    await rail.evaluate((element, value) => { element.style.width = `${value}px`; }, width);
    const card = rail.locator('[data-flight-key="K1"]');
    await expect(card).toBeVisible();
    if (width >= 320) {
      const path = await card.getByRole('switch', { name: /路径/ }).boundingBox();
      const details = await card.getByRole('button', { name: '地面详情' }).boundingBox();
      expect(Math.abs(path!.y - details!.y)).toBeLessThan(6);
    }
    const bounds = (await rail.boundingBox())!;
    for (const button of await card.getByRole('button').all()) {
      const box = (await button.boundingBox())!;
      expect(box.x).toBeGreaterThanOrEqual(bounds.x);
      expect(box.x + box.width).toBeLessThanOrEqual(bounds.x + bounds.width + 1);
    }
  }
  await rail.evaluate(element => { element.style.width = '260px'; });
  await expect(current).toHaveText('K1');
  await expect(page.getByTestId('focus-seq')).toHaveText('2');
  await expect(page.getByTestId('manual-keys')).toHaveText('BACKGROUND');
  const renders = await page.getByTestId('projection-renders').textContent();
  await page.getByRole('button', { name: 'unrelated render' }).click();
  await expect(page.getByTestId('projection-renders')).toHaveText(renders!);
  await page.getByRole('button', { name: 'pan camera' }).click();
  const camera = await page.getByTestId('camera').textContent();
  await expect(rail.getByRole('button', { name: '回填 OD' })).toBeEnabled();
  await page.keyboard.press('1');
  expect(submitted).toEqual([]);
  await expect(rail.getByRole('button', { name: '回填 OD' })).toBeEnabled();
  await page.keyboard.press('2');
  expect(writes).toEqual([]);
  await rail.getByRole('button', { name: '回填 OD', exact: true }).click();
  await expect.poll(() => writes).toEqual([{ field: 'both', targets: [{ flight_key: 'K1', token: 'snapshot' }] }]);
  await expect(current).toHaveText('K1');
  await expect(page.getByTestId('camera')).toHaveText(camera!);
  await rail.getByRole('button', { name: '修改 F1 机位', exact: true }).click();
  await page.getByRole('radio', { name: '空机位', exact: true }).click();
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect.poll(() => stand).toBe('010');
  await expect(page.getByRole('dialog', { name: '编辑 F1 机位' })).toHaveCount(0);
  await expect(page.getByTestId('focus-seq')).toHaveText('2');
  await expect(page.getByTestId('camera')).toHaveText(camera!);
  const reads = geometryReads;
  await rail.getByRole('button', { name: '全部', exact: true }).click();
  await expect.poll(() => batchKeys.length).toBe(1);
  expect(batchKeys[0]).toHaveLength(99);
  expect(batchKeys[0]).not.toContain('K1');
  await expect.poll(async () => (await page.getByTestId('visible-keys').textContent())!.split(',').length).toBe(100);
  expect(geometryReads).toBe(reads);
  await expect(page.getByTestId('manual-keys')).toHaveText('BACKGROUND');
  await rail.getByRole('button', { name: '90 F90', exact: true }).click();
  await expect(page.getByTestId('visible-keys')).toHaveText('K90');
  await chooseMapSource(page, '航班', '自选列表');
  await expect(page.getByTestId('manual-keys')).toHaveText('BACKGROUND');
  await tableRow('K90').getByRole('button', { name: '巡检此航班' }).click();
  await rail.getByRole('button', { name: '加入地图 F90', exact: true }).click();
  await expect(page.getByTestId('manual-keys')).toHaveText('BACKGROUND,K90');
  await chooseMapSource(page, '航班', '跟随表格');
  await expect(rail.getByRole('button', { name: '已加入地图 F90', exact: true })).toBeDisabled();
  await rail.getByRole('button', { name: '机位巡检修改', exact: true }).click();
  const focusBeforeLock = await page.getByTestId('focus-seq').textContent();
  await page.getByRole('button', { name: 'pan camera' }).click();
  const lockedCamera = await page.getByTestId('camera').textContent();
  await rail.getByRole('button', { name: '91 F91', exact: true }).click();
  await expect(current).toHaveText('K91');
  await expect(page.getByTestId('focus-seq')).toHaveText(focusBeforeLock!);
  await expect(page.getByTestId('camera')).toHaveText(lockedCamera!);
  await rail.getByRole('button', { name: '框选地图航班', exact: true }).click();
  await expect(page.getByTestId('inspection-isolated')).toHaveText('all');
  await expect.poll(async () => (await page.getByTestId('visible-keys').textContent())!.split(',').length).toBe(100);
  expect(batchKeys).toHaveLength(1);
  await rail.getByRole('button', { name: '退出机位巡检修改', exact: true }).click();
  await expect(page.getByTestId('inspection-layout')).toHaveText('map,flights');
  await expect(rail.locator('[data-flight-key]')).toHaveCount(100);
  await rail.getByRole('button', { name: /90 F90/ }).click();
  await expect(current).toHaveText('K90');
  await expect(tableRow('K90')).toHaveAttribute('data-current', 'true');
  await expect(page.getByTestId('inspection-isolated')).toHaveText('K90');
  await tableRow('K50').getByRole('checkbox').check();
  await expect(current).toHaveText('K90');
  await expect(page.getByText('已选 1 架次', { exact: true })).toBeVisible();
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
  await expect(page.getByText('已选 1 架次', { exact: true })).toBeVisible();
  await rail.getByRole('button', { name: /2 F102/ }).click();
  await expect.poll(() => delayed).toBe(true);
  await rail.getByRole('button', { name: /1 F101/ }).click();
  release();
  await expect(page.getByTestId('inspection-isolated')).toHaveText('K101');
  await page.getByRole('button', { name: 'filter B', exact: true }).click();
  await expect(current).toHaveText('K201');
  await expect(rail.locator('[data-flight-key]')).toHaveCount(1);
  await expect(page.getByText('已选 0 架次', { exact: true })).toBeVisible();
  await expect(page.getByTestId('inspection-background')).toHaveText('true');
  await chooseMapSource(page, '航班', '自选列表');
  await expect(rail.locator('[data-flight-key]')).toHaveCount(2);
  await expect(tableRow('K201')).toHaveCount(1);
  await expect(page.getByTestId('manual-keys')).toHaveText('BACKGROUND,K90');
});
