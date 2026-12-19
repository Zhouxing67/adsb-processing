import { expect, test } from '@playwright/test';

test('real supporting panels share header, section and control geometry without changing focus or selection', async ({ page }) => {
  await page.setViewportSize({ width: 1200, height: 1000 });
  await page.goto('/tests/state-browser/ui-p1-panels.html');
  for (const id of ['support', 'anomalies']) {
    await expect(page.getByTestId(id).locator('aside > header')).toHaveCSS('height', '56px');
  }
  for (const id of ['support', 'anomalies', 'stand']) {
    await expect(page.getByTestId(id).locator('.workbench-panel-section').first()).toHaveCSS('padding', '12px 16px');
  }
  await expect(page.getByTestId('support').locator('.workbench-metric-grid')).toHaveCSS('gap', '8px');
  const anomaly = page.getByTestId('anomalies');
  const reject = anomaly.getByRole('button', { name: '全部拒绝（1）', exact: true });
  await expect(reject).toHaveCSS('height', '28px');
  await expect(reject).toBeEnabled();
  await expect(reject).toHaveCSS('box-shadow', 'none');
  await expect(anomaly.locator('h2').locator('..').locator('svg')).toHaveCSS('color', 'rgb(200, 100, 40)');
  const trigger = page.getByRole('button', { name: '覆盖率', exact: true });
  await trigger.click();
  const coverage = page.getByRole('dialog', { name: '覆盖率概览' });
  await expect(coverage.locator('aside > header')).toHaveCSS('height', '56px');
  await expect(coverage.locator('.workbench-metric-grid')).toHaveCSS('gap', '8px');
  await coverage.getByRole('button', { name: /未覆盖独立机位/ }).click();
  const last = coverage.getByRole('button', { name: '050', exact: true });
  await last.click();
  await expect(coverage).toBeHidden();
  await expect(page.getByTestId('focused')).toHaveText('050');
  await trigger.click();
  await expect(last).toBeInViewport();
  await page.keyboard.press('Escape');
  await expect(coverage).toBeHidden();
  await expect(trigger).toBeFocused();
  await trigger.click();
  await coverage.getByRole('button', { name: '关闭覆盖率概览', exact: true }).click();
  await expect(coverage).toBeHidden();
  const stand = page.getByTestId('stand');
  await stand.getByRole('button', { name: '选择目标机位', exact: true }).click();
  await page.getByRole('radio', { name: '001', exact: true }).click();
  await expect(stand.getByRole('button', { name: '定位目标机位', exact: true })).toBeEnabled();
  const box = stand.getByRole('button', { name: '框选地图航班', exact: true });
  await box.click();
  await expect(box).toHaveAttribute('aria-pressed', 'true');
  await expect(box).toHaveAttribute('data-active', 'true');
});
