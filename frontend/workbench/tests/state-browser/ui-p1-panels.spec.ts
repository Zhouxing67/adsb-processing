import { expect, test } from '@playwright/test';

test('real supporting panels share header, section and control geometry without changing focus or selection', async ({ page }) => {
  await page.setViewportSize({ width: 1200, height: 1000 });
  await page.goto('/tests/state-browser/ui-p1-panels.html');
  for (const id of ['support', 'coverage', 'anomalies']) {
    await expect(page.getByTestId(id).locator('aside > header')).toHaveCSS('height', '56px');
  }
  for (const id of ['support', 'anomalies', 'stand']) {
    await expect(page.getByTestId(id).locator('.workbench-panel-section').first()).toHaveCSS('padding', '12px 16px');
  }
  for (const id of ['support', 'coverage']) {
    await expect(page.getByTestId(id).locator('.workbench-metric-grid')).toHaveCSS('gap', '8px');
  }
  const anomaly = page.getByTestId('anomalies');
  const reject = anomaly.getByRole('button', { name: '全部驳回（1）', exact: true });
  await expect(reject).toHaveCSS('height', '28px');
  await expect(reject).toBeEnabled();
  await expect(reject).toHaveCSS('box-shadow', 'none');
  await expect(anomaly.locator('h2').locator('..').locator('svg')).toHaveCSS('color', 'rgb(200, 100, 40)');
  const coverage = page.getByTestId('coverage');
  await coverage.getByRole('button', { name: /未归类未覆盖机位/ }).click();
  await coverage.getByRole('button', { name: '001', exact: true }).click();
  await expect(page.getByTestId('focused')).toHaveText('001');
  await coverage.getByRole('button', { name: '关闭覆盖率概览', exact: true }).click();
  await expect(page.getByTestId('closed')).toHaveText('coverage');
  const stand = page.getByTestId('stand');
  await stand.getByRole('button', { name: '选择目标机位', exact: true }).click();
  await page.getByRole('radio', { name: '001', exact: true }).click();
  await expect(stand.getByRole('button', { name: '定位目标机位', exact: true })).toBeEnabled();
  const box = stand.getByRole('button', { name: '框选地图航班', exact: true });
  await box.click();
  await expect(box).toHaveAttribute('aria-pressed', 'true');
  await expect(box).toHaveAttribute('data-active', 'true');
});
