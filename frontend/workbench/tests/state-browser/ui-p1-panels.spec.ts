import { expect, test } from '@playwright/test';

test('real supporting panels share header, section and control geometry without changing focus or selection', async ({ page }) => {
  await page.setViewportSize({ width: 1200, height: 1000 });
  await page.goto('/tests/state-browser/ui-p1-panels.html');
  await expect(page.getByTestId('support').locator('section > header')).toHaveCSS('height', '56px');
  for (const id of ['support', 'stand']) {
    await expect(page.getByTestId(id).locator('.workbench-panel-section').first()).toHaveCSS('padding', '12px 16px');
  }
  const support = page.getByTestId('support');
  await expect(support.locator('.workbench-metric-grid')).toHaveCount(0);
  await expect(support.getByRole('group', { name: '支撑范围' })).toBeVisible();
  await expect(support.getByRole('checkbox', { name: '全选本页' })).toBeVisible();
  await expect(support.locator('section > header')).toHaveJSProperty('scrollWidth',
    await support.locator('section > header').evaluate(header => header.clientWidth));
  const anomaly = page.getByTestId('anomalies');
  const badge = anomaly.getByText('异常', { exact: true });
  await expect(badge).toBeVisible();
  await badge.focus();
  await expect(page.getByRole('tooltip')).toContainText('闭合环路');
  await expect(page.getByRole('tooltip')).toContainText('节点 A');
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
