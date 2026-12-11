import type { Page } from '@playwright/test';

export async function chooseMapSource(page: Page, kind: '航班' | '路径', source: '表格投影' | '手动维护') {
  const tab = page.getByRole('tab', { name: kind });
  if (!await tab.isVisible()) await page.getByRole('button', { name: 'toggle test rail', exact: true }).click();
  await tab.click();
  await page.getByRole('group', { name: `${kind}地图来源`, exact: true }).getByRole('button', { name: source, exact: true }).click();
}
