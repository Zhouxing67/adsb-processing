import { chooseMapSource } from './map-source';
import { expect, test, type Locator, type Page } from '@playwright/test';

const empty = { type: 'FeatureCollection', features: [] };
const line = { type: 'FeatureCollection', features: [{ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: [[116, 40], [116.001, 40]] } }] };
async function supportingFlights(page: Page, routeId: string, items: unknown[], total = items.length) {
  await page.route('**/api/flights?**', route => {
    const params = new URL(route.request().url()).searchParams;
    if (params.get('route_id') !== routeId) return route.fallback();
    const currentPage = Number(params.get('page') ?? 1);
    const size = Number(params.get('page_size') ?? 20);
    return route.fulfill({ json: { items: items.slice((currentPage - 1) * size, currentPage * size),
      total, page: total ? currentPage : 0, page_size: size, total_pages: Math.ceil(total / size) } });
  });
}
async function setup(page: Page, count = 4, flightCount = 2, matchStatus = 'success', issueKeys: string[] = [], mismatchedRoute?: string) {
  const statuses = new Map<string, string>();
  const notes = new Map<string, string | null>();
  const batches: string[][] = [];
  const reads: string[] = [];
  const flightBatches: string[][] = [];
  const item = (id: string) => ({ route_id: id, movement: 'departure', stand_ref: id === 'BACKGROUND' ? 'BG' : id.slice(1).padStart(3, '0'),
    runway_ref: '01', runway_interface_node: 'N', matches_current_graph: id !== mismatchedRoute, graph_id: 'graph',
    status: statuses.get(id) ?? 'candidate', note: notes.get(id) ?? null, total_length_m: 100, edge_count: 2, flight_count: 1 });
  const filtered = (status: string | null) => Array.from({ length: count }, (_, index) => `R${index + 1}`).filter(id => !status || item(id).status === status);
  await page.setViewportSize({ width: 1600, height: 1200 });
  await page.addInitScript(() => {
    localStorage.setItem('airport-workbench:table:v1:routes:graph', JSON.stringify({ pageSize: 100, filters: { status: 'candidate' } }));
    localStorage.setItem('airport-workbench:table:v1:flights:graph', JSON.stringify({ pageSize: 100 }));
  });
  await page.context().route('**/api/state', route => route.fulfill({ json: { graph_id: 'graph', revision: 1, flight_mode: true, node_count: 0, edge_count: 0, flight_count: flightCount, capabilities: { can_edit_graph: false }, edges: empty, nodes: empty, stand_clusters: [] } }));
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
  await page.route(/\/api\/routes\/R[0-9]+$/, route => {
    const id = new URL(route.request().url()).pathname.split('/')[3];
    const body = route.request().postDataJSON();
    statuses.set(id, body.status);
    if (body.note !== undefined) notes.set(id, body.note);
    return route.fulfill({ json: item(id) });
  });
  const flight = { flight_key: 'F1', flight_id: 'F1', flight_number: 'F1', movement_type: 'departure',
    stand_position: '009', runway: '01', start_time: '2024-01-01T00:00:00Z', end_time: '2024-01-01T00:01:00Z',
    source: 'test', inconsistent_fields: [], point_count: 20, effective_point_count: 20, is_issue: false, match: { status: matchStatus } };
  const flights = Array.from({ length: flightCount }, (_, index) => ({ ...flight, flight_key: `F${index + 1}`, flight_id: `F${index + 1}`, flight_number: `F${index + 1}` }));
  await page.route('**/api/flights?**', route => {
    if (new URL(route.request().url()).searchParams.has('route_id')) return route.fulfill({ json: { items: [], total: 0, page: 0, page_size: 20, total_pages: 0 } });
    return route.fulfill({ json: { items: flights, total: flightCount, page: 1, total_pages: 1, page_size: 100, graph_id: 'graph', dataset_max_points: 20, stand_options: [], runway_options: [] } });
  });
  await page.route('**/api/flights/*/geometry', route => route.fulfill({ json: { flight_key: 'F1', flight_id: 'F1', flight: line, path: line, match: flight.match } }));
  await page.route('**/api/flights/geometry-batch', route => {
    const keys = route.request().postDataJSON().flight_keys as string[]; flightBatches.push(keys);
    return route.fulfill({ json: { items: keys.map(key => ({ flight_key: key, flight_id: key,
      trajectory: [[116, 40], [116.001, 40]], origin: [116, 40], path_edges: null, match: flight.match })) } });
  });
  await page.route('**/api/flight-selection?**', route => route.fulfill({ json: { flight_keys: flights.map(item => item.flight_key), count: flightCount } }));
  await page.route('**/api/match-issues', route => route.fulfill({ json: { flight_keys: issueKeys, count: issueKeys.length } }));
  await page.goto('/tests/state-browser/harness.html?route-inspection');
  await expect(page.locator('tr[data-route-id]')).toHaveCount(Math.min(count, 100));
  await page.getByRole('button', { name: 'seed route canvas' }).click();
  return { batches, flightBatches, reads, statuses, item, flight };
}

for (const [status, action] of [['unmatched', '匹配'], ['failed', '重试'], ['success', '重新匹配']] as const) {
  test(`flight match actions share status labels for ${status}, independently of path geometry`, async ({ page }) => {
    const { flight } = await setup(page, 4, 2, status);
    await page.route('**/api/flights/*/geometry', route => route.fulfill({ json: {
      flight_key: 'F1', flight_id: 'F1', flight: line, path: null, match: flight.match,
    } }));
    await chooseMapSource(page, '航班', '跟随表格');
    const tableAction = page.getByTestId('flight-table').locator('tr[data-flight-key="F1"]').getByRole('button', { name: action, exact: true });
    await tableAction.hover();
    await expect(page.getByRole('tooltip', { name: action, exact: true })).toBeVisible();
    const railAction = page.getByTestId('route-rail').locator('[data-flight-key="F1"]').getByRole('button', { name: `${action} F1`, exact: true });
    await page.mouse.move(0, 0);
    await railAction.focus();
    await expect(page.getByRole('tooltip', { name: `${action} (M)`, exact: true })).toBeVisible();
    await railAction.click();
    await expect(page.getByRole('alertdialog', { name: '提交航班匹配' })).toBeVisible();
  });
}

test('focused rail tabs keep route and flight action shortcuts available', async ({ page }) => {
  await setup(page);
  const rail = page.getByTestId('route-rail');
  for (const source of ['跟随表格', '自选列表']) {
    await chooseMapSource(page, '路径', source);
    await page.keyboard.press('Home');
    const routeId = await page.getByTestId('route-current').textContent();
    await rail.getByRole('tab', { name: /路径/ }).click();
    await page.keyboard.press('l');
    await expect(page.getByTestId('route-inspected')).toBeEmpty();
    await page.keyboard.press('f');
    await expect(page.getByTestId('route-comparison')).toHaveText(routeId!);
    await page.keyboard.press('f');
    await expect(page.getByTestId('route-comparison')).not.toHaveText(routeId!);
  }
  await chooseMapSource(page, '航班', '跟随表格');
  await page.keyboard.press('Home');
  await rail.getByRole('tab', { name: /航班/ }).click();
  await page.keyboard.press('m');
  await expect(page.getByRole('alertdialog')).toBeVisible();
});

test('M confirms with Enter and S returns focus to the inspection item after closing', async ({ page }) => {
  const { flight } = await setup(page);
  await page.route('**/api/flights/stands/batch', route => route.fulfill({ json: { updated: 1, invalidated_keys: ['F1'] } }));
  await page.route('**/api/flights/F1?**', route => route.fulfill({ json: { summary: flight, match: flight.match } }));
  await chooseMapSource(page, '航班', '跟随表格');
  const trigger = page.getByTestId('route-rail').locator('[data-flight-key="F1"]').getByRole('button').first();
  await trigger.click();
  await page.keyboard.press('m');
  const confirm = page.getByRole('alertdialog', { name: '提交航班匹配' });
  await expect(confirm.getByRole('button', { name: '确认提交', exact: true })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(trigger).toBeFocused();
  await page.keyboard.press('m');
  await expect(confirm.getByRole('button', { name: '确认提交', exact: true })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(confirm).toHaveCount(0);
  await expect(trigger).toBeFocused();
  await page.keyboard.press('s');
  const editor = page.getByRole('dialog', { name: '编辑 F1 机位' });
  await expect(editor.getByRole('searchbox')).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(editor).toHaveCount(0);
  await expect(trigger).toBeFocused();
  await page.keyboard.press('s');
  await expect(editor.getByRole('searchbox')).toBeFocused();
  await editor.getByRole('radio', { name: '空机位', exact: true }).click();
  await editor.getByRole('button', { name: '保存', exact: true }).click();
  await expect(editor).toHaveCount(0);
  await expect(trigger).toBeFocused();
  await page.keyboard.press('ArrowDown');
  await expect(page.getByTestId('flight-current')).toHaveText('F2');
});

test('supporting flights filter requests admitted rows before paging', async ({ page }) => {
  const { flight } = await setup(page);
  await page.route('**/api/flights?**', route => {
    const params = new URL(route.request().url()).searchParams;
    if (params.get('route_id') !== 'R1') return route.fallback();
    const items = [{ ...flight, reference_reasons: [] }];
    const all = [...items, { ...flight, flight_id: 'F2', flight_key: 'F2', reference_reasons: ['coverage_gap'] }];
    const rows = params.get('reference_only') === 'true' && params.get('page') === '1' ? items : all;
    return route.fulfill({ json: { items: rows, total: rows.length, page: 1, page_size: 20, total_pages: 1 } });
  });
  await page.locator('tr[data-route-id="R1"]').getByTitle('支撑航班').click();
  const panel = page.locator('[data-shortcut-context="route-flights"]');
  await expect(panel.getByText('轨迹断档')).toBeVisible();
  await panel.getByText('参考样本', { exact: true }).click();
  await expect(panel.locator('tbody tr')).toHaveCount(1);
  await expect(panel.getByText('已准入')).toBeVisible();
  await expect(panel.getByRole('button', { name: '地面详情' })).toBeVisible();
  await panel.getByText('全部匹配', { exact: true }).click();
  await expect(panel.locator('tbody tr')).toHaveCount(2);
});

test('shared stem overlay, junction and return to the physical route preserve selection', async ({ page }) => {
  await setup(page);
  await page.route('**/api/path-parts?**', route => route.fulfill({ json: {
    graph_id: 'graph', stem_id: 's', junction_node: '42', junction: [116, 40],
    stem: [[115,40],[116,40]], link_id: 'a',
    links: { a: [[116,40],[117,40]], b: [[116,40],[116,41]] },
  } }));
  await chooseMapSource(page, '路径', '跟随表格');
  const rail = page.getByTestId('route-rail');
  const overlay = page.getByTestId('route-parts');
  await rail.evaluate(element => { element.style.width = 'var(--traffic-sidebar-min-width)'; });
  await expect(rail).toHaveCSS('width', '320px');
  const modes = rail.getByRole('group', { name: '路径分段' });
  await expect(modes).toBeVisible();
  expect(await modes.evaluate(element => element.scrollWidth <= element.clientWidth &&
    new Set(Array.from(element.children, item => item.getBoundingClientRect().top)).size === 1)).toBe(true);
  await rail.getByText('共享主段', { exact: true }).click();
  await expect(overlay).toHaveText('LineString,LineString,LineString,Point');
  await rail.getByRole('button', { name: '隐藏接点 42' }).click();
  await expect(overlay).toHaveText('LineString,LineString,LineString');
  await rail.getByText('连接段', { exact: true }).click();
  await expect(overlay).toHaveText('LineString');
  await rail.getByText('完整路径', { exact: true }).click();
  await expect(overlay).toHaveText('');
  await expect(page.getByTestId('route-current')).toHaveText('R1');
});

test('route table review retains the current row and camera while manual canvas stays unchanged', async ({ page }) => {
  await setup(page);
  const table = page.getByTestId('route-table');
  const rail = page.getByTestId('route-rail');
  await chooseMapSource(page, '路径', '跟随表格');
  await expect(page.getByTestId('route-current')).toHaveText('R1');
  await expect(page.getByTestId('route-layout')).toHaveText('map,routes');
  await expect(page.getByTestId('route-focus')).toHaveText('2');
  await expect(rail.locator('[data-route-id]')).toHaveCount(4);
  const renders = await page.getByTestId('route-map-renders').textContent();
  await table.getByPlaceholder('搜索机位、跑道、跑道口、路径 ID 或备注…').fill('draft');
  await expect(page.getByTestId('route-map-renders')).toHaveText(renders!);
  await page.getByRole('button', { name: 'pan route camera' }).click();
  const camera = await page.getByTestId('route-camera').textContent();
  await page.getByRole('button', { name: 'pan route camera' }).focus();
  await page.keyboard.press('v');
  const row = table.locator('tr[data-route-id="R1"]');
  await expect(row).toContainText('暂留');
  await expect(row.getByRole('checkbox')).toBeDisabled();
  await expect(row).toHaveAttribute('data-current', 'true');
  await expect(page.getByTestId('route-focus')).toHaveText('2');
  await expect(page.getByTestId('route-camera')).toHaveText(camera!);
  await page.keyboard.press('x');
  await expect(row.getByRole('button', { name: '编辑路径 R1 状态' })).toContainText('已拒绝');
  await expect(page.getByTestId('route-current')).toHaveText('R1');
  await expect(page.getByTestId('route-camera')).toHaveText(camera!);
  await row.getByRole('button', { name: '编辑路径 R1 备注' }).click();
  await page.getByPlaceholder('备注', { exact: true }).fill('继续核查');
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(row).toContainText('继续核查');
  await expect(page.getByTestId('route-focus')).toHaveText('2');
  await expect(page.getByTestId('route-camera')).toHaveText(camera!);
  await page.getByRole('button', { name: 'pan route camera' }).focus();
  await page.keyboard.press('ArrowDown');
  await expect(page.getByTestId('route-current')).toHaveText('R2');
  await table.locator('tr[data-route-id="R3"]').getByRole('cell').nth(2).click();
  await expect(page.getByTestId('route-current')).toHaveText('R3');
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('route-active')).toHaveText('true');
  await chooseMapSource(page, '路径', '自选列表');
  await expect(page.getByTestId('route-manual')).toHaveText('BACKGROUND');
  await expect(page.getByTestId('route-visible')).toHaveText('BACKGROUND');
});

test('route projection batches missing geometry, switches sources and keeps the other domain source', async ({ page }) => {
  test.setTimeout(90_000);
  const { batches, reads } = await setup(page, 102);
  const rail = page.getByTestId('route-rail');
  await rail.getByRole('tab', { name: /路径/ }).click();
  await chooseMapSource(page, '路径', '跟随表格');
  await expect(page.getByTestId('route-current')).toHaveText('R1');
  await expect(page.getByTestId('route-focus')).toHaveText('2');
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
  await chooseMapSource(page, '路径', '跟随表格');
  await expect(rail.locator('[data-route-id="R90"]').getByRole('button', { name: /^已加入地图/ })).toBeDisabled();
  await page.locator('.route-library-panel').focus();
  await page.keyboard.press('Enter');
  await expect(page.getByTestId('route-inspected')).toHaveText('R90');
  await page.keyboard.press('f');
  await expect(page.getByTestId('route-comparison')).toHaveText('R90');
  await page.getByRole('button', { name: 'auto overlay routes' }).click();
  await page.keyboard.press('ArrowRight');
  await expect(page.getByTestId('route-inspected')).toHaveText('R91');
  await expect(page.getByTestId('route-comparison')).toHaveText('R91');
  await page.keyboard.press('Escape');
  await page.keyboard.press('PageDown');
  await expect(page.getByTestId('route-current')).toHaveText('R101');
  await expect(rail.locator('[data-route-id]')).toHaveCount(2);
  await rail.getByRole('button', { name: '上一页', exact: true }).click();
  await expect(page.getByTestId('route-current')).toHaveText('R1');
  await chooseMapSource(page, '航班', '跟随表格');
  await expect(page.getByTestId('route-active')).toHaveText('true');
  await expect(page.getByTestId('flight-active')).toHaveText('true');
  await chooseMapSource(page, '路径', '跟随表格');
  await expect(page.getByTestId('flight-active')).toHaveText('true');
  await expect(page.getByTestId('route-active')).toHaveText('true');
  await chooseMapSource(page, '路径', '自选列表');
  await expect(page.getByTestId('route-manual')).toHaveText('BACKGROUND,R90');
  await chooseMapSource(page, '路径', '跟随表格');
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
  await chooseMapSource(page, '路径', '跟随表格');
  await expect(page.getByTestId('route-current')).toHaveText('R1');
  await page.keyboard.press('v');
  await expect.poll(() => started).toBe(true);
  await page.keyboard.press('Escape');
  await page.keyboard.press('PageDown');
  await expect(page.getByTestId('route-current')).toHaveText('R101');
  release();
  await expect(page.getByTestId('route-current')).toHaveText('R101');
  await expect(table.locator('tr[data-route-id="R101"]')).toContainText('暂留');
  await expect(table.locator('tr[data-route-id="R1"]')).toHaveCount(0);
  await expect(rail.locator('[data-route-id="R1"]')).toHaveCount(0);
  await expect(page.getByTestId('route-manual')).toHaveText('BACKGROUND');
});


test('workspace shortcuts survive a hidden rail, protect inputs and help, and advance only after successful review', async ({ page }) => {
  const { statuses } = await setup(page);
  const table = page.getByTestId('route-table');
  await chooseMapSource(page, '路径', '跟随表格');
  await expect(page.getByTestId('route-current')).toHaveText('R1');
  const rail = page.getByTestId('route-rail');
  await rail.getByRole('tab', { name: /航班/ }).focus();
  await page.keyboard.press('ArrowRight');
  await expect(rail.getByRole('tab', { name: /路径/ })).toBeFocused();
  await expect(page.getByTestId('route-current')).toHaveText('R1');
  await table.locator('tr[data-route-id="R1"]').getByRole('cell').nth(2).click();
  await page.getByRole('button', { name: 'toggle test rail' }).click();
  await page.keyboard.press('ArrowDown');
  await expect(page.getByTestId('route-current')).toHaveText('R2');
  await page.keyboard.press('End');
  await expect(page.getByTestId('route-current')).toHaveText('R4');
  await page.keyboard.press('Home');
  await expect(page.getByTestId('route-current')).toHaveText('R1');
  await page.keyboard.press('a');
  await expect(page.getByTestId('route-visible')).toHaveText('R1');
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('route-visible')).toHaveText('R1,R2,R3,R4');
  await page.keyboard.press('ArrowDown');
  await expect(page.getByTestId('route-visible')).toHaveText('R1');
  await page.keyboard.press('p');
  await expect(page.getByTestId('route-manual')).toHaveText('BACKGROUND,R1');
  await chooseMapSource(page, '路径', '跟随表格');
  await page.keyboard.press('/');
  const search = table.getByPlaceholder('搜索机位、跑道、跑道口、路径 ID 或备注…');
  await expect(search).toBeFocused();
  await search.fill('vx');
  expect(statuses.size).toBe(0);
  await search.evaluate(element => element.blur());
  await page.keyboard.press('?');
  const help = page.getByRole('alertdialog', { name: '快捷键' });
  await expect(help).toBeVisible();
  await help.screenshot({ path: test.info().outputPath('shortcut-help.png') });
  await expect(help.getByText('通过并下一条', { exact: true })).toBeVisible();
  await page.keyboard.press('v');
  expect(statuses.size).toBe(0);
  await page.keyboard.press('Escape');
  await expect(help).toHaveCount(0);
  await expect(page.getByTestId('route-active')).toHaveText('true');
  await page.keyboard.press('Shift+v');
  await expect(page.getByTestId('route-current')).toHaveText('R2');
  expect(statuses.get('R1')).toBe('verified');
  await page.keyboard.press('Shift+x');
  await expect(page.getByTestId('route-current')).toHaveText('R3');
  expect(statuses.get('R2')).toBe('rejected');
  await page.route(/\/api\/routes\/R3$/, route => route.fulfill({ status: 503, json: {} }));
  await page.keyboard.press('Shift+v');
  await expect(page.getByTestId('shortcut-error')).toContainText('请求失败');
  await expect(page.getByTestId('route-current')).toHaveText('R3');
});

test('support arrows stay on the current page and only page keys change pages', async ({ page }) => {
  test.setTimeout(60_000);
  await setup(page, 101);
  await page.locator('tr[data-route-id="R100"]').getByTitle('支撑航班').click();
  const child = page.locator('[data-shortcut-context="route-flights"]');
  await expect(child.getByRole('button', { name: '下一条路径' })).toBeDisabled();
  await page.keyboard.press('ArrowRight');
  await expect(child.getByTitle('R100', { exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  await page.keyboard.press('PageDown');
  await expect(page.getByTestId('route-current')).toHaveText('R101');
  await page.keyboard.press('Enter');
  await expect(child.getByRole('button', { name: '上一条路径' })).toBeDisabled();
  await page.keyboard.press('ArrowLeft');
  await expect(child.getByTitle('R101', { exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  await page.keyboard.press('PageUp');
  await expect(page.getByTestId('route-current')).toHaveText('R1');
});

test('subview headers and actions fit the pane and UTC dates stay unambiguous', async ({ page }) => {
  const { flight } = await setup(page);
  await supportingFlights(page, 'R1', Array.from({ length: 8 }, (_, index) => ({
    ...flight, flight_key: 'CA' + (1648 + index), flight_number: 'CA' + (1648 + index),
  })));
  await page.route('**/api/flights/CA1648?**', route => {
    const raw = new URL(route.request().url()).searchParams.get('all_fields') === 'true';
    const observations = Array.from({ length: 8 }, (_, i) => ({
      observation_id: String(i + 1), record_index: i, record_count: 1,
      timestamp: (raw && i === 0 ? '2024-10-14' : '2024-10-15') + 'T15:40:1' + i + '.042Z',
      longitude: 116.6151 + i / 10000, latitude: 40.0596, altitude: 0, groundspeed: 9, track: 182, vertical_rate: -64,
    }));
    return route.fulfill({ json: {
      summary: { ...flight, flight_number: 'CA1648' }, match: { ...flight.match,
        diagnostics: { stage: 'trajectory', phase1_result: 'accepted', conflicts: [] } },
      all_fields: raw, observation_total: observations.length, observations,
      observation_columns: Object.keys(observations[0]).slice(1),
    } });
  });
  await page.goto('/');
  await page.getByRole('navigation', { name: '航班主视图' }).getByRole('button', { name: '路径库' }).click();
  await page.locator('tr[data-route-id="R1"]').getByTitle('支撑航班').click();
  const support = page.locator('[data-shortcut-context="route-flights"]');
  await expect(support.locator('tbody tr')).toHaveCount(8);
  const checkPane = async (pane: Locator, name: string) => {
    for (const width of [1100, 320]) {
      await pane.evaluate((el, value) => { el.style.width = value + 'px'; }, width);
      await expect.poll(() => pane.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
      await pane.screenshot({ path: test.info().outputPath(name + '-' + width + '.png') });
    }
  };
  await checkPane(support, 'support');
  const firstCount = support.getByTitle('查看观测记录').first();
  await expect(firstCount).toBeInViewport({ ratio: 1 });
  await firstCount.click();
  const view = page.locator('.observations-view');
  await expect(view.locator('header time')).toHaveText('2024-10-15');
  await expect(view.locator('tbody tr').first()).toContainText('15:40:10.042');
  await expect(view.locator('tbody')).not.toContainText('2024-10-15');
  await view.locator('tbody tr').nth(2).click();
  await checkPane(view, 'observations');
  await expect(view.getByRole('spinbutton', { name: '目标位置' })).toBeInViewport({ ratio: 1 });
  await expect(view.getByRole('button', { name: '有效观测点' })).toHaveAttribute('aria-pressed', 'true');
  await view.getByRole('button', { name: '全部观测点' }).click();
  await expect(view.getByRole('button', { name: '全部观测点' })).toHaveAttribute('aria-pressed', 'true');
  await expect(view.locator('header time')).toHaveCount(0);
  await expect(view.locator('tbody')).toContainText('2024-10-14 15:40:10.042');
  await expect(view.locator('tbody')).toContainText('2024-10-15 15:40:11.042');
});

test('support observations return to the same route in the main workspace', async ({ page }) => {
  const { flight, statuses } = await setup(page);
  await supportingFlights(page, 'R1', [flight]);
  await page.route('**/api/flights/F1?**', route => route.fulfill({ json: {
    summary: flight, match: flight.match, all_fields: false, observation_total: 1,
    observation_columns: ['record_index', 'timestamp'],
    observations: [{ observation_id: '1', record_index: 0, longitude: 116, latitude: 40, timestamp: flight.start_time }],
  } }));
  await page.goto('/');
  const nav = page.getByRole('navigation', { name: '航班主视图' });
  const tab = (name: string) => nav.getByRole('button', { name, exact: true });
  await tab('路径库').click();
  const row = page.locator('tr[data-route-id="R1"]');
  await row.getByTitle('支撑航班').click();
  const child = page.locator('[data-shortcut-context="route-flights"]');
  const splitter = page.getByTestId('workspace-split-handle');
  await expect(splitter).toHaveCount(0);
  const counts = child.getByTitle('查看观测记录');
  await expect(counts).toHaveText(['20', '20']);
  await expect(child.locator('.table-actions').getByRole('button', { name: '查看观测记录' })).toHaveCount(0);
  await counts.first().click();
  const point = page.locator('.observations-view tbody tr').first();
  await expect(point).toBeVisible();
  await page.keyboard.press('v');
  await expect.poll(() => statuses.get('R1')).toBe('verified');
  await page.keyboard.press('ArrowDown');
  await expect(point).toHaveAttribute('data-current', 'true');
  await page.keyboard.press('Escape');
  await expect(child).toBeFocused();
  await page.keyboard.press('Home');
  await page.keyboard.press('Enter');
  await expect(point).toBeVisible();
  await page.keyboard.press('ArrowRight');
  await expect(child.getByTitle('R2', { exact: true })).toBeVisible();
  await page.keyboard.press('ArrowLeft');
  await expect(child.getByTitle('R1', { exact: true })).toBeVisible();
  await tab('航班').click();
  await expect(child).toBeHidden();
  await tab('路径库').click();
  await expect(child).toBeVisible();
  await child.getByRole('button', { name: '定位路径', exact: true }).click();
  await expect(splitter).toBeVisible();
  await expect(child).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(row).toBeVisible();
  await expect(page.locator('.route-library-panel')).toBeFocused();
});

test('support subview follows the parent cursor, reviews and returns without changing flight selection', async ({ page }) => {
  const { flight, statuses } = await setup(page);
  await supportingFlights(page, 'R2', [flight, { ...flight, flight_key: 'F2', flight_id: 'F2', effective_point_count: 0 }]);
  await supportingFlights(page, 'R3', [flight]);
  const table = page.getByTestId('route-table');
  const row = table.locator('tr[data-route-id="R2"]');
  const panel = table.locator('[data-shortcut-context="route-flights"]');
  const flightKey = await page.getByTestId('flight-current').textContent();
  await row.getByRole('checkbox').check();
  await row.getByTitle('支撑航班').click();
  await expect(row).toBeHidden();
  await expect(panel.locator('tr[data-flight-key]')).toHaveCount(2);
  const zero = panel.locator('tr[data-flight-key="F2"]').getByRole('cell', { name: '0', exact: true });
  await expect(zero).toBeVisible();
  await expect(zero.getByRole('button')).toHaveCount(0);
  await panel.getByRole('heading', { name: '支撑航班' }).click();
  await page.keyboard.press('ArrowDown');
  await expect(page.getByTestId('comparison-selected')).toHaveText('F1');
  await page.keyboard.press('ArrowDown');
  await expect(page.getByTestId('comparison-selected')).toHaveText('F2');
  await expect(page.getByTestId('category-comparisons')).toHaveText('F2');
  await page.keyboard.press('ArrowUp');
  await expect(page.getByTestId('comparison-selected')).toHaveText('F1');
  await page.keyboard.press('ArrowRight');
  await expect(page.getByTestId('route-inspected')).toHaveText('R3');
  await panel.getByRole('button', { name: '更多操作' }).click();
  await expect(page.getByRole('dialog').getByRole('button', { name: '通过', exact: true })).toBeEnabled();
  await page.getByRole('dialog').getByRole('button', { name: '通过', exact: true }).click();
  await expect.poll(() => statuses.get('R3')).toBe('verified');
  await panel.getByRole('button', { name: '上一条路径' }).click();
  await expect(page.getByTestId('route-inspected')).toHaveText('R2');
  await panel.getByRole('button', { name: '更多操作' }).click();
  await page.getByRole('dialog').getByRole('button', { name: '拒绝', exact: true }).click();
  await expect.poll(() => statuses.get('R2')).toBe('rejected');
  await expect(panel).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(panel).toHaveCount(0);
  await expect(table.locator('tr[data-route-id="R2"]')).toBeVisible();
  await expect(page.getByTestId('flight-current')).toHaveText(flightKey!);
  await expect(page.getByTestId('flight-manual')).toBeEmpty();
});

test('support-flight button and F share a non-pinning action, including in the related panel', async ({ page }) => {
  const { flight } = await setup(page);
  await supportingFlights(page, 'R1', [flight]);
  await chooseMapSource(page, '路径', '跟随表格');
  await expect(page.getByTestId('route-current')).toHaveText('R1');
  await page.locator('.route-library-panel').focus();
  await page.keyboard.press('Enter');
  const related = page.getByTestId('route-table').locator('[data-shortcut-context="route-flights"]');
  await expect(related.getByRole('button', { name: '比对全部（1）', exact: true })).toBeEnabled();
  await related.getByRole('button', { name: '比对全部（1）', exact: true }).click();
  await expect(page.getByTestId('route-comparison')).toHaveText('R1');
  await expect(page.getByTestId('route-manual')).toHaveText('BACKGROUND');
  await page.keyboard.press('f');
  await expect(page.getByTestId('route-comparison')).toBeEmpty();
  await expect(page.getByTestId('route-manual')).toHaveText('BACKGROUND');
});

test('OD preview is requested only while the flight panel is mounted', async ({ page }) => {
  await setup(page);
  const previews: string[] = [];
  const completed: string[] = [];
  // StrictMode can abort an initial fetch and remount the panel.
  page.on('requestfinished', request => {
    if (request.url().endsWith('/api/od-backfill/preview')) completed.push(...request.postDataJSON().flight_keys);
  });
  await page.route('**/api/od-backfill/preview', route => {
    previews.push(...route.request().postDataJSON().flight_keys);
    return route.fulfill({ json: [] });
  });
  await chooseMapSource(page, '航班', '跟随表格');
  await expect.poll(() => completed).toEqual(['F1']);
  const toggle = page.getByRole('button', { name: 'toggle test rail' });
  await toggle.click();
  await page.locator('#flight-sheet').focus();
  await page.keyboard.press('ArrowRight');
  await expect(page.getByTestId('flight-current')).toHaveText('F2');
  await expect(page.getByTestId('flight-trajectory')).toHaveText('true');
  expect(previews).not.toContain('F2');
  await toggle.click();
  await expect.poll(() => completed).toEqual(['F1', 'F2']);
});

test('flight shortcuts pin, toggle geometry, edit stands, and separate marking from advancing', async ({ page }) => {
  const { flight } = await setup(page);
  await page.route('**/api/flights/stands/batch', route => { flight.stand_position = ''; return route.fulfill({ json: { updated: 1, invalidated_keys: ['F1'] } }); });
  await page.route('**/api/flights/F1?**', route => route.fulfill({ json: { summary: flight, match: flight.match } }));
  const table = page.getByTestId('flight-table');
  await chooseMapSource(page, '航班', '跟随表格');
  await expect(page.getByTestId('flight-current')).toHaveText('F1');
  await expect(page.getByTestId('flight-trajectory')).toHaveText('true');
  await page.keyboard.press('t');
  await expect(page.getByTestId('flight-trajectory')).toHaveText('false');
  await page.keyboard.press('r');
  await expect(page.getByTestId('flight-path')).toHaveText('false');
  await page.keyboard.press('p');
  await expect(page.getByTestId('flight-manual')).toHaveText('F1');
  const focus = Number(await page.getByTestId('flight-focus').textContent());
  await page.keyboard.press('c');
  await expect(page.getByTestId('flight-focus')).toHaveText(String(focus + 1));
  await page.keyboard.press('m');
  await expect(page.getByRole('alertdialog', { name: '提交航班匹配' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('alertdialog', { name: '提交航班匹配' })).toHaveCount(0);
  await expect(page.getByTestId('route-rail').getByRole('button', { name: '跟随表格', exact: true })).toBeFocused();
  await expect(page.getByTestId('flight-active')).toHaveText('false');
  await page.keyboard.press('s');
  const editor = page.getByRole('dialog', { name: '编辑 F1 机位' });
  await expect(editor).toBeVisible();
  await editor.getByRole('radio', { name: '空机位', exact: true }).click();
  await editor.getByRole('button', { name: '保存', exact: true }).click();
  await expect(editor).toHaveCount(0);
  await page.getByTestId('route-rail').getByRole('button', { name: '机位巡检修改', exact: true }).click();
  await chooseMapSource(page, '航班', '跟随表格');
  // Space on a button remains a native activation; queue marking requires the inspection background.
  await table.locator('tr[data-flight-key="F1"]').getByRole('cell').nth(2).click();
  await page.keyboard.press('Space');
  await expect(page.getByTestId('flight-queued')).toHaveText('F1');
  await expect(page.getByTestId('flight-current')).toHaveText('F1');
  await page.keyboard.press('Shift+Space');
  await expect(page.getByTestId('flight-current')).toHaveText('F2');
  await expect(page.getByTestId('flight-queued')).toHaveText('F1');
});


test('review-and-next does not advance after navigating away and returning to the same route', async ({ page }) => {
  const { statuses, item } = await setup(page);
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  let started = false;
  await page.route(/\/api\/routes\/R1$/, async route => {
    started = true;
    await held;
    statuses.set('R1', 'verified');
    await route.fulfill({ json: item('R1') });
  });
  await chooseMapSource(page, '路径', '跟随表格');
  await expect(page.getByTestId('route-current')).toHaveText('R1');
  await page.keyboard.press('Shift+v');
  await expect.poll(() => started).toBe(true);
  await page.keyboard.press('ArrowDown');
  await expect(page.getByTestId('route-current')).toHaveText('R2');
  await page.keyboard.press('ArrowUp');
  await expect(page.getByTestId('route-current')).toHaveText('R1');
  release();
  await expect(page.getByTestId('route-table').locator('tr[data-route-id="R1"]')).toContainText('暂留');
  await expect(page.getByTestId('route-current')).toHaveText('R1');
});


test('Shift+P appends each page including retained rows without replacing maps or changing selection', async ({ page }) => {
  const { batches, flightBatches } = await setup(page);
  await page.getByRole('button', { name: 'seed page pins' }).click();
  const routeMeta = await page.getByTestId('route-existing-meta').textContent();
  const flightMeta = await page.getByTestId('flight-existing-meta').textContent();
  const routes = page.getByTestId('route-table');
  const routeRow = (key: string) => routes.locator(`tr[data-route-id="${key}"]`);
  await routeRow('R3').getByRole('checkbox').check();
  await chooseMapSource(page, '路径', '跟随表格');
  await routeRow('R1').getByRole('cell').nth(2).click();
  await expect(page.getByTestId('route-current')).toHaveText('R1');
  await page.keyboard.press('v');
  await expect(routeRow('R1')).toContainText('暂留');
  await page.keyboard.press('Shift+p');
  await expect(page.getByTestId('route-manual')).toHaveText('BACKGROUND,R2,R1,R3,R4');
  expect(batches).toHaveLength(1);
  expect(batches[0]).toEqual(['R1', 'R3', 'R4']);
  await expect(page.getByTestId('route-existing-meta')).toHaveText(routeMeta!);
  await expect(routeRow('R3').getByRole('checkbox')).toBeChecked();
  await expect(routeRow('R4').getByRole('checkbox')).not.toBeChecked();
  await page.keyboard.press('Shift+p');
  expect(batches).toHaveLength(1);
  // The other table supports page append without entering inspection.
  const flights = page.getByTestId('flight-table');
  const flightRow = flights.locator('tr[data-flight-key="F2"]');
  await flightRow.getByRole('checkbox').check();
  await flightRow.getByRole('cell').nth(2).click();
  await page.keyboard.press('Shift+p');
  await expect(page.getByTestId('flight-manual')).toHaveText('BACKGROUND,F1,F2');
  expect(flightBatches.flat()).toContain('F2');
  expect(flightBatches.flat().filter(key => key === 'F2')).toHaveLength(1);
  const batchCount = flightBatches.length;
  await expect(page.getByTestId('flight-existing-meta')).toHaveText(flightMeta!);
  await expect(flightRow.getByRole('checkbox')).toBeChecked();
  await page.keyboard.press('Shift+p');
  expect(flightBatches).toHaveLength(batchCount);
  await page.keyboard.press('?');
  const help = page.getByRole('alertdialog', { name: '快捷键' });
  await help.getByRole('button', { name: '全部', exact: true }).click();
  await expect(help.getByText('本页追加到地图', { exact: true })).toBeVisible();
  await expect(help.getByText('Shift+P', { exact: true })).toBeVisible();
});

for (const table of ['route', 'flight'] as const) {
  test(`${table} Shift+P confirms the missing page items, cancels safely, and blocks duplicate loading`, async ({ page }) => {
    test.setTimeout(table === 'flight' ? 90_000 : 45_000);
    await setup(page, table === 'route' ? 100 : 4, table === 'flight' ? 100 : 2);
    await page.getByRole('button', { name: 'seed page pins' }).click();
    const meta = await page.getByTestId(`${table}-existing-meta`).textContent();
    const panel = page.getByTestId(`${table}-table`);
    const row = panel.locator(table === 'route' ? 'tr[data-route-id="R3"]' : 'tr[data-flight-key="F2"]');
    await row.getByRole('checkbox').check();
    await row.getByRole('cell').nth(2).click();
    let release!: () => void;
    const held = new Promise<void>(resolve => { release = resolve; });
    const requests: string[][] = [];
    await page.route(table === 'route' ? '**/api/routes/compact-batch' : '**/api/flights/geometry-batch', async route => {
      const body = route.request().postDataJSON();
      requests.push(table === 'route' ? body.route_ids : body.flight_keys);
      await held;
      await route.fallback();
    });
    await page.keyboard.press('Shift+p');
    const confirm = page.getByRole('alertdialog', { name: '批量加入地图' });
    await expect(confirm).toContainText(table === 'route' ? '99 条' : '99 架次');
    expect(requests).toHaveLength(0);
    await confirm.getByRole('button', { name: '取消', exact: true }).click();
    await expect(page.getByTestId(`${table}-manual`)).toHaveText(table === 'route' ? 'BACKGROUND,R2' : 'BACKGROUND,F1');
    await expect(row.getByRole('checkbox')).toBeChecked();
    await page.keyboard.press('Shift+p');
    await confirm.getByRole('button', { name: '继续加入', exact: true }).click();
    await expect.poll(() => requests.length).toBe(1);
    expect(requests[0]).toHaveLength(99);
    expect(requests[0]).not.toContain(table === 'route' ? 'R2' : 'F1');
    await page.keyboard.press('Shift+p');
    await expect(confirm).toHaveCount(0);
    expect(requests).toHaveLength(1);
    release();
    await expect.poll(async () => (await page.getByTestId(`${table}-manual`).textContent())!.split(',').length,
      { timeout: table === 'flight' ? 20_000 : 5_000 }).toBe(101);
    await expect(row.getByRole('checkbox')).toBeChecked();
    await expect(page.getByTestId(`${table}-existing-meta`)).toHaveText(meta!);
  });
}


test('category display preserves canvas metadata, isolation, comparison and camera', async ({ page }) => {
  const { flight } = await setup(page);
  await supportingFlights(page, 'R2', [flight]);
  await page.getByRole('button', { name: 'seed page pins' }).click();
  const rail = page.getByTestId('route-rail');
  await chooseMapSource(page, '路径', '跟随表格');
  await page.getByTestId('route-table').locator('tr[data-route-id="R1"]').getByRole('cell').nth(2).click();
  await page.getByRole('button', { name: 'auto overlay routes' }).click();
  await page.getByRole('button', { name: 'pan route camera' }).focus();
  await page.keyboard.press('ArrowDown');
  await expect(page.getByTestId('category-comparisons')).not.toBeEmpty();
  await page.getByRole('button', { name: 'pan route camera' }).click();
  const camera = await page.getByTestId('route-camera').textContent();
  const routeMeta = await page.getByTestId('route-existing-meta').textContent();
  const flightMeta = await page.getByTestId('flight-existing-meta').textContent();
  const routes = await page.getByTestId('category-routes').textContent();
  await expect(page.getByTestId('category-flights')).toBeEmpty();
  const order = (await page.getByTestId('traffic-layer-order').textContent())!.split(',');
  expect(order).toContain('traffic-match-paths');
  expect(order.indexOf('traffic-comparison-trajectories')).toBeGreaterThan(order.indexOf('traffic-match-paths'));
  await rail.getByRole('tab', { name: '航班' }).click();
  await expect(page.getByTestId('category-routes')).toBeEmpty();
  await expect(page.getByTestId('category-comparisons')).toBeEmpty();
  await expect(page.getByTestId('category-flights')).toHaveText('BACKGROUND');
  await rail.getByRole('tab', { name: '图层' }).click();
  await expect(page.getByTestId('category-flights')).toBeEmpty();
  await expect(rail.getByRole('checkbox', { name: '仅显示当前页签轨迹/路径' })).toBeChecked();
  await rail.getByRole('checkbox', { name: '仅显示当前页签轨迹/路径' }).uncheck();
  await expect(page.getByTestId('category-flights')).toHaveText('BACKGROUND');
  await expect(page.getByTestId('category-routes')).toHaveText(routes!);
  await expect(page.getByTestId('category-comparisons')).not.toBeEmpty();
  await rail.getByRole('checkbox', { name: '仅显示当前页签轨迹/路径' }).check();
  await rail.getByRole('tab', { name: '路径' }).click();
  await expect(page.getByTestId('category-routes')).toHaveText(routes!);
  await expect(page.getByTestId('route-existing-meta')).toHaveText(routeMeta!);
  await expect(page.getByTestId('flight-existing-meta')).toHaveText(flightMeta!);
  await expect(page.getByTestId('route-camera')).toHaveText(camera!);
});


test('support-flight selection is temporary and Pin explicitly appends without changing isolation', async ({ page }) => {
  const { flight } = await setup(page);
  await page.getByRole('button', { name: 'seed page pins' }).click();
  await supportingFlights(page, 'R1', [flight, { ...flight, flight_key: 'F2', flight_id: 'F2', flight_number: 'TEST2' }], 555);
  await chooseMapSource(page, '路径', '跟随表格');
  await page.getByTestId('route-table').locator('tr[data-route-id="R1"]').getByRole('cell').nth(2).click();
  await page.locator('.route-library-panel').focus();
  await page.keyboard.press('Enter');
  const panel = page.getByTestId('route-table').locator('[data-shortcut-context="route-flights"]');
  await panel.getByRole('button', { name: 'TEST2', exact: true }).click();
  await expect(page.getByTestId('comparison-selected')).toHaveText('F2');
  await expect(panel.locator('[data-current="true"]')).toContainText('TEST2');
  await expect(page.getByTestId('category-comparisons')).toHaveText('F2');
  await expect(page.getByTestId('flight-manual')).toHaveText('BACKGROUND,F1');
  await expect(panel.getByRole('button', { name: '移出地图', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await panel.getByRole('button', { name: '加入地图', exact: true }).click();
  await expect(page.getByTestId('flight-manual')).toHaveText('BACKGROUND,F1,F2');
  await panel.screenshot({ path: 'test-results/support-flight-panel.png' });
  await panel.getByRole('button', { name: '清除比对（1）', exact: true }).click();
  await expect(page.getByTestId('category-comparisons')).toBeEmpty();
  await expect(page.getByTestId('flight-manual')).toHaveText('BACKGROUND,F1,F2');
  await expect(panel).toContainText('555');
  await expect(panel.getByRole('button', { name: '下一页', exact: true })).toBeEnabled();
});


for (const kind of ['route', 'flight'] as const) {
  test(`${kind} sources share navigation, visibility and refresh behavior`, async ({ page }) => {
    await setup(page);
    await page.getByRole('button', { name: 'seed page pins' }).click();
    const table = page.getByTestId(`${kind}-table`);
    const title = kind === 'route' ? '路径' : '航班';
    await page.getByRole('tab', { name: title }).click();
    const group = page.getByRole('group', { name: `${title}地图来源`, exact: true });
    await group.getByRole('button', { name: '跟随表格', exact: true }).click();
    const first = kind === 'route' ? 'R1' : 'F1';
    await table.locator(kind === 'route' ? `tr[data-route-id="${first}"]` : `tr[data-flight-key="${first}"]`).getByRole('cell').nth(2).click();
    const membership = await page.getByTestId(`${kind}-canvas-snapshot`).textContent();
    const rail = page.getByTestId('route-rail');
    for (const source of ['跟随表格', '自选列表']) {
      await group.getByRole('button', { name: source, exact: true }).click();
      await page.keyboard.press('Home');
      await expect(page.getByTestId(`${kind}-current`)).toHaveText(source === '跟随表格' ? first : 'BACKGROUND');
      await page.keyboard.press('ArrowDown');
      await expect(page.getByTestId(`${kind}-current`)).toHaveText(source === '跟随表格' ? kind === 'route' ? 'R2' : 'F2' : kind === 'route' ? 'R2' : 'F1');
      await page.getByRole('button', { name: 'pan route camera' }).click();
      const camera = await page.getByTestId('route-camera').textContent();
      await page.getByRole('button', { name: 'refresh map geometries' }).click();
      await expect(page.getByTestId('route-camera')).toHaveText(camera!);
      await rail.getByRole('button', { name: `隐藏地图${title}图层`, exact: true }).click();
      await expect(page.getByTestId(`category-${kind === 'route' ? 'routes' : 'flights'}`)).toBeEmpty();
      await rail.getByRole('button', { name: `显示地图${title}图层`, exact: true }).click();
      await expect(page.getByTestId('route-camera')).toHaveText(camera!);
      await expect(page.getByTestId(`${kind}-canvas-snapshot`)).toHaveText(membership!);
    }
  });
}

test('support panel locate uses inspection focus and reveals the category without pinning or changing manual focus', async ({ page }) => {
  await setup(page);
  await supportingFlights(page, 'R1', []);
  await page.getByRole('button', { name: 'seed route focus history' }).click();
  const before = await page.getByTestId('route-canvas-snapshot').textContent();
  await chooseMapSource(page, '路径', '跟随表格');
  await page.getByTestId('route-table').locator('tr[data-route-id="R1"]').getByRole('cell').nth(2).click();
  await page.locator('.route-library-panel').focus();
  await page.keyboard.press('Enter');
  const panel = page.getByTestId('route-table').locator('[data-shortcut-context="route-flights"]');
  const rail = page.getByTestId('route-rail');
  await expect(panel.getByRole('button', { name: '定位路径', exact: true })).toBeEnabled();
  await rail.getByRole('button', { name: '隐藏地图路径图层', exact: true }).click();
  await rail.getByRole('tab', { name: '航班' }).click();
  await page.getByRole('button', { name: 'pan route camera' }).click();
  await panel.getByRole('button', { name: '定位路径', exact: true }).click();
  await expect(rail.getByRole('tab', { name: '路径' })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByTestId('category-routes')).toHaveText('R1');
  await expect(page.getByTestId('route-camera')).toContainText('"longitude":116.0005');
  await expect(page.getByTestId('route-canvas-snapshot')).toHaveText(before!);
  await page.getByRole('button', { name: 'pan route camera' }).click();
  await chooseMapSource(page, '路径', '自选列表');
  await expect(page.getByTestId('route-camera')).toContainText('"longitude":116.0005');
});

test('hidden-category locate waits for its exact geometry and consumes it once without changing isolation', async ({ page }) => {
  const { item } = await setup(page);
  let release!: () => void;
  const wait = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/routes/R2/geometry', async route => {
    await wait;
    await route.fulfill({ json: { route: item('R2'), path: { ...line, features: [{ ...line.features[0],
      geometry: { type: 'LineString', coordinates: [[117, 41], [117.002, 41]] } }] } } });
  });
  await page.getByRole('button', { name: 'seed page pins' }).click();
  const rail = page.getByTestId('route-rail');
  await page.getByRole('button', { name: 'pan route camera' }).click();
  await page.getByRole('button', { name: 'locate manual R2' }).click();
  await expect(rail.getByRole('tab', { name: '路径' })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByTestId('route-camera')).toContainText('"longitude":110');
  release();
  await expect.poll(async () => JSON.parse((await page.getByTestId('route-camera').textContent())!).longitude).toBeCloseTo(117.001, 6);
  const before = await page.getByTestId('route-canvas-snapshot').textContent();
  await page.getByRole('button', { name: 'pan route camera' }).click();
  await rail.getByRole('tab', { name: '图层' }).click();
  await page.getByRole('button', { name: 'toggle test rail' }).click();
  await page.getByRole('button', { name: 'toggle test rail' }).click();
  await expect(rail.getByRole('tab', { name: '图层' })).toHaveAttribute('aria-selected', 'true');
  await rail.getByRole('tab', { name: '路径' }).click();
  await expect(page.getByTestId('route-camera')).toContainText('"longitude":110');
  await expect(page.getByTestId('route-canvas-snapshot')).toHaveText(before!);
});


test('leaving a category cancels delayed focus and later geometry never steals the camera', async ({ page }) => {
  const { item } = await setup(page);
  let release!: () => void;
  const wait = new Promise<void>(resolve => { release = resolve; });
  let requested = false;
  await page.route('**/api/routes/R2/geometry', async route => {
    requested = true;
    await wait;
    await route.fulfill({ json: { route: item('R2'), path: line } });
  });
  await page.getByRole('button', { name: 'seed page pins' }).click();
  await expect.poll(() => requested).toBe(true);
  await page.getByRole('button', { name: 'pan route camera' }).click();
  await page.getByRole('button', { name: 'locate manual R2' }).click();
  const rail = page.getByTestId('route-rail');
  await rail.getByRole('tab', { name: '图层' }).click();
  release();
  await expect(rail.getByRole('tab', { name: '图层' })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByTestId('route-camera')).toContainText('"longitude":110');
  await rail.getByRole('tab', { name: '路径' }).click();
  await expect(page.getByTestId('route-camera')).toContainText('"longitude":110');
  // The same target can still be explicitly located again after cancellation.
  await page.getByRole('button', { name: 'locate manual R2' }).click();
  await expect(page.getByTestId('route-camera')).toContainText('"longitude":116.0005');
});

test('hiding the route inspection also hides support comparisons and restoring it does not refocus', async ({ page }) => {
  const { flight } = await setup(page);
  await supportingFlights(page, 'R1', [flight]);
  const before = await page.getByTestId('route-canvas-snapshot').textContent();
  await chooseMapSource(page, '路径', '跟随表格');
  await page.keyboard.press('f');
  await expect(page.getByTestId('category-comparisons')).toHaveText('F1');
  await page.getByRole('button', { name: 'pan route camera' }).click();
  const rail = page.getByTestId('route-rail');
  await rail.getByRole('button', { name: '隐藏地图路径图层', exact: true }).click();
  await expect(page.getByTestId('category-routes')).toBeEmpty();
  await expect(page.getByTestId('category-comparisons')).toBeEmpty();
  await rail.getByRole('button', { name: '显示地图路径图层', exact: true }).click();
  await expect(page.getByTestId('category-comparisons')).toHaveText('F1');
  await expect(page.getByTestId('route-camera')).toContainText('"longitude":110');
  await expect(page.getByTestId('route-canvas-snapshot')).toHaveText(before!);
});


test('default retention survives failed refresh and automatic page recovery, and can be cleared explicitly', async ({ page }) => {
  const { item } = await setup(page, 102);
  const table = page.getByTestId('route-table');
  const rail = page.getByTestId('route-rail');
  await chooseMapSource(page, '路径', '跟随表格');
  await rail.getByRole('button', { name: '下一页', exact: true }).click();
  await expect(page.getByTestId('route-current')).toHaveText('R101');
  await page.getByRole('button', { name: 'pan route camera' }).click();
  const camera = await page.getByTestId('route-camera').textContent();
  let recover = false;
  await page.route('**/api/routes?**', route => {
    if (!recover) return route.fulfill({ status: 503, json: {} });
    const pageNumber = Number(new URL(route.request().url()).searchParams.get('page'));
    if (pageNumber === 2) return route.fulfill({ status: 400, json: { detail: { code: 'page_out_of_range', message: 'page', context: { total_pages: 1 } } } });
    return route.fulfill({ json: { items: [item('R1')], total: 1, page: 1, page_size: 100, total_pages: 1, current_graph_id: 'graph', status_counts: { candidate: 1 } } });
  });
  await table.getByRole('button', { name: '刷新路径库', exact: true }).click();
  await expect(table.getByRole('alert')).toContainText('请求失败');
  await expect(page.getByTestId('route-current')).toHaveText('R101');
  await expect(table.locator('tr[data-route-id="R101"]')).not.toContainText('暂留');
  recover = true;
  await table.getByRole('button', { name: '刷新路径库', exact: true }).click();
  await expect(table.locator('tr[data-route-id="R101"]')).toContainText('暂留');
  await expect(page.getByTestId('route-current')).toHaveText('R101');
  await expect(page.getByTestId('route-camera')).toHaveText(camera!);
  await expect(table.locator('tr[data-route-id="R1"]')).toHaveCount(1);
  await table.getByRole('button', { name: '清除暂留', exact: true }).click();
  await expect(table.locator('tr[data-route-id="R101"]')).toHaveCount(0);
  await expect(page.getByTestId('route-current')).toHaveText('R1');
});

test('a manual route outside the catalogue cannot be reviewed against a different graph', async ({ page }) => {
  let writes = 0;
  await page.route('**/api/routes/BACKGROUND', route => { writes++; return route.abort(); });
  await setup(page, 4, 2, 'success', [], 'BACKGROUND');
  await page.getByRole('tab', { name: '路径' }).click();
  const manual = page.getByTestId('route-rail').locator('[data-route-id="BACKGROUND"]');
  await manual.getByRole('button', { name: '支撑航班' }).click();
  const support = page.locator('[data-shortcut-context="route-flights"]');
  await support.getByRole('button', { name: '更多操作' }).click();
  await expect(page.getByRole('dialog').getByRole('button', { name: '通过', exact: true })).toBeDisabled();
  await page.keyboard.press('Escape');
  await support.focus();
  for (const key of ['v', 'x', 'Shift+v', 'Shift+x']) await page.keyboard.press(key);
  await page.keyboard.press('?');
  await expect(page.getByRole('alertdialog', { name: '快捷键' })).not.toContainText('通过并下一条');
  expect(writes).toBe(0);
});

test('manual routes use review-and-next and retain the edited table row automatically', async ({ page }) => {
  const { statuses } = await setup(page);
  const table = page.getByTestId('route-table');
  await page.getByRole('tab', { name: '路径' }).click();
  const group = page.getByRole('group', { name: '路径地图来源', exact: true });
  await group.getByRole('button', { name: '跟随表格', exact: true }).click();
  await page.keyboard.press('Shift+p');
  await expect(page.getByTestId('route-manual')).toHaveText('BACKGROUND,R1,R2,R3,R4');
  const rail = page.getByTestId('route-rail');
  await rail.locator('[data-route-id="R1"]').getByRole('button').first().click();
  await page.keyboard.press('Shift+v');
  await expect(page.getByTestId('route-current')).toHaveText('R2');
  expect(statuses.get('R1')).toBe('verified');
  await expect(table.locator('tr[data-route-id="R1"]')).toContainText('暂留');
  await expect(group.getByRole('button', { name: '自选列表', exact: true })).toHaveAttribute('aria-pressed', 'true');
});


test('narrow route rails keep every card action inside the viewport and filter actions together', async ({ page }) => {
  await setup(page);
  await chooseMapSource(page, '路径', '跟随表格');
  const rail = page.getByTestId('route-rail');
  const table = page.getByTestId('route-table');
  for (const width of [240, 304, 480]) {
    await rail.evaluate((element, value) => { element.style.width = `${value}px`; }, width);
    const card = rail.locator('[data-route-id="R1"]');
    await expect(card).toBeVisible();
    const bounds = (await rail.boundingBox())!;
    for (const button of await card.getByRole('button').all()) {
      const box = (await button.boundingBox())!;
      expect(box.x).toBeGreaterThanOrEqual(bounds.x);
      expect(box.x + box.width).toBeLessThanOrEqual(bounds.x + bounds.width + 1);
    }
  }
  for (const width of [360, 640, 900]) {
    await table.evaluate((element, value) => { element.style.width = `${value}px`; }, width);
    const apply = table.getByRole('button', { name: '过滤', exact: true });
    const reset = table.getByRole('button', { name: '重置筛选', exact: true });
    const refresh = table.getByRole('button', { name: '刷新路径库', exact: true });
    const y = (await apply.boundingBox())!.y;
    expect((await reset.boundingBox())!.y).toBeCloseTo(y, 0);
    expect((await refresh.boundingBox())!.y).toBeCloseTo(y, 0);
  }
});


test('support catalogue pages and sorts all records without changing comparison selection', async ({ page }) => {
  const { flight } = await setup(page);
  const samples = Array.from({ length: 45 }, (_, index) => ({ ...flight,
    flight_key: `S${index + 1}`, flight_id: `S${index + 1}`, flight_number: `SUP${index + 1}`,
    start_time: new Date(Date.UTC(2024, 0, 1, 0, index)).toISOString(),
    point_count: index + 1, effective_point_count: 45 - index,
  }));
  await page.route('**/api/flights/S*/geometry', route => {
    const key = new URL(route.request().url()).pathname.split('/')[3];
    return route.fulfill({ json: { flight_key: key, flight_id: key, flight_number: `SUP${key.slice(1)}`,
      flight: line, path: line, match: flight.match } });
  });
  const requests: URLSearchParams[] = [];
  await page.route('**/api/flights?**', route => {
    const params = new URL(route.request().url()).searchParams;
    if (params.get('route_id') !== 'R1') return route.fallback();
    requests.push(params);
    const field = params.get('sort_by');
    const direction = params.get('sort_dir') === 'asc' ? 1 : -1;
    const ordered = [...samples].sort((left, right) => {
      if (field === 'start_time') return direction * left.start_time.localeCompare(right.start_time);
      if (field === 'point_count') return direction * (left.point_count - right.point_count);
      if (field === 'effective_point_count') return direction * (left.effective_point_count - right.effective_point_count);
      return left.flight_id.localeCompare(right.flight_id);
    });
    const currentPage = Number(params.get('page') ?? 1);
    const size = Number(params.get('page_size') ?? 20);
    return route.fulfill({ json: { items: ordered.slice((currentPage - 1) * size, currentPage * size),
      total: samples.length, page: currentPage, page_size: size, total_pages: Math.ceil(samples.length / size) } });
  });
  await chooseMapSource(page, '路径', '跟随表格');
  await page.locator('.route-library-panel').focus();
  await page.keyboard.press('Enter');
  const panel = page.getByTestId('route-table').locator('[data-shortcut-context="route-flights"]');
  const rows = panel.locator('tr[data-flight-key]');
  await expect(rows).toHaveCount(20);
  await expect(rows.first()).toHaveAttribute('data-flight-key', 'S45');
  await panel.screenshot({ path: 'test-results/supporting-catalogue.png' });
  await panel.getByRole('button', { name: 'SUP45', exact: true }).click();
  await expect(page.getByTestId('comparison-selected')).toHaveText('S45');
  await expect(page.getByTestId('category-comparisons')).toHaveText('S45');
  await rows.first().getByRole('button', { name: '固定比对' }).click();
  await page.keyboard.press('PageDown');
  await expect(rows.first()).toHaveAttribute('data-flight-key', 'S25');
  await expect(page.getByTestId('category-comparisons')).toHaveText('S45');
  await panel.getByRole('button', { name: 'SUP25', exact: true }).click();
  await expect(page.getByTestId('comparison-labels')).toHaveText('SUP45,SUP25');
  await expect(page.getByTestId('comparison-selected')).toHaveText('S25');
  await panel.getByRole('button', { name: '尾页', exact: true }).click();
  await expect(rows).toHaveCount(5);
  await expect(rows.last()).toHaveAttribute('data-flight-key', 'S1');
  await panel.getByRole('button', { name: '按有效点排序', exact: true }).click();
  await expect(rows).toHaveCount(20);
  await expect(rows.first()).toHaveAttribute('data-flight-key', 'S1');
  expect(requests.at(-1)?.get('page')).toBe('1');
  expect(requests.at(-1)?.get('sort_by')).toBe('effective_point_count');
  await expect(page.getByTestId('category-comparisons')).toHaveText('S45,S25');
  await expect(page.getByTestId('comparison-selected')).toHaveText('S25');
  await panel.getByRole('button', { name: '清除比对（2）', exact: true }).click();
  await expect(page.getByTestId('category-comparisons')).toBeEmpty();
  await panel.getByRole('button', { name: '比对最近 5 架次', exact: true }).click();
  await expect(page.getByTestId('category-comparisons')).toHaveText('S45,S44,S43,S42,S41');
  expect(requests.some(params => params.get('page_size') === '5'
    && params.get('sort_by') === 'start_time' && params.get('sort_dir') === 'desc')).toBe(true);
  await expect(panel.getByRole('textbox')).toHaveCount(0);
  await panel.focus();
  await page.keyboard.press('End');
  await expect(page.getByTestId('comparison-selected')).toHaveText('S20');
  await page.keyboard.press('ArrowDown');
  await expect(rows.first()).toHaveAttribute('data-flight-key', 'S1');
  await expect(page.getByTestId('comparison-selected')).toHaveText('S20');
  await expect(page.getByTestId('flight-manual')).toBeEmpty();
});


for (const source of ['directory', 'support'] as const) {
  test(`${source} keeps failed-page navigation and uses catalogue issue flags`, async ({ page }) => {
    const { flight } = await setup(page, 4, 2, 'success', ['S1']);
    let failedPage = 2;
    let archived = false;
    const samples = Array.from({ length: 45 }, (_, index) => ({ ...flight,
      flight_key: `S${index + 1}`, flight_id: `S${index + 1}`, flight_number: `SUP${index + 1}`,
    }));
    await page.route('**/api/flights?**', route => {
      const params = new URL(route.request().url()).searchParams;
      const currentPage = Number(params.get('page') ?? 1);
      const size = Number(params.get('page_size') ?? 20);
      if (currentPage === failedPage) return route.fulfill({ status: 503, json: {} });
      return route.fulfill({ json: {
        items: samples.slice((currentPage - 1) * size, currentPage * size).map(item => ({
          ...item, is_issue: archived && item.flight_key === 'S1', issue_reason: archived ? 'external' : null,
        })),
        total: 45, page: currentPage, page_size: size, total_pages: Math.ceil(45 / size),
        issue_count: archived ? 1 : 0, graph_id: 'graph', dataset_max_points: 100,
        graph_stand_options: [], stand_options: [], runway_options: [],
      } });
    });
    if (source === 'support') {
      await chooseMapSource(page, '路径', '跟随表格');
      await page.locator('.route-library-panel').focus();
      await page.keyboard.press('Enter');
    } else {
      await chooseMapSource(page, '航班', '跟随表格');
      await page.getByTestId('flight-table').getByRole('button', { name: '刷新航班列表', exact: true }).click();
    }
    const table = source === 'support' ? page.getByTestId('route-table').locator('[data-shortcut-context="route-flights"]') : page.getByTestId('flight-table');
    const pageSize = table.getByRole('combobox', { name: '每页条数' });
    await pageSize.click();
    await page.getByRole('option', { name: '20 条/页', exact: true }).click();
    const rows = table.locator('tr[data-flight-key]');
    await expect(rows).toHaveCount(20);
    const first = rows.filter({ has: page.getByRole('button', { name: 'SUP1', exact: true }) });
    await expect(first.getByText('异常归档', { exact: true })).toHaveCount(0);
    const refresh = table.getByRole('button', { name: source === 'support' ? '刷新支撑航班' : '刷新航班列表', exact: true });
    archived = true;
    await refresh.click();
    await expect(first.getByText('异常归档', { exact: true })).toBeVisible();
    archived = false;
    await refresh.click();
    await expect(first.getByText('异常归档', { exact: true })).toHaveCount(0);
    await table.getByRole('button', { name: '下一页', exact: true }).click();
    await expect(table.getByRole('alert')).toContainText('请求失败');
    await expect(rows.first()).toHaveAttribute('data-flight-key', 'S1');
    await expect(table.getByRole('spinbutton', { name: '跳转页码' })).toHaveValue('1');
    await expect(table.getByRole('button', { name: '下一页', exact: true })).toBeEnabled();
    failedPage = 3;
    await table.getByRole('button', { name: '下一页', exact: true }).click();
    await expect(rows.first()).toHaveAttribute('data-flight-key', 'S21');
    await expect(table.getByRole('alert')).toHaveCount(0);
    await table.getByRole('button', { name: '下一页', exact: true }).click();
    await expect(table.getByRole('alert')).toContainText('请求失败');
    await expect(table.getByRole('button', { name: '首页', exact: true })).toBeEnabled();
    await table.getByRole('button', { name: '首页', exact: true }).click();
    await expect(rows.first()).toHaveAttribute('data-flight-key', 'S1');
    await expect(table.getByRole('alert')).toHaveCount(0);
  });
}


test('late geometry respects a hidden inspection and does not move the camera', async ({ page }) => {
  const { item } = await setup(page);
  await chooseMapSource(page, '路径', '跟随表格');
  await expect(page.getByTestId('route-visible')).toHaveText('R1');
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/routes/R2/geometry', async route => {
    await gate;
    await route.fulfill({ json: { route: item('R2'), path: line } });
  });
  await page.getByRole('button', { name: 'pan route camera' }).click();
  await page.keyboard.press('ArrowDown');
  await expect(page.getByTestId('route-current')).toHaveText('R2');
  const rail = page.getByTestId('route-rail');
  await rail.getByRole('button', { name: '隐藏地图路径图层' }).click();
  release();
  await expect(page.getByTestId('route-loaded')).toContainText('R2');
  await expect(rail.getByRole('button', { name: '显示地图路径图层' })).toBeVisible();
  await expect(page.getByTestId('route-camera')).toContainText('"longitude":110');
  await rail.getByRole('button', { name: '显示地图路径图层' }).click();
  await expect(page.getByTestId('route-visible')).toHaveText('R2');
  await expect(page.getByTestId('route-camera')).toContainText('"longitude":110');
});

test('support comparison can be cleared while pending or after the catalogue empties', async ({ page }) => {
  const { flight } = await setup(page);
  await supportingFlights(page, 'R1', [flight]);
  await chooseMapSource(page, '路径', '跟随表格');
  await page.locator('.route-library-panel').focus();
  await page.keyboard.press('Enter');
  const panel = page.getByTestId('route-table').locator('[data-shortcut-context="route-flights"]');
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/flights/F1/geometry', async route => {
    await gate;
    await route.fulfill({ json: { flight_key: 'F1', flight_id: 'F1', flight: line } });
  });
  const add = panel.getByRole('button', { name: '固定比对', exact: true });
  await add.click();
  const clear = panel.getByRole('button', { name: /清除比对/ });
  await clear.click({ timeout: 2000 });
  await expect(page.getByTestId('route-comparison')).toBeEmpty();
  release();
  await add.click();
  await expect(page.getByTestId('category-comparisons')).toHaveText('F1');
  await supportingFlights(page, 'R1', []);
  await panel.getByRole('button', { name: '刷新支撑航班' }).click();
  await expect(panel.locator('tbody tr')).toHaveCount(0);
  await expect(clear).toBeEnabled();
  await page.keyboard.press('f');
  await expect(page.getByTestId('route-comparison')).toBeEmpty();
});

test('overview stepper and keyboard both enter at the first or last route', async ({ page }) => {
  await setup(page);
  await chooseMapSource(page, '路径', '跟随表格');
  const rail = page.getByTestId('route-rail');
  const all = rail.getByRole('button', { name: '全部', exact: true });
  const visible = page.getByTestId('route-visible');
  await expect(visible).toHaveText('R1');
  await all.click();
  await expect(visible).toHaveText('R1,R2,R3,R4');
  await rail.getByRole('button', { name: '上一条', exact: true }).click();
  await expect(visible).toHaveText('R4');
  await all.click();
  await rail.getByRole('button', { name: '下一条', exact: true }).click();
  await expect(visible).toHaveText('R1');
  await all.click();
  await page.keyboard.press('ArrowUp');
  await expect(visible).toHaveText('R4');
  await all.click();
  await page.keyboard.press('ArrowDown');
  await expect(visible).toHaveText('R1');
});

test('stem catalogue shares the reference graph, filters, maps and compares without editing exact routes', async ({ page }) => {
  test.setTimeout(45000);
  await page.route('**/api/state', route => route.fulfill({
    json: {
      graph_id: 'graph', revision: 1, flight_mode: true, node_count: 3, edge_count: 2, flight_count: 1,
      capabilities: { can_edit_graph: false },
      nodes: {
        type: 'FeatureCollection',
        features: [
          { type: 'Feature', geometry: { type: 'Point', coordinates: [116, 40] }, properties: { id: 'n1' } },
          { type: 'Feature', geometry: { type: 'Point', coordinates: [116.002, 40] }, properties: { id: 'n2' } },
          { type: 'Feature', geometry: { type: 'Point', coordinates: [116.003, 40] }, properties: { id: 'n3' } },
        ],
      },
      edges: {
        type: 'FeatureCollection',
        features: [
          { type: 'Feature', geometry: { type: 'LineString', coordinates: [[116, 40], [116.002, 40]] }, properties: { u: 'n1', v: 'n2', key: 0 } },
          { type: 'Feature', geometry: { type: 'LineString', coordinates: [[116.002, 40], [116.003, 40]] }, properties: { u: 'n2', v: 'n3', key: 0 } },
        ],
      },
      stand_clusters: [],
    },
  }));
  const { flight, statuses } = await setup(page);
  const table = page.getByTestId('route-table');
  const rail = page.getByTestId('route-rail');
  const lines = page.getByTestId('stem-overlays');
  let available = true;
  const route = { route_id: 'r-A', stand_ref: '012', link_id: 'l-A', reference_count: 2, total_length_m: 245 };
  const item = { stem_id: 's-A', movement: 'arrival', runway_ref: '36R', total_length_m: 180,
    edges: [['n1', 'n2', 0]], reference_count: 4, routes: [route, { ...route, route_id: 'r-B', stand_ref: '013' }] };
  await page.route('**/api/routes/stems', handler => handler.fulfill({ json: { graph_id: 'graph', available,
    links: { 'l-A': [['n2', 'n3', 0]] }, items: available ? [
      { ...item, stem_id: 's-B', runway_ref: '01', movement: 'departure', reference_count: 1,
        routes: [{ ...route, route_id: 'r-C', link_id: null, reference_count: 1 }] }, item,
    ] : [] } }));
  await page.route('**/api/flights?**', handler => {
    const params = new URL(handler.request().url()).searchParams;
    if (params.get('stem_id') !== 's-A' || params.get('reference_only') !== 'true') return handler.fallback();
    return handler.fulfill({ json: { items: [{ ...flight, flight_number: 'TEST123' }], page: 1, total_pages: 1, total: 1 } });
  });
  const snapshot = await page.getByTestId('route-canvas-snapshot').textContent();
  await table.getByText('主路径', { exact: true }).click();
  const rows = table.locator('tr[data-stem-id]');
  await expect(rows).toHaveCount(2);
  await expect(rows.first()).toHaveAttribute('data-stem-id', 's-A');
  const sort = table.getByRole('button', { name: '按参考架次排序' });
  await sort.click();
  await expect(rows.first()).toHaveAttribute('data-stem-id', 's-B');
  await sort.click();
  await expect(rows.first()).toHaveAttribute('data-stem-id', 's-A');
  await table.getByLabel('搜索主路径').fill('013');
  await expect(rows).toHaveCount(1);
  await table.getByLabel('搜索主路径').fill('');
  await table.getByRole('button', { name: '巡检筛选结果' }).click();
  await expect(lines).toHaveText('1');
  await expect(page.getByTestId('traffic-layer-order')).toContainText('traffic-match-paths');
  await page.keyboard.press('p');
  await page.keyboard.press('Shift+p');
  await expect(rows.last().getByRole('button', { name: '移出地图' })).toBeVisible();
  await expect(page.getByTestId('category-routes')).toHaveText('s-A');
  await table.getByRole('checkbox', { name: '全选本页主路径' }).click();
  await table.getByRole('button', { name: /加入地图 2/ }).click();
  await expect(lines).toHaveText('2');
  await expect(page.getByTestId('category-routes')).toHaveText('s-A,s-B');
  const layers = page.getByTestId('traffic-layer-order');
  await expect(layers).not.toContainText('-foreground');
  await rail.getByText('含连接段').click();
  await expect(lines).toHaveText('3');
  await rail.getByRole('button', { name: '下一条', exact: true }).click();
  await expect(lines).toHaveText('2');
  await rail.getByRole('button', { name: '下一条', exact: true }).click();
  await expect(lines).toHaveText('1');
  await rail.getByRole('button', { name: '清空主路径' }).click();
  await expect(lines).toHaveText('0');
  await table.getByTitle('关联完整路径').first().click();
  await expect(table.getByText('r-B', { exact: true })).toBeVisible();
  await expect(page.getByTestId('category-routes')).toHaveText('s-A,link:l-A');
  await expect(layers).not.toContainText('-foreground');
  await page.keyboard.press('ArrowDown');
  await expect(page.getByTestId('category-routes')).toHaveText('s-A,link:l-A,r-A');
  await expect(layers).toHaveText(/traffic-match-paths,.*traffic-match-paths-foreground,/);
  await table.getByRole('checkbox', { name: '选择 r-B' }).click();
  await expect(lines).toHaveText('3');
  await table.getByRole('button', { name: '叠加比对', exact: true }).click();
  await expect(lines).toHaveText('4');
  await table.locator('.workbench-bulk-bar').getByRole('button', { name: '加入地图' }).click();
  await expect(page.getByTestId('route-manual')).toHaveText('BACKGROUND,r-B');
  await expect(lines).toHaveText('4');
  await table.locator('tr[data-related-key="r-B"]').getByRole('button', { name: '移出地图' }).click();
  await expect(page.getByTestId('route-manual')).toHaveText('BACKGROUND');
  await table.getByText('r-B', { exact: true }).click();
  await page.keyboard.press('ArrowRight');
  await expect(table.getByText('r-C', { exact: true })).toBeVisible();
  await expect(table.locator('.workbench-bulk-bar:visible')).toHaveCount(0);
  await expect(page.getByTestId('category-routes')).toHaveText('s-B');
  await page.keyboard.press('f');
  await expect(page.getByTestId('category-routes')).toHaveText('s-B,r-C');
  await expect(layers).toContainText('traffic-match-paths-foreground');
  await page.keyboard.press('ArrowLeft');
  await page.keyboard.press('Escape');
  await expect(rows.first()).toBeVisible();
  await page.keyboard.press('End');
  await expect(rows.last()).toHaveAttribute('data-current', 'true');
  await page.keyboard.press('Enter');
  await expect(table.getByText('r-C', { exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  await table.getByTitle('参考航班').first().click();
  await expect(table.getByText('TEST123')).toBeVisible();
  const reference = table.locator('[data-shortcut-context="stem-flights"]');
  await reference.getByRole('checkbox', { name: '全选本页' }).click();
  await expect(page.getByTestId('category-comparisons')).toBeEmpty();
  await reference.getByRole('button', { name: '叠加比对' }).click();
  await expect(page.getByTestId('category-comparisons')).toHaveText('F1');
  await expect(layers).toHaveText(/traffic-match-paths,.*traffic-comparison-trajectories/);
  await expect(layers).not.toContainText('-foreground');
  await reference.locator('.workbench-bulk-bar').getByRole('button', { name: '加入地图' }).click();
  await expect(page.getByTestId('flight-manual')).toHaveText('F1');
  await reference.getByRole('button', { name: '清除比对（1）' }).click();
  await expect(page.getByTestId('category-comparisons')).toBeEmpty();
  await page.keyboard.press('f');
  await expect(page.getByTestId('category-comparisons')).toHaveText('F1');
  await table.getByText('TEST123').click();
  await expect(table.locator('tbody tr[data-current=true]:visible')).toHaveCount(1);
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('category-comparisons')).toHaveText('');
  await table.getByText('离港', { exact: true }).first().click();
  await table.getByRole('button', { name: /显示全部筛选结果 1/ }).click();
  await expect(lines).toHaveText('1');
  available = false;
  await table.getByRole('button', { name: '刷新主路径' }).click();
  await expect(table.getByText('参考库不可用')).toBeVisible();
  await expect(lines).toHaveText('0');
  await table.getByText('完整路径', { exact: true }).first().click();
  await expect(table.locator('tr[data-route-id]')).toHaveCount(4);
  await expect(page.getByTestId('route-canvas-snapshot')).toHaveText(snapshot!);
  expect(statuses.size).toBe(0);
});

test('related flight selection, temporary preview, fixed comparisons and manual flights are independent', async ({ page }) => {
  const { flight } = await setup(page);
  const samples = ['F1', 'F2', 'F3'].map(flight_key => ({ ...flight, flight_key, flight_number: flight_key }));
  await supportingFlights(page, 'R1', samples);
  await page.locator('tr[data-route-id="R1"]').getByTitle('支撑航班').click();
  const panel = page.locator('[data-shortcut-context="route-flights"]');
  const compared = page.getByTestId('category-comparisons');
  await expect(panel.locator('tbody tr')).toHaveCount(3);
  await panel.focus();
  await page.keyboard.press('Home');
  await page.keyboard.press('Space');
  await expect(panel.getByRole('checkbox', { name: '选择 F1' })).toBeChecked();
  await page.keyboard.press('ArrowDown');
  await expect(compared).toHaveText('F2');
  await page.keyboard.press('Space');
  await panel.getByRole('button', { name: '叠加比对' }).click();
  await expect(compared).toHaveText('F1,F2');
  await page.keyboard.press('ArrowDown');
  await expect(compared).toHaveText('F1,F2,F3');
  await page.keyboard.press('Home');
  await expect(compared).toHaveText('F1,F2');
  await panel.locator('.workbench-bulk-bar').getByRole('button', { name: '加入地图' }).click();
  await expect(page.getByTestId('flight-manual')).toHaveText('F1,F2');
  await expect(compared).toHaveText('F1,F2');
  await panel.getByRole('checkbox', { name: '全选本页' }).click();
  await expect(panel.getByRole('checkbox', { name: '选择 F3' })).toBeChecked();
  await panel.getByRole('button', { name: '取消选择' }).click();
  await expect(compared).toHaveText('F1,F2');
  await page.keyboard.press('Escape');
  await expect(compared).toBeEmpty();
  await expect(page.getByTestId('flight-manual')).toHaveText('F1,F2');
});
