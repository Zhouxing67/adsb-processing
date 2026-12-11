import { expect, test } from '@playwright/test';

test.beforeEach(async ({ page }) => { await page.goto('/tests/state-browser/ui-actions.html'); });

test('labels distinguish result and archive; row actions share geometry and reveal on keyboard focus', async ({ page }) => {
  await expect(page.getByTestId('actions')).toContainText('失败已驳回异常归档');
  const retry = page.getByRole('button', { name: '重新匹配', exact: true });
  await page.mouse.move(900, 600);
  await expect(retry).toHaveCSS('opacity', '0');
  await retry.focus();
  await expect(retry).toHaveCSS('opacity', '1');
  await expect(retry).toHaveCSS('width', '24px');
  await expect(retry).toHaveCSS('height', '24px');
  await expect(retry.locator('svg')).toHaveCSS('width', '14px');
  const active = page.getByRole('button', { name: '取消比对', exact: true });
  await expect(active).toHaveCSS('opacity', '1');
  await expect(active).toHaveAttribute('aria-busy', 'true');
  await active.click();
  await expect(page.getByTestId('calls')).toHaveText('1');
});

test('disabled actions explain their reason by hover and keyboard without running the action', async ({ page }) => {
  const disabled = page.getByRole('button', { name: '加入地图', exact: true });
  await expect(disabled).toBeDisabled();
  const trigger = disabled.locator('..');
  await trigger.hover();
  await expect(page.getByRole('tooltip')).toHaveText('已加入地图');
  await expect(disabled).toHaveCSS('opacity', '0.45');
  await trigger.click();
  await expect(page.getByTestId('disabled-calls')).toHaveText('0');
  await page.mouse.move(900, 600);
  await page.getByRole('button', { name: '取消比对', exact: true }).focus();
  await page.keyboard.press('Tab');
  await expect(trigger).toBeFocused();
  await expect(page.getByRole('tooltip')).toHaveText('已加入地图');
});
