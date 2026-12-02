import { expect, test } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  await page.route('**/api/state', route => route.fulfill({ json: { flight_mode: true, revision: 1 } }));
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
  await expect(page.getByTestId('operation-error')).toHaveText('请求失败');
  await expect(page.getByTestId('selection-checked')).toHaveText('false');
  await page.getByRole('button', { name: 'select results', exact: true }).click();
  await expect(page.getByTestId('selected-keys')).toHaveText('B1,B2,F1,F2');
  await expect(page.getByTestId('selection-checked')).toHaveText('true');
  await page.getByRole('button', { name: 'deselect results', exact: true }).click();
  await expect(page.getByTestId('selected-keys')).toHaveText('B1,B2');
});

test('all 53 anomaly routes are considered after confirmation and partial failures are counted accurately', async ({ page }) => {
  let requested = 0;
  await page.route('**/api/routes/*/geometry', route => {
    requested += 1;
    if (new URL(route.request().url()).pathname.includes('/R7/')) return route.fulfill({ status: 503, json: {} });
    return route.fulfill({ json: { route: { movement: 'arrival', stand_ref: 'A', runway_ref: '01' }, path: { type: 'FeatureCollection', features: [] } } });
  });
  await page.goto('/tests/state-browser/harness.html?operations');
  await page.getByRole('button', { name: '异常加入地图', exact: true }).click();
  await expect(page.getByRole('alertdialog')).toContainText('53 条异常路径');
  expect(requested).toBe(0);
  await page.getByRole('button', { name: '继续加入' }).click();
  await expect(page.getByTestId('route-count')).toHaveText('52');
  await expect(page.getByTestId('operation-status')).toContainText('52 条异常路径');
  await expect(page.getByTestId('operation-status')).toContainText('1 条加载失败');
  expect(requested).toBe(53);
});

test('cancelled anomaly loading neither schedules the remaining routes nor adds late responses', async ({ page }) => {
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  let requested = 0;
  let fulfilled = 0;
  await page.route('**/api/routes/*/geometry', async route => {
    requested += 1;
    await hold;
    await route.fulfill({ json: { route: { movement: 'arrival', stand_ref: 'A', runway_ref: '01' } } });
    fulfilled += 1;
  });
  await page.goto('/tests/state-browser/harness.html?operations');
  await page.getByRole('button', { name: '异常加入地图', exact: true }).click();
  await page.getByRole('button', { name: '继续加入' }).click();
  await expect.poll(() => requested).toBe(5);
  await page.getByRole('button', { name: '取消加载', exact: true }).click();
  release();
  await expect.poll(() => fulfilled).toBe(5);
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await expect(page.getByTestId('route-count')).toHaveText('0');
  await expect(page.getByTestId('operation-status')).toHaveText('已取消加载异常路径');
  expect(requested).toBe(5);
});
