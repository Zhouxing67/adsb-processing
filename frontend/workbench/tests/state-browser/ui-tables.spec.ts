import { expect, test } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  await page.setViewportSize({ width: 1000, height: 900 });
  await page.goto('/tests/state-browser/ui-tables.html');
});

test('table roles share typography, alignment and header height without clipping secondary content', async ({ page }) => {
  for (const label of ['flights', 'routes', 'observations']) {
    const table = page.getByTestId(label).locator('table');
    const rows = table.locator('tbody tr');
    await expect(table).toHaveCSS('font-size', '13px');
    await expect(table).toHaveCSS('line-height', '20px');
    await expect(table.locator('thead tr')).toHaveCSS('height', '40px');
    await expect(table.locator('th').first()).toHaveCSS('font-size', '12px');
    await expect(rows.first().locator('[data-kind="numeric"]')).toHaveCSS('text-align', 'right');
    await expect(table.locator('th[data-kind="numeric"]')).toHaveCSS('text-align', 'right');
    const numericFont = await rows.first().locator('[data-kind="numeric"]').evaluate(element => getComputedStyle(element).fontFamily);
    await expect(rows.first().locator('[data-kind="time"]')).toHaveCSS('font-family', numericFont);
    await expect(rows.first().locator('.table-cell-link')).toHaveCSS('font-size', '13px');
    await expect(rows.first().locator('.table-inline-edit').first()).toHaveCSS('font-size', '13px');
    const first = await rows.first().boundingBox();
    const second = await rows.nth(1).boundingBox();
    expect(second!.height).toBeGreaterThan(first!.height);
    const sort = table.getByRole('button', { name: '按数量排序' });
    const before = await sort.locator('span').boundingBox();
    await sort.click();
    const after = await sort.locator('span').boundingBox();
    expect(after!.x).toBeCloseTo(before!.x, 1);
    await expect(table.locator('th[aria-sort]')).toHaveAttribute('aria-sort', 'ascending');
    const note = rows.first().locator('[data-kind="note"] .table-inline-edit');
    await expect(note).toHaveCSS('max-width', '220px');
    expect(await note.locator('span').evaluate(element => element.scrollWidth > element.clientWidth)).toBe(true);
  }
});

test('action slots stay fixed and sticky cells remain visible during two-axis scrolling', async ({ page }) => {
  for (const [label, width] of [['flights', 180], ['routes', 128], ['observations', 56]] as const) {
    const container = page.getByTestId(label);
    const table = container.locator('table');
    const action = table.locator('tbody tr').first().locator('.table-actions');
    expect((await action.boundingBox())!.width).toBeCloseTo(width, 0);
    await container.evaluate(element => { element.scrollLeft = element.scrollWidth; element.scrollTop = 80; });
    const bounds = (await container.boundingBox())!;
    const visibleRow = table.locator('tbody tr').nth(3);
    const start = (await visibleRow.locator('[data-sticky="start"]').boundingBox())!;
    const end = (await visibleRow.locator('.table-actions').boundingBox())!;
    expect(start.x).toBeCloseTo(bounds.x, 0);
    expect(end.x + end.width).toBeLessThanOrEqual(bounds.x + bounds.width + 1);
    const header = (await table.locator('th.table-actions').boundingBox())!;
    expect(header.y).toBeCloseTo(bounds.y, 0);
  }
});


test('narrow table panels let data and actions scroll without an action overlay', async ({ page }) => {
  for (const label of ['flights', 'routes', 'observations']) {
    const container = page.getByTestId(label);
    await container.evaluate(element => { element.style.width = '320px'; });
    const row = container.locator('tbody tr').first();
    await expect(row.locator('.table-actions')).toHaveCSS('position', 'static');
    await container.evaluate(element => { element.scrollLeft = element.scrollWidth; });
    const bounds = (await container.boundingBox())!;
    const action = row.locator('.table-actions');
    const end = (await action.boundingBox())!;
    expect(end.x).toBeGreaterThanOrEqual(bounds.x);
    expect(end.x + end.width).toBeLessThanOrEqual(bounds.x + bounds.width + 1);
    await action.getByRole('button').first().focus();
    await expect(action.getByRole('button').first()).toBeFocused();
    await container.evaluate(element => { element.style.width = '900px'; });
    await expect(action).toHaveCSS('position', 'sticky');
  }
});
