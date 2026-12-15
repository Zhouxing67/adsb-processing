import { expect, test } from '@playwright/test';

test('shared process retains failed rail drafts, blocks duplicate writes and commits map queue effects', async ({ page }) => {
  let attempts = 0;
  let doubleWrites = 0;
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/state', route => route.fulfill({ json: { flight_mode: true, graph_id: 'graph', revision: 1 } }));
  await page.route('**/api/flights/stands/batch', async route => {
    const body = route.request().postDataJSON();
    const keys = body.flight_keys;
    if (keys.length === 1 && keys[0] === 'A') {
      attempts += 1;
      if (attempts === 1) return route.fulfill({ status: 503, json: {} });
    } else if (keys.length === 1 && keys[0] === 'D') {
      doubleWrites += 1;
      await held;
    } else {
      expect(body).toEqual({ flight_keys: ['A', 'B'], stand_position: '009' });
    }
    return route.fulfill({ json: { updated: keys.length, invalidated_keys: keys } });
  });
  await page.goto('/tests/state-browser/harness.html?field-process');
  await page.getByRole('button', { name: '修改 A 机位' }).click();
  await page.getByRole('radio', { name: '010', exact: true }).click();
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.getByTestId('process-error')).toContainText('请求失败');
  await expect(page.getByRole('radio', { name: '010', exact: true })).toBeChecked();
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.getByRole('dialog', { name: '编辑 A 机位' })).toHaveCount(0);
  expect(attempts).toBe(2);
  await page.getByRole('button', { name: 'submit twice' }).click();
  await expect.poll(() => doubleWrites).toBe(1);
  await expect(page.getByTestId('process-pending')).toHaveText('true');
  await expect(page.getByTestId('process-rejections')).toHaveText('1');
  release();
  await expect(page.getByTestId('process-pending')).toHaveText('false');
  expect(doubleWrites).toBe(1);
  await page.getByRole('button', { name: 'prepare map queue' }).click();
  await page.getByRole('button', { name: '提交', exact: true }).click();
  await expect(page.getByTestId('process-queue')).toBeEmpty();
  await expect(page.getByTestId('process-map')).toHaveText('A,B,C');
  await expect(page.getByTestId('process-isolated')).toHaveText('A');
  await page.getByRole('button', { name: 'partial and refresh failure' }).click();
  await expect(page.getByTestId('process-error')).toContainText('剩余批次失败：写入失败');
  await expect(page.getByTestId('process-error')).toContainText('已保存部分刷新失败');
});

test('runway editors support inline, rail, batch, retry retention, shortcut blocking, match refresh, and graph switch', async ({ page }) => {
  let singleAttempts = 0;
  let matchStatus = 'success';
  const batchCalls: Array<{ flight_keys: string[]; runway: string | null }> = [];

  await page.route('**/api/state', route => route.fulfill({ json: { flight_mode: true, graph_id: 'graph', revision: 1 } }));
  await page.route('**/api/flights/A/geometry', route => route.fulfill({
    json: {
      flight_key: 'A',
      flight_id: 'A',
      flight: { type: 'FeatureCollection', features: [] },
      path: null,
      match: {
        flight_key: 'A',
        graph_id: 'graph',
        config: {},
        status: matchStatus,
        error: null,
        error_kind: null,
        failure_type: null,
        elapsed_seconds: 0,
        task_id: null,
        updated_at: null,
        has_path: false,
      },
    },
  }));
  await page.route('**/api/flights/runways/batch', route => {
    const body = route.request().postDataJSON() as { flight_keys: string[]; runway: string | null };
    if (body.flight_keys.length === 1) {
      expect(body.flight_keys).toEqual(['A']);
      singleAttempts += 1;
      if (singleAttempts === 1) return route.fulfill({ status: 503, json: { error: '暂时不可用' } });
    } else {
      batchCalls.push(body);
    }
    matchStatus = 'unmatched';
    return route.fulfill({ json: { updated: body.flight_keys.length, invalidated_keys: body.flight_keys } });
  });

  await page.goto('/tests/state-browser/harness.html?field-process');
  await expect(page.getByTestId('runway-match-status')).toHaveText('success');

  // Prepare active inspection state (currentKey = A) before editing
  await page.getByRole('button', { name: 'prepare map queue' }).click();
  await expect(page.getByTestId('process-isolated')).toHaveText('A');

  // 1. Table inline runway edit: open, verify shortcut blocked while dialog open, fail once -> retain selection -> retry succeeds
  await page.getByTitle('修改跑道').click();
  const tableDialog = page.getByRole('dialog', { name: '编辑 A 跑道' });
  await expect(tableDialog).toBeVisible();
  await page.keyboard.press('i');
  await expect(page.getByTestId('shortcut-hits')).toHaveText('0');

  await tableDialog.getByRole('radio', { name: '19', exact: true }).click();
  await tableDialog.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.getByTestId('process-error')).toContainText('请求失败');
  await expect(tableDialog).toBeVisible();
  await expect(tableDialog.getByRole('radio', { name: '19', exact: true })).toBeChecked();

  // Retry succeeds -> dialog closes, match status refreshes to unmatched, inspection key remains A
  await tableDialog.getByRole('button', { name: '保存', exact: true }).click();
  await expect(tableDialog).toHaveCount(0);
  await expect(page.getByTitle('修改跑道')).toHaveText('19');
  await expect(page.getByTestId('runway-match-status')).toHaveText('unmatched');
  await expect(page.getByTestId('process-isolated')).toHaveText('A');

  // 2. Map rail runway edit: open and clear runway via Enter
  await page.getByRole('button', { name: '修改 A 跑道' }).click();
  const railDialog = page.getByRole('dialog', { name: '编辑 A 跑道' });
  await expect(railDialog).toBeVisible();
  await railDialog.getByRole('radio', { name: '清空跑道' }).click();
  await page.keyboard.press('Enter');
  await expect(railDialog).toHaveCount(0);
  await expect(page.getByTestId('process-isolated')).toHaveText('A');

  // 3. Batch runway assign & batch clear
  await page.getByRole('button', { name: '批量修改跑道' }).click();
  const batchDialog = page.getByRole('dialog', { name: '批量修改跑道' });
  await batchDialog.getByRole('radio', { name: '36R', exact: true }).click();
  await expect(batchDialog).toContainText('将更新 2 条航班为 36R');
  await batchDialog.getByRole('button', { name: '保存', exact: true }).click();
  await expect(batchDialog).toHaveCount(0);

  await page.getByRole('button', { name: '批量修改跑道' }).click();
  await batchDialog.getByRole('radio', { name: '清空跑道' }).click();
  await batchDialog.getByRole('button', { name: '保存', exact: true }).click();
  await expect(batchDialog).toHaveCount(0);
  expect(batchCalls).toEqual([
    { flight_keys: ['A', 'B'], runway: '36R' },
    { flight_keys: ['A', 'B'], runway: null },
  ]);

  // 4. Switching airport graph updates runway candidates dynamically
  await page.getByRole('button', { name: 'switch graph' }).click();
  await page.getByTitle('修改跑道').click();
  await expect(tableDialog.getByRole('radio', { name: '17L', exact: true })).toBeVisible();
  await expect(tableDialog.getByRole('radio', { name: '35R', exact: true })).toBeVisible();
  await expect(tableDialog.getByRole('radio', { name: '01', exact: true })).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(tableDialog).toHaveCount(0);
});

test('Enter on Cancel never submits in table, rail, or batch runway editors; manual rail reads and refreshes cached runways', async ({ page }) => {
  let singleWrites = 0;
  let batchWrites = 0;
  const detailRequests: string[] = [];

  await page.route('**/api/state', route => route.fulfill({ json: { flight_mode: true, graph_id: 'graph', revision: 1 } }));
  await page.route('**/api/flights/runways/batch', route => {
    const keys = route.request().postDataJSON().flight_keys;
    if (keys.length === 1) singleWrites += 1;
    else batchWrites += 1;
    return route.fulfill({ json: { updated: keys.length, invalidated_keys: keys } });
  });
  await page.route('**/api/flights/M*?all_fields=*', route => {
    detailRequests.push(route.request().url());
    return route.abort();
  });
  const reads: string[] = [];
  await page.route('**/api/od-backfill/preview', route => {
    const [key] = route.request().postDataJSON().flight_keys;
    reads.push(key);
    const runway = key === 'M1' ? (singleWrites > 1 ? '19' : '01') : key === 'M2' ? null : '18L';
    return route.fulfill({ json: [{ flight_key: key, runway }] });
  });

  await page.goto('/tests/state-browser/harness.html?field-process');

  // 1. Table inline editor: focus Cancel and press Enter -> closes with 0 writes
  await page.getByTitle('修改跑道').click();
  const tableDialog = page.getByRole('dialog', { name: '编辑 A 跑道' });
  await tableDialog.getByRole('radio', { name: '19', exact: true }).click();
  const tableCancel = tableDialog.getByRole('button', { name: '取消', exact: true });
  await tableCancel.focus();
  await page.keyboard.press('Enter');
  await expect(tableDialog).toHaveCount(0);
  expect(singleWrites).toBe(0);

  // 2. Rail editor: focus Cancel and press Enter -> closes with 0 writes
  await page.getByRole('button', { name: '修改 A 跑道' }).click();
  const railDialog = page.getByRole('dialog', { name: '编辑 A 跑道' });
  await railDialog.getByRole('radio', { name: '19', exact: true }).click();
  const railCancel = railDialog.getByRole('button', { name: '取消', exact: true });
  await railCancel.focus();
  await page.keyboard.press('Enter');
  await expect(railDialog).toHaveCount(0);
  expect(singleWrites).toBe(0);

  // 3. Batch editor: focus Cancel and press Enter -> closes with 0 writes
  await page.getByRole('button', { name: '批量修改跑道' }).click();
  const batchDialog = page.getByRole('dialog', { name: '批量修改跑道' });
  await batchDialog.getByRole('radio', { name: '36R', exact: true }).click();
  const batchCancel = batchDialog.getByRole('button', { name: '取消', exact: true });
  await batchCancel.focus();
  await page.keyboard.press('Enter');
  await expect(batchDialog).toHaveCount(0);
  expect(batchWrites).toBe(0);

  // 4. Pressing Enter on Save button submits exactly once (no double submit)
  await page.getByTitle('修改跑道').click();
  await tableDialog.getByRole('radio', { name: '19', exact: true }).click();
  const tableSave = tableDialog.getByRole('button', { name: '保存', exact: true });
  await tableSave.focus();
  await page.keyboard.press('Enter');
  await expect(tableDialog).toHaveCount(0);
  expect(singleWrites).toBe(1);

  expect(reads).toEqual([]);
  await page.getByRole('button', { name: 'seed manual runway cache' }).click();
  expect(detailRequests).toEqual([]);

  // M1 ignores obsolete cache contents and reads '01' -> pre-selected; update to '19' -> cache refreshes immediately
  await page.getByRole('button', { name: '修改 M1 跑道' }).click();
  const m1Dialog = page.getByRole('dialog', { name: '编辑 M1 跑道' });
  await expect(m1Dialog.getByRole('radio', { name: '01', exact: true })).toBeChecked();
  await m1Dialog.getByRole('radio', { name: '19', exact: true }).click();
  await m1Dialog.getByRole('button', { name: '保存', exact: true }).click();
  await expect(m1Dialog).toHaveCount(0);
  await page.getByRole('button', { name: '修改 M1 跑道' }).click();
  await expect(m1Dialog.getByRole('radio', { name: '19', exact: true })).toBeChecked();
  await page.keyboard.press('Escape');

  // M2 has runway null (confirmed empty) -> pre-selects 清空跑道 and displays 无跑道
  await page.getByRole('button', { name: '修改 M2 跑道' }).click();
  const m2Dialog = page.getByRole('dialog', { name: '编辑 M2 跑道' });
  await expect(m2Dialog).toContainText('无跑道');
  await expect(m2Dialog.getByRole('radio', { name: '清空跑道' })).toBeChecked();
  await page.keyboard.press('Escape');
  expect(detailRequests).toEqual([]);

  // M3 lazily fetches OD only when opened, then pre-selects '18L'
  await page.getByRole('button', { name: '修改 M3 跑道' }).click();
  const m3Dialog = page.getByRole('dialog', { name: '编辑 M3 跑道' });
  await expect(m3Dialog.getByRole('radio', { name: '18L', exact: true })).toBeChecked();
  expect(detailRequests).toEqual([]);
  expect(reads).toContain('M3');
  await page.keyboard.press('Escape');
});
