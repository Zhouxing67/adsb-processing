import { expect, test } from '@playwright/test';

test('shared process retains failed rail drafts, blocks duplicate writes and commits map queue effects', async ({ page }) => {
  let attempts = 0;
  let doubleWrites = 0;
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/state', route => route.fulfill({ json: { flight_mode: true, graph_id: 'graph', revision: 1 } }));
  await page.route('**/api/flights/A/stand', route => {
    attempts += 1;
    return route.fulfill(attempts === 1 ? { status: 503, json: {} } : { status: 204 });
  });
  await page.route('**/api/flights/D/stand', async route => {
    doubleWrites += 1;
    await held;
    await route.fulfill({ status: 204 });
  });
  await page.route('**/api/flights/stands/batch', route => {
    expect(route.request().postDataJSON()).toEqual({ flight_keys: ['A', 'B'], stand_position: '009' });
    return route.fulfill({ json: { updated: 2 } });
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
