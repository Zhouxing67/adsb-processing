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
