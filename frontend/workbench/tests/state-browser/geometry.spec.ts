import { expect, test } from '@playwright/test';

test('map membership keeps geometry until the last observer leaves', async ({ page }) => {
  await page.clock.install();
  await page.goto('/tests/state-browser/harness.html');
  await page.getByText('display A', { exact: true }).click();
  await expect(page.getByTestId('geometry-status')).toHaveText('unmatched');
  await page.clock.fastForward('06:00');
  await page.getByText('probe cache').click();
  await expect(page.getByTestId('error')).toHaveText('cached');
  await page.getByText('compare A', { exact: true }).click();
  await expect(page.getByTestId('compared')).toHaveText('A');
  await page.getByText('clear map').click();
  await expect(page.getByTestId('geometry-status')).toBeEmpty();
  await page.clock.fastForward('06:00');
  await expect(page.getByTestId('compared')).toHaveText('A');
  await page.getByText('end comparison').click();
  await expect(page.getByTestId('compared')).toBeEmpty();
  await page.clock.fastForward('06:00');
  await page.getByText('probe cache').click();
  await expect(page.getByTestId('error')).toHaveText('released');
});
