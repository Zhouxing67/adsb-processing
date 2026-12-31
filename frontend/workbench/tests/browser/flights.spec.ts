import { expect, test } from '@playwright/test';

test('flight catalogue, selection, matching, detail and map are React-owned', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(20);
  await page.getByPlaceholder('航班号 / ID').fill('F01');
  await page.getByRole('button', { name: '过滤', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(1);
  await page.locator('.sheet-table tbody [role="checkbox"]').first().click();
  await expect(page.getByText('已选 1 架次')).toBeVisible();
  await page.getByRole('button', { name: '匹配所选航班', exact: true }).click();
  await page.getByRole('button', { name: '确认提交', exact: true }).click();
  await expect(page.getByRole('button', { name: '匹配所选航班', exact: true })).toBeEnabled({ timeout: 20_000 });
  await page.locator('#flight-sheet').getByTitle('查看观测记录').click();
  await expect(page.locator('.observations-view header strong', { hasText: 'F01' })).toBeVisible();
  await expect(page.locator('.observations-content tbody tr')).toHaveCount(3);
  const tabs = page.getByRole('navigation', { name: '航班主视图' });
  await expect(tabs.getByRole('button')).toHaveText(['地图', '航班', '路径库']);
  await expect(page.getByTestId('workspace-split-handle')).toHaveCount(0);
  await page.getByRole('button', { name: '航班列表', exact: false }).click();
  await expect(page.locator('#flight-sheet')).toBeFocused();
  await expect(page.getByPlaceholder('航班号 / ID')).toHaveValue('F01');
  await expect(page.getByText('已选 1 架次')).toBeVisible();
  await page.getByRole('button', { name: '加入地图', exact: true }).first().click();
  await expect(page.getByRole('button', { name: '移出地图', exact: true }).first()).toBeVisible();
  await page.getByRole('button', { name: '地图', exact: true }).click();
  await expect(page.locator('#map canvas')).not.toHaveCount(0);
  await expect(page.locator('#map')).toHaveAttribute('data-origin-badges', '1');
  await page.locator('.selected-chip').first().hover();
  await page.locator('.selected-chip').getByRole('switch', { name: /轨迹/ }).click();
  await expect(page.locator('#map')).toHaveAttribute('data-origin-badges', '0');
});

test('filter draft is committed explicitly and reset restores catalogue', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(20);
  await page.getByPlaceholder('航班号 / ID').fill('F00');
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(20);
  await page.getByRole('button', { name: '过滤', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(1);
  await expect(page.getByText('搜索: F00')).toBeVisible();
  await page.getByRole('button', { name: '重置', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(20);
});

test('flight session restores committed filters across reload', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(20);
  await page.getByPlaceholder('航班号 / ID').fill('F01');
  await page.getByRole('button', { name: '过滤', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(1);
  await page.reload();
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await expect(page.getByText('搜索: F01')).toBeVisible();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(1);
});

test('dense map traffic switches to bulk mode and hides origin badges', async ({ page }) => {
  const denseItems = Array.from({ length: 31 }, (_, slot) => ({
    flight_key: `dense-${slot}`,
    flight_id: `dense-${slot}`,
    movement: 'arrival',
    flight_number: `D${String(slot).padStart(2, '0')}`,
    aircraft_type: 'A320',
    stand_position: 'A01',
    runway: '01',
    point_count: 10,
    effective_point_count: 10,
    start_time: '2024-06-01T00:00:00Z',
    end_time: '2024-06-01T00:05:00Z',
    match: { status: 'unmatched', has_path: false, error: null, error_kind: null, failure_type: null, task_id: null },
  }));
  await page.route('**/api/flights?**', async route => {
    const response = await route.fetch();
    const json = await response.json();
    return route.fulfill({
      json: {
        ...json,
        items: denseItems,
        total: denseItems.length,
        total_pages: 1,
        page: 1,
        page_size: 50,
      },
    });
  });
  await page.route('**/api/flight-selection?**', route => route.fulfill({ json: { flight_keys: denseItems.map(item => item.flight_key), count: denseItems.length } }));
  await page.route('**/api/flights/geometry-batch', route => {
    const { flight_keys } = route.request().postDataJSON() as { flight_keys: string[] };
    return route.fulfill({
      json: {
        items: flight_keys.map(key => ({
          flight_key: key,
          flight_id: key,
          trajectory: [[116, 40], [116.001, 40]],
          origin: [116, 40],
          path_edges: null,
          match: { status: 'unmatched', has_path: false, error: null, error_kind: null, failure_type: null, task_id: null },
        })),
      },
    });
  });

  await page.goto('/');
  await page.getByRole('button', { name: '地图', exact: true }).click();
  const mapEl = page.locator('#map[data-map-engine="deckgl"]');
  await expect(mapEl).toBeVisible();
  await expect(mapEl).toHaveAttribute('data-bulk-flights', 'false');

  await page.getByRole('button', { name: '航班', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(31);
  await page.getByRole('checkbox', { name: '选择本页航班' }).click();
  await page.getByRole('button', { name: '所选加入地图', exact: true }).click();
  await page.getByRole('button', { name: '地图', exact: true }).click();
  await expect(page.locator('.map-selection .selected-chip')).toHaveCount(31);
  await expect(mapEl).toHaveAttribute('data-bulk-flights', 'true');
  await expect(mapEl).toHaveAttribute('data-origin-badges', '0');
});

test('route checks combine filters and use distinct detection scopes without opening a rail', async ({ page }) => {
  const listing = await (await page.request.get('/api/routes')).json();
  const selected: string[][] = [];
  const scopes: URLSearchParams[] = [];
  await page.route('**/api/routes?**', route => route.fulfill({ json: {
    ...listing, total: 1, total_pages: 1, page: 1, status_counts: { candidate: 1 },
    items: [{ route_id: 'R1', graph_id: listing.current_graph_id, movement: 'departure',
      stand_ref: 'A01', runway_ref: '01', runway_interface_node: '2', edge_count: 1,
      total_length_m: 100, flight_count: 1, status: 'candidate', matches_current_graph: true,
      anomaly_status: 'anomalous', anomaly_reasons: [{ code: 'closed_loop', message: '节点 A' }] }],
  } }));
  await page.route('**/api/route-selection?**', route => {
    const params = new URL(route.request().url()).searchParams;
    scopes.push(params);
    const ids = params.get('anomaly_status') === 'unchecked' ? ['R3'] : ['R1', 'R2'];
    return route.fulfill({ json: { route_ids: ids, count: ids.length } });
  });
  await page.route('**/api/routes/detect-anomalies', route => {
    const ids = route.request().postDataJSON().route_ids;
    selected.push(ids);
    return route.fulfill({ json: { checked_count: ids.length, anomalous_count: 0, items: [] } });
  });
  await page.goto('/');
  await page.getByRole('button', { name: '路径库', exact: true }).click();
  const panel = page.locator('.route-library-panel');
  await panel.getByRole('button', { name: /待审校/ }).first().click();
  await panel.getByRole('combobox', { name: '异常检测' }).click();
  const filtered = page.waitForRequest(request => {
    const url = new URL(request.url());
    return url.pathname === '/api/routes' && url.searchParams.get('status') === 'candidate'
      && url.searchParams.get('anomaly_status') === 'anomalous';
  });
  await page.getByRole('option', { name: '异常', exact: true }).click();
  await filtered;
  await panel.locator('tr[data-route-id="R1"]').getByRole('checkbox').click();
  for (const label of [/检测已选/, /检测筛选结果/, /检测全部未检测路径/]) {
    await panel.getByRole('button', { name: '异常检测', exact: true }).click();
    const done = page.waitForResponse('**/api/routes/detect-anomalies');
    await page.getByRole('button', { name: label }).click();
    await done;
  }
  expect(selected).toEqual([['R1'], ['R1', 'R2'], ['R3']]);
  expect(scopes.some(p => p.get('anomaly_status') === 'unchecked' && !p.has('status'))).toBe(true);
  await expect(page.locator('.right-rail')).toHaveCount(0);
});

test('route interface filter searches and selects multiple IDs', async ({ page }) => {
  const listing = await (await page.request.get('/api/routes')).json();
  await page.route('**/api/routes?**', route => route.fulfill({
    json: { ...listing, runway_interface_options: ['12', '34', '56'] },
  }));
  await page.goto('/');
  await page.getByRole('button', { name: '路径库', exact: true }).click();
  await page.getByRole('button', { name: '跑道口 ID', exact: true }).click();
  const search = page.getByRole('searchbox', { name: '搜索跑道口 ID…' });
  await search.fill('12');
  await expect(page.getByRole('checkbox', { name: '34', exact: true })).toHaveCount(0);
  await page.getByRole('checkbox', { name: '12', exact: true }).click();
  await search.fill('56');
  await page.getByRole('checkbox', { name: '56', exact: true }).click();
  await page.keyboard.press('Escape');
  const filtered = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === '/api/routes'
      && url.searchParams.getAll('runway_interface_nodes').join(',') === '12,56';
  });
  await page.getByRole('button', { name: '过滤', exact: true }).click();
  await filtered;
});

test('flight mode restores topology, drag split view and resizable rails', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: /拓扑检查/ }).click();
  await expect(page.getByRole('heading', { name: '拓扑概览' })).toBeVisible();
  const workspace = page.locator('.workspace');
  await page.getByRole('button', { name: '地图', exact: true }).dragTo(workspace, { targetPosition: { x: 120, y: 240 } });
  await expect(page.locator('.map-view')).toBeVisible();
  await expect(page.locator('#flight-sheet')).toBeVisible();
  const splitDragger = page.getByTestId('workspace-split-handle');
  await expect(splitDragger).toBeVisible();
  const splitBox = await splitDragger.boundingBox();
  const firstPanel = page.locator('.workspace-pane').first();
  const widthBefore = await firstPanel.evaluate(element => element.getBoundingClientRect().width);
  expect(splitBox).not.toBeNull();
  await page.mouse.move(splitBox!.x + splitBox!.width / 2, splitBox!.y + splitBox!.height / 2);
  await page.mouse.down();
  await page.mouse.move(splitBox!.x + 80, splitBox!.y + splitBox!.height / 2);
  await page.mouse.up();
  await expect.poll(() => firstPanel.evaluate(element => element.getBoundingClientRect().width)).toBeGreaterThan(widthBefore + 50);
  await expect.poll(() => page.evaluate(() => Number(localStorage.getItem('airport-workbench.map-split-width')))).toBeGreaterThan(50);
  const leftRail = page.getByRole('separator', { name: '调整左侧栏宽度' });
  await leftRail.focus();
  await leftRail.press('ArrowRight');
  await expect.poll(() => page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--left-sidebar-width').trim())).toBe('312px');
  await expect.poll(() => page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--right-sidebar-width').trim())).toBe('304px');
});

test('observations stay in the flight pane when dragging the flight tab', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await page.locator('#flight-sheet').getByTitle('查看观测记录').first().click();
  await page.getByRole('button', { name: '航班', exact: true }).dragTo(page.locator('.workspace'), { targetPosition: { x: 700, y: 240 } });
  await expect(page.locator('.map-view')).toBeVisible();
  await expect(page.locator('.observations-view')).toBeVisible();
  await expect(page.getByTestId('workspace-split-handle')).toBeVisible();
});

test('map sidebar can isolate one displayed flight and restore all flights', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await page.locator('.sheet-table tbody [role="checkbox"]').nth(0).click();
  await page.locator('.sheet-table tbody [role="checkbox"]').nth(1).click();
  await page.getByRole('button', { name: '所选加入地图', exact: true }).click();
  await expect(page.locator('#map')).toHaveAttribute('data-origin-badges', '2');
  const firstChip = page.locator('.selected-chip').first();
  await firstChip.hover();
  const isolate = page.locator('.flight-isolate-action').first();
  await isolate.click();
  await expect(isolate).toHaveAttribute('aria-pressed', 'true');
  await expect(page.locator('#map')).toHaveAttribute('data-origin-badges', '1');
  await isolate.click();
  await expect(page.locator('#map')).toHaveAttribute('data-origin-badges', '2');
});

test('match one flight directly from the map sidebar', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await page.getByRole('button', { name: '加入地图', exact: true }).first().click();
  await page.getByRole('button', { name: '地图', exact: true }).click();
  const chip = page.locator('.selected-chip').first();
  const match = chip.getByRole('button', { name: '匹配 F00', exact: true });
  const submitted = page.waitForRequest(request => request.method() === 'POST' && new URL(request.url()).pathname === '/api/matches');
  await match.click();
  await page.getByRole('alertdialog', { name: '提交航班匹配' }).getByRole('button', { name: '确认提交', exact: true }).click();
  expect((await submitted).postDataJSON().flight_keys).toHaveLength(1);
  // The fixture has no runway. The failed result must reach the map and allow retry.
  const retry = chip.getByRole('button', { name: '重试 F00', exact: true });
  await expect(retry).toBeEnabled();
  await expect(chip).toContainText('失败');
  await expect(retry).not.toHaveClass(/text-destructive/);
  await chip.hover({ position: { x: 3, y: 3 } });
  await retry.hover();
  await expect(page.getByRole('tooltip')).toContainText('重试');
  await expect(page.locator('.map-view')).toBeVisible();
});

test('all filtered flights can be displayed without a ten-flight cap', async ({ page }) => {
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/flights?**', async route => {
    await pending;
    await route.continue();
  });
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  const detailRequests: string[] = [];
  const batchRequests: string[][] = [];
  page.on('request', request => {
    const pathname = new URL(request.url()).pathname;
    if (request.method() === 'GET' && /^\/api\/flights\/[^/]+$/.test(pathname)) {
      detailRequests.push(pathname);
    }
    if (request.method() === 'POST' && pathname === '/api/flights/geometry-batch') {
      batchRequests.push(request.postDataJSON().flight_keys);
    }
  });
  const selectAll = page.getByRole('checkbox', { name: '选择全部结果', exact: true });
  try {
    await expect(selectAll).toBeDisabled();
  } finally {
    release();
  }
  await selectAll.click();
  await expect(page.getByText('已选 23 架次')).toBeVisible();
  await page.getByRole('button', { name: '所选加入地图', exact: true }).click();
  await expect(page.locator('.map-selection .selected-chip')).toHaveCount(23);
  // Only the current flight loads observations for direct map editing.
  await expect.poll(() => detailRequests.length).toBe(1);
  expect(batchRequests).toHaveLength(1);
  expect(batchRequests[0]).toHaveLength(23);
});

test('cross-page select all excludes flights outside the filter', async ({ page }) => {
  await page.route('**/api/flights?**', route => {
    const url = new URL(route.request().url());
    url.searchParams.set('page_size', '5');
    return route.continue({ url: url.toString() });
  });
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(5);
  // Select one flight outside the upcoming q=F0 filter
  await page.getByPlaceholder('航班号 / ID').fill('F17');
  await page.getByRole('button', { name: '过滤', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(1);
  await page.locator('.sheet-table tbody [role="checkbox"]').first().click();
  await expect(page.getByText('已选 1 架次')).toBeVisible();

  // Switch filter to F0 (10 matching flights, 5 per page) and select page 1
  await page.getByPlaceholder('航班号 / ID').fill('F0');
  await page.getByRole('button', { name: '过滤', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(5);
  await page.getByRole('checkbox', { name: '选择本页航班' }).click();
  await expect(page.getByRole('checkbox', { name: '选择本页航班' })).toBeChecked();
  // Let page-selection validation finish before intercepting the select-all request.
  // Otherwise TanStack Query may share the request already in flight.
  await expect(page.getByRole('button', { name: '所选加入地图', exact: true })).toBeEnabled();

  let releaseSelection!: () => void;
  const selectionPending = new Promise<void>(resolve => { releaseSelection = resolve; });
  await page.route('**/api/flight-selection?**', async route => {
    await selectionPending;
    await route.continue();
  });
  const selectionRequest = page.waitForRequest(request => {
    const url = new URL(request.url());
    return url.pathname === '/api/flight-selection' && url.searchParams.get('q') === 'F0';
  });
  const selectAll = page.getByRole('checkbox', { name: '选择全部结果' });
  await expect(selectAll).not.toBeChecked();
  await selectAll.click();
  await selectionRequest;
  const nextPage = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === '/api/flights' && url.searchParams.get('page') === '2';
  });
  await page.getByRole('button', { name: '下一页', exact: true }).click();
  await nextPage;
  await expect(page.getByRole('button', { name: '上一页', exact: true })).toBeEnabled();
  releaseSelection();
  // Paging replaces the validation snapshot; its late select-all result must not merge stale keys.
  await expect(page.getByText('已选 5 架次')).toBeVisible();
  await expect(selectAll).not.toBeChecked();
  await selectAll.click();
  await expect(page.getByText('已选 10 架次')).toBeVisible();
  await expect(selectAll).toBeChecked();
});

test('selection and map display survive paging and filters survive reload', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await page.locator('.sheet-table tbody [role="checkbox"]').first().click();
  await page.getByRole('button', { name: '下一页', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(3);
  await page.locator('.sheet-table tbody [role="checkbox"]').first().click();
  await expect(page.getByText('已选 2 架次')).toBeVisible();
  await page.getByRole('button', { name: '所选加入地图', exact: true }).click();
  await expect(page.locator('.map-selection .selected-chip')).toHaveCount(2);
  await page.reload();
  await expect(page.getByRole('button', { name: '航班', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(20);
});

test('date range selection can be cleared and stand and point filters validate before committing', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await page.getByRole('button', { name: /更多筛选/ }).click();
  const dateRangeButton = page.getByRole('button', { name: '日期范围' });
  await expect(dateRangeButton).toHaveText('选择日期范围');
  await dateRangeButton.click();
  const calendar = page.getByRole('grid');
  const day = calendar.locator('button:enabled').first();
  await day.click();
  await expect(dateRangeButton).toContainText(/\d{4}-\d{2}-\d{2}/);
  await page.getByRole('button', { name: '清空', exact: true }).click();
  await expect(dateRangeButton).toHaveText('选择日期范围');
  await page.getByRole('button', { name: '确定', exact: true }).click();
  await page.getByRole('button', { name: '应用', exact: true }).click();
  await page.getByRole('button', { name: '机位', exact: true }).click();
  await page.getByRole('checkbox', { name: '空机位', exact: true }).click();
  await page.getByRole('button', { name: '过滤', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(20);
  await expect(page.getByText('机位: 空机位')).toBeVisible();
  await page.getByRole('button', { name: /更多筛选/ }).click();
  await page.getByLabel('最小观测点数').fill('20');
  await page.getByLabel('最大观测点数').fill('10');
  await page.getByRole('button', { name: '应用', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('最小观测点数不得大于最大观测点数');
});

test('stand editing only accepts a graph stand option or empty stand', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await page.locator('.sheet-table tbody tr').first().locator('.stand-edit-trigger').click();
  const editor = page.getByRole('dialog', { name: /编辑 F\d+ 机位/ });
  await expect(editor).toBeVisible();
  await expect(editor.getByRole('radio', { name: '空机位' })).toBeVisible();
  await expect(editor.getByRole('radio', { name: 'A01' })).toBeVisible();
  await expect(editor.getByRole('radio', { name: 'D02' })).toHaveCount(0);
  await editor.getByRole('radio', { name: 'A01' }).check();
  await editor.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr').first().getByRole('button', { name: 'A01' })).toBeVisible();
});

test('recommend a stand for an empty arrival and save the selected candidate', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await page.getByPlaceholder('航班号 / ID').fill('F02');
  await page.getByRole('button', { name: '过滤', exact: true }).click();
  const row = page.locator('.sheet-table tbody tr').filter({ hasText: 'F02' });
  await row.getByRole('button', { name: '选择机位', exact: true }).click();
  const editor = page.getByRole('dialog', { name: '编辑 F02 机位' });
  const candidate = editor.getByRole('radio', { name: 'A01', exact: true });
  const recommendation = editor.locator('label').filter({ has: page.getByText('轨迹', { exact: true }) });
  await expect(editor.getByText('推荐机位', { exact: true })).toBeVisible();
  await expect(recommendation.getByRole('radio', { name: 'A01' })).toBeVisible();
  await expect(recommendation).toContainText('停靠端 3 个点');
  await candidate.check();
  await editor.getByRole('button', { name: '取消' }).click();
  await row.getByRole('button', { name: '选择机位', exact: true }).click();
  await expect(editor.getByText('推荐机位', { exact: true })).toBeVisible();
  await expect(candidate).not.toBeChecked();
  await candidate.check();
  await editor.getByRole('button', { name: '保存' }).click();
  await expect(row.getByRole('button', { name: 'A01', exact: true })).toBeVisible();
});

test('max points draft does not auto-fetch and advanced popover supports multi-select and chips', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(20);
  let flightRequests = 0;
  page.on('request', request => {
    if (new URL(request.url()).pathname === '/api/flights') flightRequests += 1;
  });
  await page.getByRole('button', { name: /更多筛选/ }).click();
  const maxInput = page.getByLabel('最大观测点数');
  await maxInput.fill('');
  await maxInput.fill('50');
  await page.waitForTimeout(150);
  expect(flightRequests).toBe(0);
  await maxInput.fill('');
  await page.getByRole('button', { name: '应用', exact: true }).click();
  await page.getByRole('button', { name: '机位', exact: true }).click();
  await page.getByRole('checkbox', { name: '空机位', exact: true }).click();
  await page.getByRole('checkbox', { name: 'A01', exact: true }).click();
  await page.getByRole('button', { name: '过滤', exact: true }).click();
  await expect(page.getByText('机位: 空机位, A01')).toBeVisible();
});

test('flight mode keeps right rail on-demand, hosts layers in left rail, and supports flights+routes split', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('.right-rail')).toHaveCount(0);
  await page.getByRole('tab', { name: '图层' }).click();
  await expect(page.getByText('图层与底图')).toBeVisible();
  const routeTab = page.getByRole('button', { name: '路径库', exact: true });
  await routeTab.click();
  const routeSearch = page.getByRole('textbox', { name: '搜索路径库' });
  await routeSearch.fill('R01');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await routeTab.dragTo(page.locator('.workspace'), { targetPosition: { x: 700, y: 240 } });
  await expect(page.locator('#flight-sheet')).toBeVisible();
  await expect(page.locator('.route-library-panel')).toBeVisible();
  await expect(page.getByTestId('workspace-split-handle')).toBeVisible();
  await expect(page.getByRole('button', { name: '路径地图', exact: true })).toHaveCount(0);
  await expect(routeSearch).toHaveValue('R01');
  await routeTab.dragTo(page.getByRole('navigation', { name: '航班主视图' }));
  await expect(page.getByTestId('workspace-split-handle')).toHaveCount(0);
  await expect(routeSearch).toHaveValue('R01');
});

test('split view keeps filter controls unclipped within narrow pane', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '地图', exact: true }).dragTo(page.locator('.workspace'), { targetPosition: { x: 120, y: 240 } });
  const sheet = page.locator('#flight-sheet');
  const filterBtn = page.getByRole('button', { name: '过滤', exact: true });
  await expect(filterBtn).toBeVisible();
  const [sheetBox, btnBox] = await Promise.all([sheet.boundingBox(), filterBtn.boundingBox()]);
  expect(sheetBox).not.toBeNull();
  expect(btnBox).not.toBeNull();
  expect(btnBox!.x + btnBox!.width).toBeLessThanOrEqual(sheetBox!.x + sheetBox!.width + 1);
});

test('clicking a flight on map highlights sidebar item, switches left rail tabs, and opens detail from sidebar', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await page.getByRole('button', { name: '加入地图', exact: true }).first().click();
  await page.getByRole('button', { name: '地图', exact: true }).click();
  await page.getByRole('tab', { name: '图层' }).click();
  await page.getByRole('checkbox', { name: '仅显示当前页签轨迹/路径' }).uncheck();
  await page.getByRole('tab', { name: '路径' }).click();
  await expect(page.getByText('尚无地图展示路径')).toBeVisible();
  const mapEl = page.locator('#map[data-map-engine="deckgl"]');
  await expect(mapEl).toHaveAttribute('data-origin-badges', '1');
  const mapBox = await mapEl.boundingBox();
  expect(mapBox).not.toBeNull();
  await page.mouse.click(mapBox!.x + mapBox!.width / 2, mapBox!.y + mapBox!.height / 2);
  await expect(page.locator('.map-selection .selected-chip').first()).toHaveAttribute('data-highlighted', 'true');
  await page.locator('.map-selection .selected-chip').first().getByRole('button', { name: '查看观测记录', exact: true }).click();
  await expect(page.locator('.observations-view')).toBeVisible();
});

test('flight selection does not expose bulk OD backfill', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  const rows = page.locator('.sheet-table tbody [role="checkbox"]');
  for (const count of [1, 2]) {
    await rows.nth(count - 1).click();
    await expect(page.getByText(`已选 ${count} 架次`)).toBeVisible();
    await expect(page.getByRole('button', { name: /批量回填/ })).toHaveCount(0);
  }
});

test('observation editing persists a move and retains the deleted point in read-only history', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(20);
  await page.getByPlaceholder('航班号 / ID').fill('F22');
  await page.getByRole('button', { name: '过滤', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(1);
  const flightAction = page.locator('.sheet-table tbody .table-actions').first();
  const detail = page.locator('#flight-sheet').getByTitle('查看观测记录');
  await expect(detail).toHaveText('3');
  await expect(flightAction.getByTitle('查看观测记录')).toHaveCount(0);
  await expect(flightAction).toHaveCSS('position', 'sticky');
  await expect(detail).toBeInViewport();
  const wideWidth = (await flightAction.boundingBox())!.width;
  await page.setViewportSize({ width: 900, height: 800 });
  const narrowBounds = await flightAction.boundingBox();
  expect(narrowBounds!.width).toBeCloseTo(wideWidth, 0);
  // With the rail open the table falls below the 640px sticky-action breakpoint.
  await expect(flightAction).toHaveCSS('position', 'static');
  await detail.scrollIntoViewIfNeeded();
  await expect(detail).toBeInViewport();
  await detail.click();
  const table = page.getByRole('region', { name: '观测记录', exact: true });
  const rows = table.locator('tbody tr');
  await expect(rows).toHaveCount(3);
  const ids = await rows.evaluateAll(elements => elements.map(row => row.getAttribute('data-observation-id')));
  let moves = 0;
  page.on('request', request => { if (request.method() === 'POST' && request.url().endsWith('/move')) moves += 1; });
  await rows.nth(2).click();
  await page.getByRole('spinbutton', { name: '目标位置', exact: true }).fill('1');
  await table.focus();
  expect(moves).toBe(0);
  await page.keyboard.press('Enter');
  await expect(page.getByText('待保存', { exact: true })).toHaveCount(0);
  expect(moves).toBe(1);
  await expect(rows.first()).toHaveAttribute('data-observation-id', ids[2]!);
  expect(await rows.evaluateAll(elements => elements.map(row => row.getAttribute('data-observation-id')))).toEqual([ids[2], ids[0], ids[1]]);
  await page.reload();
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await page.locator('#flight-sheet').getByTitle('查看观测记录').click();
  await expect(rows.first()).toHaveAttribute('data-observation-id', ids[2]!);
  await rows.first().click();
  await expect(page.getByRole('spinbutton', { name: '目标位置' })).toBeFocused();
  await page.keyboard.press('Escape');
  await page.keyboard.press('Delete');
  await expect(rows).toHaveCount(2);
  await expect(page.getByText('共 2 条', { exact: true })).toBeVisible();
  await rows.first().click();
  await page.getByRole('button', { name: '全部观测点', exact: true }).click();
  await expect(rows).toHaveCount(3);
  await expect(rows.last()).toHaveAttribute('data-deleted', 'true');
  await expect(table.locator('.table-actions')).toHaveCount(0);
  await expect(page.getByRole('spinbutton', { name: '目标位置' })).toHaveCount(0);
  await expect(table.getByRole('columnheader', { name: /deleted|状态/ })).toHaveCount(0);
});


test('route action column stays pinned at a stable width while scrolling', async ({ page }) => {
  const listing = await (await page.request.get('/api/routes')).json();
  await page.route('**/api/routes?**', route => route.fulfill({ json: {
    ...listing, total: 1, total_pages: 1, page: 1,
    items: [{ route_id: 'fixed-actions', graph_id: listing.graph_id, movement: 'departure',
      stand_ref: 'A01', runway_ref: '01', runway_interface_node: '2', edge_count: 1,
      total_length_m: 100, flight_count: 1, status: 'candidate', note: '',
      matches_current_graph: true, source: 'matched' }],
  } }));
  await page.goto('/');
  await page.getByRole('button', { name: '路径库', exact: true }).click();
  const action = page.locator('.route-library-panel tbody .table-actions').first();
  await expect(action).toBeVisible();
  const original = (await action.boundingBox())!.width;
  // The 304px rail leaves a wide table at 1024px and a narrow one at 900px.
  await page.setViewportSize({ width: 1024, height: 800 });
  await expect(action).toHaveCSS('position', 'sticky');
  await expect(action).toBeInViewport();
  expect((await action.boundingBox())!.width).toBeCloseTo(original, 0);
  await action.evaluate(cell => { cell.closest('.overflow-auto')!.scrollLeft = 10000; });
  await expect(action).toBeInViewport();
  await page.setViewportSize({ width: 900, height: 800 });
  await expect(action).toHaveCSS('position', 'static');
  await action.evaluate(cell => { cell.closest('.overflow-auto')!.scrollLeft = 10000; });
  await expect(action).toBeInViewport();
});


async function observationPoint(page: import('@playwright/test').Page, sequence: number) {
  const map = page.locator('#map');
  const box = (await map.boundingBox())!;
  for (let x = box.x + 10; x < box.x + box.width - 10; x += 5) {
    const point = { x, y: box.y + box.height / 2 };
    await page.mouse.move(point.x, point.y);
    const tooltip = map.locator('.map-tooltip');
    if (await tooltip.isVisible() && (await tooltip.innerText()).split('\n')[0] === String(sequence)) return point;
  }
  throw new Error(`未找到观测点 ${sequence}`);
}

test('map observation picks select table rows and hand off shortcuts without moving the camera', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(20);
  await page.getByPlaceholder('航班号 / ID').fill('F20');
  await page.getByRole('button', { name: '过滤', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(1);
  await page.locator('#flight-sheet').getByTitle('查看观测记录').click();
  await page.getByRole('button', { name: '航班', exact: true }).dragTo(page.locator('.workspace'), { targetPosition: { x: 700, y: 240 } });
  const table = page.getByRole('region', { name: '观测记录', exact: true });
  const rows = table.locator('tbody tr');
  await expect(rows).toHaveCount(3);
  const ids = await rows.evaluateAll(elements => elements.map(row => row.getAttribute('data-observation-id')));
  await rows.nth(1).click();
  const map = page.locator('#map[data-map-engine="deckgl"]');
  await expect(map).toHaveAttribute('data-selected-observation', ids[1]!);
  const center = await observationPoint(page, 2);
  await page.mouse.move(center.x, center.y);
  await expect(map.locator('.map-tooltip')).toHaveText(/^2/);
  // Move the viewport away from the selected point's center, then retain that pan.
  await page.mouse.down();
  await page.mouse.move(center.x + 45, center.y + 25, { steps: 5 });
  await page.mouse.up();
  // Drag recognition consumes a few initial pixels; locate the rendered point after the pan.
  const hits: { x: number; y: number }[] = [];
  for (const dx of [0, 9, 18, 27, 36, 45, 54]) {
    for (const dy of [0, 5, 10, 15, 20, 25, 30]) {
      const candidate = { x: center.x + dx, y: center.y + dy };
      await page.mouse.move(candidate.x, candidate.y);
      const tooltip = map.locator('.map-tooltip');
      if (await tooltip.isVisible() && /^2/.test(await tooltip.textContent() ?? '')) hits.push(candidate);
    }
  }
  expect(hits.length).toBeGreaterThan(0);
  const point = {
    x: hits.reduce((sum, hit) => sum + hit.x, 0) / hits.length,
    y: hits.reduce((sum, hit) => sum + hit.y, 0) / hits.length,
  };
  const zoom = await map.getAttribute('data-zoom');
  await rows.first().click();
  await expect(map).toHaveAttribute('data-selected-observation', ids[0]!);
  await page.mouse.move(point.x, point.y);
  await expect(map.locator('.map-tooltip')).toHaveText(/^2/);
  await page.mouse.click(point.x, point.y);
  await expect(rows.nth(1)).toHaveAttribute('data-current', 'true');
  const mapTarget = map.getByRole('spinbutton', { name: '目标位置' });
  await expect(mapTarget).toBeFocused();
  await expect(mapTarget).toBeInViewport({ ratio: 1 });
  await page.screenshot({ path: test.info().outputPath('map-observation-editor.png') });
  await mapTarget.fill('1');
  await expect(map.getByRole('button', { name: '删除', exact: true })).toBeDisabled();
  await map.getByRole('button', { name: /^取消/ }).click();
  await expect(mapTarget).toHaveCount(0);
  await expect(rows.nth(1)).toHaveAttribute('data-observation-id', ids[1]!);
  await page.mouse.click(point.x, point.y);
  await expect(mapTarget).toBeFocused();
  await expect(map).toHaveAttribute('data-zoom', zoom!);
  await page.getByRole('spinbutton', { name: '目标位置', exact: true }).fill('1');
  await table.focus();
  await expect(rows.first()).toHaveAttribute('data-observation-id', ids[1]!);
  await page.keyboard.press('Escape');
  await expect(rows.nth(1)).toHaveAttribute('data-observation-id', ids[1]!);
  // Picking the same point again must also focus the position input.
  await page.mouse.click(point.x, point.y);
  await expect(page.getByRole('spinbutton', { name: '目标位置' })).toBeFocused();
  await page.keyboard.press('Escape');
  await page.keyboard.press('Delete');
  await expect(rows).toHaveCount(2);
  await expect(map).not.toHaveAttribute('data-selected-observation');
  await page.getByRole('button', { name: '全部观测点', exact: true }).click();
  await expect(rows).toHaveCount(3);
  await expect(page.getByText('只读', { exact: true })).toHaveCount(0);
  await expect(map.getByRole('button', { name: '删除', exact: true })).toHaveCount(0);
  await expect(page.getByRole('spinbutton', { name: '目标位置' })).toHaveCount(0);
  await table.focus();
  await page.keyboard.press('n');
  await expect(map).toHaveAttribute('data-observation-number-count', '2');
  await rows.nth(1).click();
  await expect(map).toHaveAttribute('data-selected-observation', ids[1]!);
  await expect(map).toHaveAttribute('data-observation-number-count', '3');
  await page.getByRole('button', { name: '航班列表', exact: true }).click();
  await expect(table).toHaveCount(0);
  await expect(map).not.toHaveAttribute('data-selected-observation');
  await expect(map).toHaveAttribute('data-observation-number-count', '2');
  await page.locator('#flight-sheet').getByTitle('查看观测记录').click();
  await page.getByRole('button', { name: '全部观测点', exact: true }).click();
  await expect(rows).toHaveCount(3);
  await expect(table.locator('[data-current=true]')).toHaveCount(0);
  await rows.nth(1).click();
  await expect(map).toHaveAttribute('data-observation-number-count', '3');
  await map.focus();
  await expect(map).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(map).not.toHaveAttribute('data-selected-observation');
  await expect(map).toHaveAttribute('data-observation-number-count', '2');
  await expect(table).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(table).toHaveCount(0);
});


test('map observation toolbar deletes only the picked point and retains table actions', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(20);
  await page.getByPlaceholder('航班号 / ID').fill('F16');
  await page.getByRole('button', { name: '过滤', exact: true }).click();
  await page.locator('#flight-sheet').getByTitle('查看观测记录').click();
  await page.getByRole('button', { name: '航班', exact: true }).dragTo(page.locator('.workspace'), { targetPosition: { x: 700, y: 240 } });
  const table = page.getByRole('region', { name: '观测记录', exact: true });
  const rows = table.locator('tbody tr');
  await expect(rows).toHaveCount(3);
  const id = await rows.nth(1).getAttribute('data-observation-id');
  const map = page.locator('#map');
  const point = await observationPoint(page, 2);
  await page.mouse.click(point.x, point.y);
  await expect(map).toHaveAttribute('data-selected-observation', id!);
  await expect(rows.nth(1).getByRole('button', { name: /^删除/ })).toBeEnabled();
  await map.getByRole('button', { name: '删除', exact: true }).click();
  await expect(rows).toHaveCount(2);
  await expect(table.locator(`[data-observation-id="${id}"]`)).toHaveCount(0);
  await expect(map).not.toHaveAttribute('data-selected-observation');
  await expect(map.getByRole('spinbutton')).toHaveCount(0);
  await expect(table).toBeFocused();
});

test('overlapping map observations select by identity and scroll the table to the picked row', async ({ page }) => {
  await page.route('**/api/flights/*?all_fields=*', async route => {
    const response = await route.fetch();
    const detail = await response.json();
    const base = detail.observations[1];
    detail.observations = Array.from({ length: 120 }, (_, index) => ({
      ...base, observation_id: String(9000 + index), record_index: index + 1,
    }));
    detail.observation_total = 120;
    await route.fulfill({ json: detail });
  });
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(20);
  await page.locator('#flight-sheet').getByTitle('查看观测记录').first().click();
  await page.getByRole('button', { name: '航班', exact: true }).dragTo(page.locator('.workspace'), { targetPosition: { x: 700, y: 240 } });
  const table = page.getByRole('region', { name: '观测记录', exact: true });
  await expect(table.locator('tbody tr')).toHaveCount(120);
  await table.locator('tbody tr').first().click();
  const map = page.locator('#map');
  const point = await observationPoint(page, 120);
  await page.mouse.click(point.x, point.y);
  const picked = table.locator('[data-observation-id="9119"]');
  await expect(picked).toHaveAttribute('data-current', 'true');
  await expect(picked).toBeInViewport();
  await expect(page.getByRole('spinbutton', { name: '目标位置' })).toBeFocused();
  await expect(map).toHaveAttribute('data-selected-observation', '9119');
  await expect(table.locator('[data-observation-id="9000"]')).not.toHaveAttribute('data-current', 'true');
  await expect.poll(() => page.locator('.observations-content').evaluate(element => element.scrollTop)).toBeGreaterThan(0);
});


test('N toggles observation numbers and a map point opens its table without changing zoom', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(20);
  await page.getByPlaceholder('航班号 / ID').fill('F18');
  await page.getByRole('button', { name: '过滤', exact: true }).click();
  await expect(page.locator('.sheet-table tbody tr')).toHaveCount(1);
  await page.getByRole('button', { name: '加入地图', exact: true }).click();
  await page.getByRole('button', { name: '地图', exact: true }).click();
  const map = page.locator('#map');
  // N operates on the current flight, which is assigned after geometry arrives.
  await expect(map).toHaveAttribute('data-origin-badges', '1');
  await expect(map).toHaveAttribute('data-observation-numbers', 'false');
  await expect(map).toHaveAttribute('data-observation-number-count', '0');
  await expect(page.getByRole('button', { name: /显示序号/ })).toHaveCount(0);
  const box = (await map.boundingBox())!;
  await map.focus();
  await expect(map).toBeFocused();
  await page.keyboard.press('n');
  await expect(map).toHaveAttribute('data-observation-number-count', '3');
  const zoom = await map.getAttribute('data-zoom');
  const camera = await map.getAttribute('data-camera');
  let point: { x: number; y: number } | null = null;
  for (let x = box.x + 20; x < box.x + box.width - 20; x += 10) {
    const candidate = { x, y: box.y + box.height / 2 };
    await page.mouse.move(candidate.x, candidate.y);
    if (await map.locator('.map-tooltip').isVisible() && /^2/.test(await map.locator('.map-tooltip').textContent() ?? '')) { point = candidate; break; }
  }
  expect(point).not.toBeNull();
  await page.mouse.click(point!.x, point!.y);
  const table = page.getByRole('region', { name: '观测记录', exact: true });
  await expect(table).toBeVisible();
  await expect(page.getByRole('spinbutton', { name: '目标位置' })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(table).toBeFocused();
  const selected = table.locator('tr[data-current="true"]');
  const selectedId = await selected.getAttribute('data-observation-id');
  await page.keyboard.press('ArrowUp');
  await page.keyboard.press('ArrowDown');
  await expect(selected).toHaveAttribute('data-observation-id', selectedId!);
  await expect(page.locator('.observations-view header strong')).toHaveText('F18');
  await expect(page.getByRole('button', { name: '快捷键', exact: true })).toHaveCount(0);
  await expect(table.getByRole('button', { name: '定位', exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: '清除定位点', exact: true })).toHaveCount(0);
  await expect(table.locator('tbody tr').nth(1)).toHaveAttribute('data-current', 'true');
  await expect(map).toHaveAttribute('data-zoom', zoom!);
  await expect(map).toHaveAttribute('data-camera', camera!);
  await page.keyboard.press('n');
  await expect(map).toHaveAttribute('data-observation-numbers', 'false');
  await expect(map).toHaveAttribute('data-observation-number-count', '1');
  const target = page.getByRole('spinbutton', { name: '目标位置', exact: true });
  await target.press('n');
  await expect(map).toHaveAttribute('data-observation-numbers', 'false');
  await target.fill('1');
  await expect(table.locator('tbody tr').first()).toHaveAttribute('data-current', 'true');
  await expect(table.locator('tbody tr').first()).toContainText('待保存');
  await expect(map).toHaveAttribute('data-zoom', zoom!);
  await expect(map).toHaveAttribute('data-camera', camera!);
  await target.press('Escape');
  await expect(table.locator('tbody tr').nth(1)).toHaveAttribute('data-current', 'true');
  await page.screenshot({ path: test.info().outputPath('observation-selection.png') });
  await page.keyboard.press('m');
  await expect(page.getByRole('button', { name: '确认提交' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(table).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(table).toHaveCount(0);
  await expect(map).toBeVisible();
  await expect(page.getByTestId('workspace-split-handle')).toHaveCount(0);
});


test('flight workflow browses the surface without exposing graph editing commands', async ({ page }) => {
  const graphCommands: string[] = [];
  page.on('request', request => {
    const path = new URL(request.url()).pathname;
    if (request.method() === 'POST' && /^\/api\/(undo|save|finish|update-node|update-edge|draw-connection|add-node|stand-clusters)(?:\/|$)/.test(path)) graphCommands.push(path);
  });
  await page.goto('/');
  await page.getByRole('button', { name: '搜索', exact: true }).click();
  await page.getByPlaceholder('节点 ID 或边 ID').fill('1');
  await page.getByRole('button', { name: '选中', exact: true }).click();
  await expect(page.locator('.details')).toBeVisible();
  await expect(page.getByRole('button', { name: '编辑图', exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: '保存属性', exact: true })).toHaveCount(0);
  await page.getByRole('tab', { name: '图层', exact: true }).click();
  await expect(page.getByRole('checkbox', { name: /来源线/ })).toHaveCount(0);
  expect(graphCommands).toEqual([]);
});


test('actual flight root restores and changes its split layout without loading graph editing', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('airport-workbench.map-split-width', '60'));
  const scripts: string[] = [];
  page.on('request', request => { if (request.resourceType() === 'script') scripts.push(request.url()); });
  await page.goto('/');
  const workspace = page.locator('.workspace');
  await page.getByRole('button', { name: '地图', exact: true }).dragTo(workspace, { targetPosition: { x: 120, y: 240 } });
  const handle = page.getByTestId('workspace-split-handle');
  await expect(handle).toBeVisible();
  await expect.poll(() => page.evaluate(() => Number(localStorage.getItem('airport-workbench.map-split-width')))).toBeCloseTo(60, 0);
  const box = await handle.boundingBox();
  expect(box).not.toBeNull();
  await page.mouse.move(box!.x + box!.width / 2, box!.y + box!.height / 2);
  await page.mouse.down();
  await expect(workspace).toHaveClass(/splitter-resizing/);
  await page.mouse.move(box!.x + 50, box!.y + box!.height / 2);
  await page.mouse.up();
  await expect(workspace).not.toHaveClass(/splitter-resizing/);
  await expect.poll(() => page.evaluate(() => Number(localStorage.getItem('airport-workbench.map-split-width')))).toBeGreaterThan(60);
  await page.getByRole('button', { name: '地图', exact: true }).dragTo(page.getByRole('navigation', { name: '航班主视图' }));
  await expect(handle).toHaveCount(0);
  await expect(page.getByRole('button', { name: '编辑图', exact: true })).toHaveCount(0);
  expect(scripts.some(url => /\/GraphWorkspace[-.]/.test(url))).toBe(false);
});


test('stand locate reveals the map from a flight-route split and consumes the new focus after remount', async ({ page }) => {
  await page.route('**/api/routes/coverage', route => route.fulfill({ json: {
    fine_od_rate: 0, effective_od_rate: 0, fine_covered_ods: 0, effective_covered_ods: 0, total_ods: 2,
    effective_covered_stands: 0, total_stands: 1, clustered_stands: 0, cluster_count: 0,
    covered_runways: 0, total_runways: 0, uncovered_runways: [], by_movement: [],
    uncovered_clusters: [], uncovered_unclustered_stands: ['A01'],
  } }));
  await page.goto('/');
  const map = page.locator('#map');
  await expect(map).toBeVisible();
  const box = await map.boundingBox();
  expect(box).not.toBeNull();
  await page.mouse.move(box!.x + box!.width / 2, box!.y + box!.height / 2);
  await page.mouse.down();
  await page.mouse.move(box!.x + box!.width / 2 + 180, box!.y + box!.height / 2 + 100, { steps: 8 });
  await page.mouse.up();
  const cameraBefore = await map.getAttribute('data-camera');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  await page.getByRole('button', { name: '路径库', exact: true }).dragTo(page.locator('.workspace'), { targetPosition: { x: 700, y: 240 } });
  await expect(page.getByTestId('workspace-split-handle')).toBeVisible();
  await expect(map).toHaveCount(0);
  await page.getByRole('button', { name: '覆盖率', exact: true }).click();
  await page.getByRole('button', { name: /未覆盖独立机位/ }).click();
  const dialog = page.getByRole('dialog', { name: '覆盖率概览' });
  await expect(dialog).toBeVisible();
  await expect(page.locator('.right-rail')).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await page.getByRole('button', { name: '覆盖率', exact: true }).click();
  await dialog.getByRole('button', { name: 'A01', exact: true }).click();
  await expect(dialog).toBeHidden();
  await expect(page.locator('.right-rail')).toHaveCount(0);
  await expect(map).toBeVisible();
  await expect(map).not.toHaveAttribute('data-camera', cameraBefore!);
  await expect.poll(async () => JSON.parse((await map.getAttribute('data-camera'))!).longitude).toBeCloseTo(116.5925, 3);
  await expect.poll(async () => JSON.parse((await map.getAttribute('data-camera'))!).latitude).toBeCloseTo(40.07, 3);
});

test('observation shortcuts follow the inspected flight and restore the split on Escape', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  const flights = page.locator('tr[data-flight-key]');
  const second = await flights.nth(1).getAttribute('data-flight-key');
  await flights.first().getByRole('button', { name: '巡检此航班' }).click();
  await page.locator('#flight-sheet').focus();
  await page.keyboard.press('Enter');
  const table = page.getByRole('region', { name: '观测记录', exact: true });
  await table.focus();
  await page.keyboard.press('ArrowDown');
  await expect(table.locator('tbody tr').first()).toHaveAttribute('data-current', 'true');
  await page.keyboard.press('w');
  const runway = page.getByRole('dialog', { name: /编辑 .* 跑道/ });
  await expect(runway).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(runway).toBeHidden();
  await expect(table).toBeFocused();
  await page.keyboard.press('m');
  await expect(page.getByRole('button', { name: '确认提交' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('button', { name: '确认提交' })).toBeHidden();
  const heading = page.locator('.observations-view header strong');
  const first = await heading.innerText();
  await page.keyboard.press('ArrowRight');
  await expect(heading).toBeVisible();
  await expect(heading).not.toHaveText(first);
  await page.keyboard.press('Escape');
  await expect(page.getByRole('button', { name: '观测记录', exact: true })).toHaveCount(0);
  await expect(page.getByTestId('workspace-split-handle')).toBeVisible();
  await expect(page.locator('tr[data-flight-key][data-current="true"]')).toHaveAttribute('data-flight-key', second!);
});

test('focused flight backfills only the observed stand after a failed match', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '航班', exact: true }).click();
  const row = page.locator('tr[data-flight-key="departure:F03"]');
  await row.getByRole('button', { name: '巡检此航班' }).click();
  const rail = page.locator('.map-selection');
  const apply = rail.getByRole('button', { name: '回填 OD' });
  await expect(rail.getByRole('button', { name: /轨迹解码/ })).toHaveCount(0);
  await expect(apply).toBeDisabled();
  const submitted = page.waitForResponse(r => r.url().endsWith('/api/matches') && r.request().method() === 'POST');
  await page.keyboard.press('m');
  await page.getByRole('button', { name: '确认提交' }).click();
  expect((await submitted).request().postDataJSON()).toEqual({
    flight_keys: ['departure:F03'], force: true,
  });
  await expect(apply).toBeEnabled({ timeout: 12000 });
  await expect(rail.getByRole('button', { name: '回填跑道' })).toBeDisabled();
  const saved = page.waitForResponse(r => r.url().endsWith('/api/od-backfill'));
  await apply.click();
  expect(await (await saved).json()).toEqual({ updated: 1, skipped: 0, preserved: 0, invalidated: 1, invalidated_keys: ['departure:F03'] });
  await expect(apply).toBeDisabled();
  await expect(row).toContainText('A01');
  await expect(row).toHaveAttribute('data-current', 'true');
  const detail = await page.request.get('/api/flights/departure:F03');
  expect(await detail.json()).toMatchObject({ summary: { stand_position: 'A01' }, match: { status: 'unmatched', has_path: false } });
});
