import { test, expect } from '@playwright/test';

test('incompatible filters are explained without silently changing the other fields', async ({ page }) => {
  await page.route('**/api/state', route => route.fulfill({ json: { flight_mode: true, graph_id: 'graph', revision: 1 } }));
  await page.goto('/tests/state-browser/harness.html?filtering');
  const status = page.getByRole('combobox', { name: '匹配状态', exact: true });
  await status.click();
  await page.getByRole('option', { name: '未匹配', exact: true }).click();
  const conflict = page.getByRole('combobox', { name: '标签冲突', exact: true });
  await conflict.click();
  await page.getByRole('option', { name: '任一冲突', exact: true }).click();
  await page.getByRole('button', { name: '过滤', exact: true }).click();
  await expect(page.getByText('标签冲突不能与未匹配组合', { exact: true })).toBeVisible();
  await expect(status).toHaveText('未匹配');
  await expect(conflict).toHaveText('任一冲突');
  await expect(page.getByTestId('filter-commits')).toHaveText('0');
  await status.click();
  await page.getByRole('option', { name: '成功', exact: true }).click();
  await page.getByRole('button', { name: '过滤', exact: true }).click();
  await expect(page.getByTestId('filter-commits')).toHaveText('1');
  await expect(conflict).toHaveText('任一冲突');
});

test('route library status select supports filtering, chip clearing, reset, and conflict detection', async ({ page }) => {
  await page.route('**/api/state', route => route.fulfill({ json: { flight_mode: true, graph_id: 'graph', revision: 1 } }));
  await page.goto('/tests/state-browser/harness.html?filtering');

  await page.getByRole('button', { name: '更多筛选' }).click();
  const routeStatus = page.getByRole('combobox', { name: '路径库状态', exact: true });
  await expect(routeStatus).toHaveText('不限');
  await routeStatus.click();
  await page.getByRole('option', { name: '未拒绝', exact: true }).click();
  await page.getByRole('button', { name: '应用', exact: true }).click();

  await expect(page.getByTestId('route-library-status')).toHaveText('not_rejected');
  await expect(page.getByText('路径库状态: 未拒绝', { exact: true })).toBeVisible();

  await page.getByRole('button', { name: '移除筛选 路径库状态: 未拒绝', exact: true }).click();
  await expect(page.getByTestId('route-library-status')).toHaveText('');
  await expect(page.getByText('路径库状态: 未拒绝', { exact: true })).toHaveCount(0);

  // Contradictory combination with unmatched status reports conflict without committing
  await page.getByRole('combobox', { name: '匹配状态', exact: true }).click();
  await page.getByRole('option', { name: '未匹配', exact: true }).click();
  await page.getByRole('button', { name: '更多筛选' }).click();
  await page.getByRole('combobox', { name: '路径库状态', exact: true }).click();
  await page.getByRole('option', { name: '已拒绝', exact: true }).click();
  await page.getByRole('button', { name: '应用', exact: true }).click();

  await expect(page.getByText('关联路径筛选只能与匹配成功组合', { exact: true })).toBeVisible();
  await expect(page.getByTestId('route-library-status')).toHaveText('');
});

test('decoded OD select supports filtering, chip clearing, and unmatched conflict detection', async ({ page }) => {
  await page.route('**/api/state', route => route.fulfill({ json: { flight_mode: true, graph_id: 'graph', revision: 1 } }));
  await page.goto('/tests/state-browser/harness.html?filtering');

  const decodedOd = page.getByRole('combobox', { name: '轨迹解码', exact: true });
  await expect(decodedOd).toHaveText('轨迹解码：不限');
  await decodedOd.click();
  await page.getByRole('option', { name: '已解码机位', exact: true }).click();
  await page.getByRole('button', { name: '过滤', exact: true }).click();

  await expect(page.getByTestId('decoded-od-type')).toHaveText('stand');
  await expect(page.getByText('轨迹解码: 已解码机位', { exact: true })).toBeVisible();

  await page.getByRole('button', { name: '移除筛选 轨迹解码: 已解码机位', exact: true }).click();
  await expect(page.getByTestId('decoded-od-type')).toHaveText('');
  await expect(page.getByText('轨迹解码: 已解码机位', { exact: true })).toHaveCount(0);

  await page.getByRole('combobox', { name: '匹配状态', exact: true }).click();
  await page.getByRole('option', { name: '未匹配', exact: true }).click();
  await decodedOd.click();
  await page.getByRole('option', { name: '仅解码机位', exact: true }).click();
  await page.getByRole('button', { name: '过滤', exact: true }).click();

  await expect(page.getByText('轨迹解码不能与未匹配组合', { exact: true })).toBeVisible();
  await expect(page.getByTestId('decoded-od-type')).toHaveText('');
});
