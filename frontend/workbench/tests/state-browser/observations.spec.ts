import { test, expect } from '@playwright/test';
import type { Page } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  await page.route('**/api/flights/*/surface?**', route => route.fulfill({ json: {
    graph_id: 'graph', timing: null, physical: null, candidate: null,
  } }));
});

async function observations(page: Page, withConflicts = false, withMap = false, matched = false) {
  let ids = ['1', '2', '3', '4'];
  const writes: { method: string; path: string; body: Record<string, unknown> | null }[] = [];
  await page.route('**/api/state', route => route.fulfill({ json: { flight_mode: true, graph_id: 'graph', revision: 1 } }));
  await page.route('**/api/match-issues', route => route.fulfill({ json: { count: 0, flight_keys: [] } }));
  await page.route('**/api/flights/B/geometry', route => route.fulfill({ json: {
    flight_key: 'B', flight_id: 'B', flight: { type: 'FeatureCollection', features: [] }, path: null,
    match: { status: 'unmatched' },
  } }));
  await page.route('**/api/flights/B?**', route => {
    if (new URL(route.request().url()).searchParams.get('all_fields') === 'true') {
      const original = ['1', '2', '3', '4', '5', '6'];
      return route.fulfill({ json: {
        summary: { flight_key: 'B', flight_id: 'B' }, all_fields: true, observation_total: original.length,
        observations: original.map((id, index) => ({ observation_id: id, record_index: index + 1, longitude: id === '5' ? 1 : Number(id),
          latitude: 40, deleted: id === '6', source_month: '2024-06' })),
        observation_columns: ['record_index', 'deleted', 'longitude', 'latitude', 'source_month'],
        match: { status: 'unmatched' },
      } });
    }
    return route.fulfill({ json: {
      summary: { flight_key: 'B', flight_id: 'B', flight_number: matched ? 'CA1234' : 'B', movement_type: 'arrival' }, all_fields: false,
      observation_total: ids.length,
      observations: ids.map((id, i) => ({ observation_id: id, record_index: i + 1, record_count: id === '1' ? 2 : 1, longitude: Number(id), latitude: 40 })),
      observation_columns: ['record_index', 'record_count', 'longitude', 'latitude'], match: { status: matched ? 'success' : 'unmatched', diagnostics: withConflicts ? { phase1_result: 'label_conflict', conflicts: ['stand', 'runway'], decoded_od: { stand: '001', runways: ['01'] }, reported_stand: '002', reported_runway: '02' } : null },
    } });
  });
  await page.route('**/api/flights/B/observations/**', async route => {
    const request = route.request();
    const url = new URL(request.url());
    const id = url.pathname.split('/')[5];
    const body = request.method() === 'POST' ? request.postDataJSON() : null;
    writes.push({ method: request.method(), path: url.pathname, body });
    ids = ids.filter(value => value !== id);
    if (body) ids.splice(ids.indexOf(body.anchor_id) + Number(body.placement === 'after'), 0, id);
    return route.fulfill({ status: 204 });
  });
  await page.goto('/tests/state-browser/harness.html' + (withMap ? '?observation-map' : ''));
  await page.getByRole('button', { name: 'open B' }).click();
  const table = page.getByRole('region', { name: '观测记录', exact: true });
  await expect(table.locator('tbody tr')).toHaveCount(4);
  return { table, writes,
    order: () => table.locator('tbody tr').evaluateAll(rows => rows.map(row => row.getAttribute('data-observation-id'))) };
}

test('surface dialog shows UTC rollover and loads a stem without borrowing a link', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1080 });
  let expanded = 0;
  // StrictMode cancels the initial mount. Count completed detail requests.
  page.on('requestfinished', request => {
    if (request.url().endsWith('/api/flights/B/surface?paths=true')) expanded++;
  });
  await page.route('**/api/flights/B/surface?**', route => {
    const paths = new URL(route.request().url()).searchParams.get('paths') === 'true';
    return route.fulfill({ json: {
      graph_id: 'graph', relations: { track_role: 'single', paired_flight: 'CA123',
        arrival_stand: '501', departure_stand: '503', dwell_min: 83, tow_status: 'suspected_tow', tow_confidence: 'high' },
      timing: { runway_seconds: 120, taxi_seconds: 240, tier: 'estimated',
        events: ['2024-07-01T23:59:00Z', '2024-07-02T00:01:00Z', '2024-07-02T00:05:00Z'].map((time, index) => ({ time, source: index === 0 ? 'track_fit' : 'track_observed' })) },
      physical: { route_id: 'r-one', stem_id: 's-one', link_id: 'l-one' },
      candidate: paths ? { route_id: null, stem_id: 's-two', link_id: null,
        inference_method: 'same_od_track', confidence_grade: 'high' } : null,
    } });
  });
  await observations(page, false, false, true);
  await expect(page.getByText('2024-07-02 00:01:00')).toHaveCount(0);
  expect(expanded).toBe(0);
  const button = page.getByRole('button', { name: '地面详情', exact: true });
  await button.click();
  const dialog = page.getByRole('dialog', { name: '地面详情' });
  await expect(dialog.getByText('2024-07-02 00:01:00')).toBeVisible();
  expect(expanded).toBe(1);
  await expect(dialog.getByText('疑似拖拽')).toBeVisible();
  await expect(dialog.getByText('501 → 503')).toBeVisible();
  const candidate = dialog.getByRole('region', { name: '路径库推断' });
  await expect(candidate).toContainText('仅主段');
  await expect(candidate).toContainText('s-two');
  await expect(candidate).not.toContainText('l-one');
  await dialog.screenshot({ path: test.info().outputPath('surface-dialog.png') });
  await page.keyboard.press('Escape');
  await expect(button).toBeFocused();
  await expect(page.getByText('路径库推断')).toHaveCount(0);
});

async function preview(page: Page, position: number) {
  await page.getByRole('spinbutton', { name: '目标位置', exact: true }).fill(String(position));
  await page.getByRole('region', { name: '观测记录', exact: true }).focus();
}

test('target preview submits one anchored move only on Enter and keeps narrow actions reachable', async ({ page }) => {
  const ui = await observations(page);
  await ui.table.locator('[data-observation-id="3"]').click();
  await preview(page, 1);
  expect(await ui.order()).toEqual(['3', '1', '2', '4']);
  expect(ui.writes).toHaveLength(0);
  await expect(page.getByText('待保存', { exact: true })).toBeVisible();
  await page.keyboard.press('Enter');
  await expect.poll(() => ui.writes.length).toBe(1);
  expect(ui.writes[0].body).toEqual({ anchor_id: '1', placement: 'before' });
  await expect(page.getByText('待保存', { exact: true })).toHaveCount(0);
  expect(await ui.order()).toEqual(['3', '1', '2', '4']);
  await page.setViewportSize({ width: 500, height: 800 });
  const actions = ui.table.locator('tbody tr').first().locator('.table-actions');
  await actions.scrollIntoViewIfNeeded();
  const bounds = await actions.evaluate(cell => {
    const rect = cell.getBoundingClientRect();
    const container = cell.closest('.observations-content')!.getBoundingClientRect();
    return { width: rect.width, left: rect.left, right: rect.right,
      containerLeft: container.left, containerRight: container.right };
  });
  expect(bounds.width).toBeGreaterThanOrEqual(52);
  expect(bounds.left).toBeGreaterThanOrEqual(bounds.containerLeft);
  expect(bounds.right).toBeLessThanOrEqual(bounds.containerRight + 1);
});

test('Escape, selecting another row and returning to origin cancel without writing', async ({ page }) => {
  const ui = await observations(page);
  await ui.table.locator('[data-observation-id="3"]').click();
  await page.keyboard.press('ArrowUp');
  await page.keyboard.press('ArrowDown');
  expect(await ui.order()).toEqual(['1', '2', '3', '4']);
  await preview(page, 1);
  await page.keyboard.press('Escape');
  expect(await ui.order()).toEqual(['1', '2', '3', '4']);
  await preview(page, 2);
  await ui.table.locator('[data-observation-id="4"]').click();
  expect(await ui.order()).toEqual(['1', '2', '3', '4']);
  await preview(page, 1);
  await preview(page, 4);
  await page.keyboard.press('Enter');
  expect(ui.writes).toHaveLength(0);
  await preview(page, 1);
  await page.getByRole('button', { name: 'navigate routes' }).click();
  await page.getByRole('button', { name: 'open B' }).click();
  expect(await ui.order()).toEqual(['1', '2', '3', '4']);
  expect(ui.writes).toHaveLength(0);
});

test('Delete discards the preview and deletes only the selected observation', async ({ page }) => {
  const ui = await observations(page);
  await ui.table.locator('[data-observation-id="3"]').click();
  await preview(page, 1);
  await page.keyboard.press('Delete');
  await expect(ui.table.locator('tbody tr')).toHaveCount(3);
  expect(await ui.order()).toEqual(['1', '2', '4']);
  expect(ui.writes).toHaveLength(1);
  expect(ui.writes[0].method).toBe('DELETE');
  expect(ui.writes[0].path.endsWith('/observations/3')).toBe(true);
});

test('post-save refresh failures can retry reads without repeating the move', async ({ page }) => {
  const ui = await observations(page);
  let failing = true;
  await page.route('**/api/flights/B/geometry', route => failing
    ? route.fulfill({ status: 503, json: {} })
    : route.fulfill({ json: { flight_key: 'B', flight_id: 'B', flight: { type: 'FeatureCollection', features: [] }, path: null, match: { status: 'unmatched' } } }));
  await ui.table.locator('[data-observation-id="3"]').click();
  await preview(page, 2);
  await page.keyboard.press('Enter');
  await expect(page.getByRole('alert')).toContainText('已保存，刷新失败');
  await expect(page.getByText('待保存', { exact: true })).toHaveCount(0);
  failing = false;
  await page.getByRole('button', { name: '刷新', exact: true }).click();
  await expect(page.getByRole('alert')).toHaveCount(0);
  expect(ui.writes).toHaveLength(1);
  expect(await ui.order()).toEqual(['1', '3', '2', '4']);
});


test('target position previews the final index and commits once, while input editing stays local', async ({ page }) => {
  const ui = await observations(page);
  await ui.table.locator('[data-observation-id="4"]').click();
  const target = page.getByRole('spinbutton', { name: '目标位置', exact: true });
  await expect(target).toHaveValue('4');
  await target.fill('1');
  expect(await ui.order()).toEqual(['4', '1', '2', '3']);
  expect(ui.writes).toHaveLength(0);
  await target.fill('0');
  await target.press('Enter');
  expect(ui.writes).toHaveLength(0);
  await target.fill('3');
  expect(await ui.order()).toEqual(['1', '2', '4', '3']);
  await target.press('Escape');
  expect(await ui.order()).toEqual(['1', '2', '3', '4']);
  await expect(target).toHaveValue('4');
  await target.fill('1');
  await target.press('Delete');
  expect(ui.writes).toHaveLength(0);
  await target.fill('1');
  await target.press('Enter');
  await expect.poll(() => ui.writes.length).toBe(1);
  expect(ui.writes[0].body).toEqual({ anchor_id: '1', placement: 'before' });
  await expect(ui.table.locator('tbody tr').first()).toHaveAttribute('data-observation-id', '4');
});

test('observation diagnostics use the shared supplementary status labels without writing data', async ({ page }) => {
  const ui = await observations(page, true);
  for (const label of ['机位冲突', '跑道冲突']) {
    const badge = page.locator('.observations-view .workbench-status').filter({ hasText: label });
    await expect(badge).toHaveCSS('height', '20px');
    await expect(badge).toHaveCSS('color', 'rgb(200, 100, 40)');
    await expect(badge.locator('[aria-hidden="true"]')).toHaveCount(0);
  }
  expect(ui.writes).toHaveLength(0);
});

test('raw history is read-only and returns to the effective coordinate representative', async ({ page }) => {
  const ui = await observations(page, false, true);
  const points = page.getByTestId('map-points').getByRole('button');
  await expect(points).toHaveCount(4);
  const target = page.getByRole('spinbutton', { name: '目标位置' });
  await points.nth(2).click();
  await expect(target).toBeFocused();
  await page.keyboard.press('2');
  await expect(target).toHaveValue('2');
  await page.keyboard.press('Escape');
  await expect(ui.table).toBeFocused();
  await page.keyboard.press('ArrowDown');
  await expect(ui.table).toBeFocused();
  await expect(target).toHaveValue('4');
  const toggle = page.getByRole('button', { name: '全部观测点' });
  await expect(ui.table.getByText('记录数')).toBeVisible();
  await expect(ui.table.locator('tbody tr').first().locator('td').nth(1)).toHaveText('2');
  await ui.table.locator('[data-observation-id="1"]').click();
  await expect(target).toBeFocused();
  await page.keyboard.press('2');
  await expect(target).toHaveValue('2');
  await expect(toggle).toBeDisabled();
  await page.keyboard.press('Escape');
  await toggle.click();
  await expect(ui.table.locator('tbody tr')).toHaveCount(6);
  await expect(ui.table.getByRole('columnheader', { name: /deleted|状态/ })).toHaveCount(0);
  const deleted = ui.table.locator('tr[data-deleted=true]');
  await expect(deleted).toHaveCount(1);
  await expect(deleted.locator('td')).toHaveCount(4);
  await expect(deleted.getByText('已删除')).toHaveClass('sr-only');
  await page.setViewportSize({ width: 500, height: 800 });
  await page.locator('.observations-content').evaluate(el => { el.scrollLeft = el.scrollWidth; });
  const stroke = await deleted.evaluate(row => {
    const style = getComputedStyle(row, '::after');
    return { color: style.backgroundColor, height: style.height, pointer: style.pointerEvents,
      gap: Math.abs(parseFloat(style.width) - row.getBoundingClientRect().width) };
  });
  expect(stroke.gap).toBeLessThan(1);
  expect(stroke).toMatchObject({ color: 'rgb(0, 0, 0)', height: '1px', pointer: 'none' });
  await page.screenshot({ path: test.info().outputPath('deleted-row.png') });
  await expect(ui.table.getByText('来源月份')).toBeVisible();
  await expect(ui.table.getByText('操作')).toHaveCount(0);
  await expect(ui.table.getByRole('button')).toHaveCount(0);
  await expect(points).toHaveCount(4);
  const map = page.getByTestId('map-points');
  await expect(map).toHaveAttribute('data-base-trajectory', 'true');
  await ui.table.locator('[data-observation-id="5"]').click();
  await expect(points).toHaveCount(4);
  await expect(points.first()).toHaveAttribute('aria-pressed', 'true');
  await expect(ui.table.locator('[data-current=true]')).toHaveAttribute('data-observation-id', '5');
  await expect(page.getByRole('spinbutton')).toHaveCount(0);
  await page.keyboard.press('Delete');
  await page.keyboard.press('Enter');
  await page.keyboard.press('ArrowDown');
  await expect(ui.table.locator('[data-current=true]')).toHaveAttribute('data-observation-id', '6');
  await expect(points).toHaveCount(5);
  await expect(points.last()).toHaveAttribute('aria-pressed', 'true');
  await expect(points.last()).toHaveText('6');
  await expect(map).toHaveAttribute('data-base-trajectory', 'true');
  await page.keyboard.press('ArrowUp');
  await expect(points).toHaveCount(4);
  await page.getByRole('button', { name: '有效观测点' }).click();
  await expect(points).toHaveCount(4);
  await expect(points.first()).toHaveAttribute('aria-pressed', 'true');
  await expect(ui.table.locator('[data-current=true]')).toHaveAttribute('data-observation-id', '1');
  await expect(page.getByRole('spinbutton')).toHaveValue('1');
  expect(ui.writes).toHaveLength(0);
});

test('deleted point is temporary and clears on repeat pick, replacement or Escape', async ({ page }) => {
  const ui = await observations(page, false, true);
  await page.getByRole('button', { name: '全部观测点' }).click();
  const deleted = ui.table.locator('tr[data-deleted=true]');
  const map = page.getByTestId('map-points');
  const marker = map.locator('[data-point-id="6"]');
  await expect(deleted).toBeVisible();
  await expect(marker).toHaveCount(0);
  await deleted.click();
  await expect(marker).toHaveCount(1);
  await expect(map).toHaveAttribute('data-base-trajectory', 'true');
  await deleted.click();
  await expect(marker).toHaveCount(0);
  await deleted.click();
  await marker.click();
  await expect(marker).toHaveCount(0);
  await deleted.click();
  await ui.table.locator('tbody tr').first().click();
  await expect(marker).toHaveCount(0);
  await deleted.click();
  await page.keyboard.press('Escape');
  await expect(marker).toHaveCount(0);
  await expect(ui.table).toBeFocused();
  await expect(ui.table.locator('[data-current=true]')).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(ui.table).toHaveCount(0);
  expect(ui.writes).toHaveLength(0);
});

test('an empty or invalid target discards the previous move at every save entry', async ({ page }) => {
  const ui = await observations(page, false, true);
  await ui.table.locator('[data-observation-id="4"]').click();
  const target = page.getByRole('spinbutton', { name: '目标位置' });
  const save = page.getByRole('button', { name: '保存 (Enter)' });
  const map = page.getByTestId('map-points');
  for (const value of ['', '20', '0', '1.5', '-1']) {
    await target.fill('2');
    await expect(save).toBeVisible();
    await expect(map).toHaveAttribute('data-base-trajectory', 'false');
    await target.fill(value);
    await expect(target).toHaveValue(value);
    await expect(target).toHaveAttribute('aria-invalid', 'true');
    await expect(save).toHaveCount(0);
    await expect(map).toHaveAttribute('data-base-trajectory', 'true');
    expect(await ui.order()).toEqual(['1', '2', '3', '4']);
    await target.press('Enter');
    await ui.table.press('Enter');
    expect(ui.writes).toHaveLength(0);
  }
  await target.fill('3');
  await save.click();
  await expect.poll(() => ui.writes.length).toBe(1);
  expect(ui.writes[0].body).toEqual({ anchor_id: '3', placement: 'before' });
});
