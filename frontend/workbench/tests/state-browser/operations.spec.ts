import { expect, test } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  await page.route('**/api/state', route => route.fulfill({
    json: {
      flight_mode: true, graph_id: 'graph',
      revision: 1,
      edges: { type: 'FeatureCollection', features: [] },
      nodes: { type: 'FeatureCollection', features: [] },
    },
  }));
});

test('filtered selection ignores late results after switching filters and rolls back failed requests', async ({ page }) => {
  let releaseA!: () => void;
  const holdA = new Promise<void>(resolve => { releaseA = resolve; });
  let startedA = false;
  let finishedA = false;
  let failures = 0;
  await page.route('**/api/flight-selection?**', async route => {
    const q = new URL(route.request().url()).searchParams.get('q')!;
    if (q === 'A') { startedA = true; await holdA; }
    if (q === 'F' && ++failures === 1) return route.fulfill({ status: 503, json: {} });
    await route.fulfill({ json: { flight_keys: [`${q}1`, `${q}2`], count: 2 } }).catch(() => {});
    if (q === 'A') finishedA = true;
  });
  await page.goto('/tests/state-browser/harness.html?operations');
  await page.getByRole('button', { name: 'select results', exact: true }).click();
  await expect.poll(() => startedA).toBe(true);
  await page.getByRole('button', { name: 'filter B' }).click();
  await page.getByRole('button', { name: 'select results', exact: true }).click();
  await expect(page.getByTestId('selected-keys')).toHaveText('B1,B2');
  releaseA();
  await expect.poll(() => finishedA).toBe(true);
  await expect(page.getByTestId('selected-keys')).toHaveText('B1,B2');
  await page.getByRole('button', { name: 'filter A' }).click();
  await expect(page.getByTestId('selection-checked')).toHaveText('false');
  await page.getByRole('button', { name: 'filter failing' }).click();
  await page.getByRole('button', { name: 'select results', exact: true }).click();
  await expect(page.getByTestId('operation-error')).toContainText('请求失败');
  await expect(page.getByTestId('selection-checked')).toHaveText('false');
  await page.getByRole('button', { name: 'select results', exact: true }).click();
  await expect(page.getByTestId('selected-keys')).toHaveText('F1,F2');
  await expect(page.getByTestId('selection-checked')).toHaveText('true');
  await page.getByRole('button', { name: 'deselect results', exact: true }).click();
  await expect(page.getByTestId('selected-keys')).toBeEmpty();
});

test('all 53 anomaly routes are considered after confirmation and partial failures are counted accurately', async ({ page }) => {
  let requestedIds: string[] = [];
  await page.route('**/api/routes/compact-batch', route => {
    const body = route.request().postDataJSON() as { route_ids: string[] };
    requestedIds = body.route_ids;
    const items = body.route_ids
      .filter(id => id !== 'R7')
      .map(id => ({
        route: { route_id: id, movement: 'arrival', stand_ref: 'A', runway_ref: '01' },
        edges: [],
      }));
    return route.fulfill({ json: { items } });
  });
  await page.goto('/tests/state-browser/harness.html?operations');
  await page.getByRole('button', { name: '异常加入地图', exact: true }).click();
  await expect(page.getByRole('alertdialog')).toContainText('53 条异常路径');
  expect(requestedIds).toHaveLength(0);
  await page.getByRole('button', { name: '继续加入' }).click();
  await expect(page.getByTestId('route-count')).toHaveText('52');
  await expect(page.getByTestId('operation-status')).toContainText('52 条异常路径');
  await expect(page.getByTestId('operation-status')).toContainText('1 条加载失败');
  expect(requestedIds).toHaveLength(53);
});

for (const action of ['取消加载', 'clear routes']) test(`${action} prevents late anomaly responses from restoring the map`, async ({ page }) => {
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  let requested = 0;
  let fulfilled = 0;
  await page.route('**/api/routes/compact-batch', async route => {
    const body = route.request().postDataJSON() as { route_ids: string[] };
    requested += 1;
    await hold;
    await route.fulfill({
      json: {
        items: body.route_ids.map(id => ({
          route: { route_id: id, movement: 'arrival', stand_ref: 'A', runway_ref: '01' },
          edges: [],
        })),
      },
    }).catch(() => {});
    fulfilled += 1;
  });
  await page.goto('/tests/state-browser/harness.html?operations');
  await page.getByRole('button', { name: '异常加入地图', exact: true }).click();
  await page.getByRole('button', { name: '继续加入' }).click();
  await expect.poll(() => requested).toBe(1);
  await page.getByRole('button', { name: action, exact: true }).click();
  release();
  await expect.poll(() => fulfilled).toBe(1);
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await expect(page.getByTestId('route-count')).toHaveText('0');
  await expect(page.getByTestId('operation-status')).toHaveText('已取消加载异常路径');
  expect(requested).toBe(1);
});


test('batch editing requires an explicit change, supports notes alone and retains a failed stand draft', async ({ page }) => {
  await page.goto('/tests/state-browser/harness.html?operations');
  await page.getByRole('button', { name: '批量编辑', exact: true }).click();
  await expect(page.getByRole('button', { name: '应用', exact: true })).toBeDisabled();
  await page.getByRole('combobox', { name: '备注操作' }).click();
  await page.getByRole('option', { name: '清空备注' }).click();
  await page.getByRole('button', { name: '应用', exact: true }).click();
  await expect(page.getByTestId('review-patch')).toHaveText('{"status":null,"note":null}');
  await page.getByRole('button', { name: '批量改机位', exact: true }).click();
  await expect(page.getByRole('button', { name: '保存', exact: true })).toBeDisabled();
  await page.getByRole('radio', { name: 'A01', exact: true }).click();
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.getByTestId('stand-attempts')).toHaveText('1');
  await expect(page.getByRole('radio', { name: 'A01', exact: true })).toBeChecked();
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.getByTestId('stand-attempts')).toHaveText('2');
  await expect(page.getByRole('dialog', { name: '批量修改机位' })).toHaveCount(0);
});


test('single and bulk adoption reuse review tokens and bulk accepts only ready candidates without OD export', async ({ page }) => {
  const requests: Array<{ bulk: boolean; targets: Array<{ flight_key: string; token: string; field: string }> }> = [];
  await page.route('**/api/od-review/preview', route => route.fulfill({ json: {
    A: [{ field: 'stand', value: '520', state: 'ready', token: 'ready-token', can_accept: true }],
    B: [{ field: 'stand', value: '503', state: 'pending', token: 'pending-token', can_accept: true }],
  } }));
  await page.route('**/api/od-review', route => {
    requests.push(route.request().postDataJSON());
    return route.fulfill({ json: { updated: 1, skipped: 0 } });
  });
  await page.goto('/tests/state-browser/harness.html?operations');
  await expect(page.getByRole('button', { name: '导出 OD' })).toHaveCount(0);
  await page.getByRole('button', { name: '采纳候选', exact: true }).click();
  await page.getByRole('button', { name: '采纳机位', exact: true }).click();
  await expect.poll(() => requests.length).toBe(1);
  expect(requests[0]).toMatchObject({ bulk: false, targets: [{ flight_key: 'A', field: 'stand', token: 'single-token' }] });
  await page.getByRole('button', { name: '批量采纳机位', exact: true }).click();
  await expect(page.getByRole('alertdialog')).toContainText('所选 2 班，采纳 1 班各自的候选值。');
  await page.getByRole('button', { name: '确认采纳', exact: true }).click();
  await expect.poll(() => requests.length).toBe(2);
  expect(requests[1]).toMatchObject({ bulk: true, targets: [{ flight_key: 'A', field: 'stand', token: 'ready-token' }] });
});
