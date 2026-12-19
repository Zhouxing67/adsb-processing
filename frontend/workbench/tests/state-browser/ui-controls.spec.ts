import { expect, test } from '@playwright/test';

test.beforeEach(async ({ page }) => { await page.goto('/tests/state-browser/ui-controls.html'); });

test('filter controls share flat geometry, focus and wrapping while inputs still work', async ({ page }) => {
  const filters = page.getByTestId('filters');
  const controls = [page.getByRole('textbox', { name: 'Query', exact: true }), page.getByRole('combobox', { name: 'Direction' }), page.getByRole('button', { name: 'Options', exact: true }), page.getByRole('button', { name: 'Apply', exact: true })];
  for (const control of controls) {
    await expect(control).toHaveCSS('height', '32px');
    await expect(control).toHaveCSS('border-radius', '6px');
    await expect(control).toHaveCSS('box-shadow', 'none');
  }
  const row = filters.locator('.workbench-filter-row');
  await expect(row).toHaveCSS('gap', '8px');
  await expect(filters.locator('.workbench-filter-bar')).toHaveCSS('padding', '12px 16px');
  const bounds = (await filters.boundingBox())!;
  for (const control of controls) {
    const box = (await control.boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(bounds.x);
    expect(box.x + box.width).toBeLessThanOrEqual(bounds.x + bounds.width);
  }
  expect((await controls[2].boundingBox())!.y).toBeGreaterThan((await controls[0].boundingBox())!.y);
  await controls[0].fill('CA1652');
  await expect(controls[0]).toHaveCSS('outline-width', '2px');
  await controls[1].focus();
  await expect(controls[1]).toHaveCSS('outline-width', '2px');
  await controls[1].press('ArrowDown');
  const select = page.getByRole('listbox');
  const floatingShadow = await select.evaluate(element => getComputedStyle(element).boxShadow);
  await expect(select).toHaveCSS('border-radius', '8px');
  await page.getByRole('option', { name: 'B', exact: true }).click();
  await controls[2].click();
  await page.getByRole('checkbox', { name: 'One', exact: true }).click();
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('values')).toHaveText('{"query":"CA1652","direction":"B","selected":["one"]}');
  await expect(filters.locator('.workbench-segmented-filter .workbench-control').first()).toHaveCSS('border-radius', '4px');
  await expect(page.getByTestId('static')).toHaveCSS('box-shadow', 'none');
  await page.getByRole('button', { name: 'Open form', exact: true }).click();
  const form = page.getByRole('dialog', { name: 'Form', exact: true });
  await expect(form).toHaveCSS('padding', '12px');
  await expect(form).toHaveCSS('box-shadow', floatingShadow);
  await page.keyboard.press('Escape');
  await expect(form).not.toBeVisible();
});

test('map floating surface uses shared elevation and keeps toggle and export actions', async ({ page }) => {
  const toolbar = page.locator('.map-tools');
  await expect(toolbar).toHaveCSS('top', '12px');
  await expect(toolbar).toHaveCSS('left', '12px');
  await expect(toolbar).toHaveCSS('padding', '4px');
  await expect(toolbar).toHaveCSS('gap', '4px');
  await expect(toolbar).toHaveCSS('border-radius', '8px');
  await expect(toolbar).toHaveCSS('background-color', 'rgba(255, 255, 255, 0.95)');
  const search = toolbar.getByRole('button', { name: '搜索', exact: true });
  await search.click();
  await expect(search).toHaveAttribute('data-active', 'true');
  await toolbar.getByRole('button', { name: '锁定定位缩放', exact: true }).click();
  const locked = toolbar.getByRole('button', { name: '解除定位缩放锁', exact: true });
  await expect(locked).toHaveAttribute('aria-pressed', 'true');
  const spread = toolbar.getByRole('button', { name: '共边分束', exact: true });
  await spread.click();
  await expect(spread).toHaveAttribute('aria-pressed', 'false');
  await toolbar.getByRole('button', { name: '导出图片', exact: true }).click();
  const menu = page.locator('.workbench-popover[data-padding="menu"]');
  await expect(menu).toHaveCSS('padding', '4px');
  await expect(menu).toHaveCSS('box-shadow', await toolbar.evaluate(element => getComputedStyle(element).boxShadow));
  await page.getByRole('button', { name: '导出 SVG', exact: true }).click();
  await expect(page.getByTestId('format')).toHaveText('svg');
  await expect(menu).not.toBeVisible();
  await page.evaluate(() => document.documentElement.style.setProperty('--radius-control', '10px'));
  await expect(search).toHaveCSS('border-radius', '10px');
  await expect(page.getByRole('textbox', { name: 'Query', exact: true })).toHaveCSS('border-radius', '10px');
});

test('checkboxes and radios share flat focus and disabled tokens while retaining keyboard selection', async ({ page }) => {
  const checkbox = page.getByRole('checkbox', { name: 'P1 checkbox', exact: true });
  const radioA = page.getByRole('radio', { name: 'P1 radio A', exact: true });
  const radioB = page.getByRole('radio', { name: 'P1 radio B', exact: true });
  for (const control of [checkbox, radioA, radioB]) await expect(control).toHaveCSS('box-shadow', 'none');
  await checkbox.check();
  await expect(checkbox).toBeChecked();
  await radioA.focus();
  await radioA.press('ArrowDown');
  await expect(radioB).toBeFocused();
  await radioB.press('Space');
  await expect(radioB).toBeChecked();
  for (const role of ['checkbox', 'radio'] as const) {
    const control = page.getByRole(role, { name: `P1 disabled ${role}`, exact: true });
    await expect(control).toBeDisabled();
    await expect(control).toHaveCSS('opacity', '0.45');
  }
  await page.evaluate(() => {
    document.documentElement.style.setProperty('--state-disabled-opacity', '0.3');
    document.documentElement.style.setProperty('--state-focus-width', '3px');
  });
  await expect(radioB).toHaveCSS('outline-width', '3px');
  await checkbox.focus();
  await expect(checkbox).toHaveCSS('outline-width', '3px');
  await expect(page.getByRole('radio', { name: 'P1 disabled radio', exact: true })).toHaveCSS('opacity', '0.3');
  await expect(page.getByRole('checkbox', { name: 'P1 disabled checkbox', exact: true })).toHaveCSS('opacity', '0.3');
});

test('inspection choices and rail actions use shared states and respond to inline sizing', async ({ page }) => {
  await page.goto('/tests/state-browser/ui-controls.html');
  const group = page.getByRole('group', { name: 'Inspection source' });
  const table = group.getByRole('button', { name: '跟随表格' });
  const manual = group.getByRole('button', { name: '自选列表' });
  await expect(table).toHaveAttribute('aria-pressed', 'true');
  await expect(table).toHaveCSS('background-color', 'rgb(29, 95, 167)');
  await manual.click();
  await expect(manual).toHaveAttribute('aria-pressed', 'true');
  await expect(table).toHaveAttribute('aria-pressed', 'false');
  await manual.focus(); await page.keyboard.press('Space');
  await expect(manual).toHaveAttribute('aria-pressed', 'true');
  const clear = page.getByRole('button', { name: 'Clear rail', exact: true });
  await clear.click();
  await expect(page.getByTestId('rail-action')).toHaveText('clear');
  await expect(clear).toHaveCSS('height', '24px');
  await page.getByRole('button', { name: 'Fit rail', exact: true }).click();
  await expect(page.getByTestId('rail-action')).toHaveText('fit');
  await page.evaluate(() => document.documentElement.style.setProperty('--control-height-inline', '30px'));
  await expect(manual).toHaveCSS('height', '30px');
  await expect(clear).toHaveCSS('height', '30px');
});

test('map export accepts presets and custom pixels and restores format defaults', async ({ page }) => {
  const open = page.getByRole('button', { name: '导出图片', exact: true });
  await open.click();
  const size = page.getByRole('textbox', { name: '导出长边（px）' });
  const png = page.getByRole('button', { name: '导出 PNG' });
  const svg = page.getByRole('button', { name: '导出 SVG' });
  await expect(png).toContainText('2400 px');
  await expect(svg).toContainText('1200 px');
  await page.getByRole('button', { name: '1800', exact: true }).click();
  await expect(size).toHaveValue('1800');
  await size.fill('0.5');
  await expect(svg).toBeDisabled();
  await expect(png).toBeDisabled();
  await size.fill('8193');
  await expect(png).toBeDisabled();
  await expect(svg).toBeEnabled();
  await size.fill('1357');
  await png.click();
  await expect(page.getByTestId('format')).toHaveText('png 1357');
  await open.click();
  await page.getByRole('button', { name: '恢复默认' }).click();
  await expect(size).toHaveValue('');
  await expect(svg).toContainText('1200 px');
  await expect(png).toContainText('2400 px');
});
