import { expect, test } from '@playwright/test';

test.beforeEach(async ({ page, baseURL }) => {
  await page.setContent(`
    <div id="card" class="workbench-state-item" data-current="true">Current card</div>
    <table class="sheet-table"><tbody><tr class="workbench-state-item" data-current="true">
      <td id="leading" class="workbench-state-leading">1</td>
      <td id="content">Content</td><td id="actions" class="table-actions">Actions</td>
    </tr></tbody></table>
    <button id="control" class="workbench-state-control">Action</button>
  `);
  await page.addStyleTag({ url: new URL('/src/styles/index.css?direct', baseURL).href });
});

test('current surfaces stay aligned on hover and respond to global token changes', async ({ page }) => {
  const card = page.locator('#card');
  const color = await card.evaluate(element => getComputedStyle(element).backgroundColor);
  await page.locator('#actions').hover();
  for (const id of ['leading', 'content', 'actions']) {
    await expect(page.locator(`#${id}`)).toHaveCSS('background-color', color);
  }
  await card.hover();
  await expect(card).toHaveCSS('background-color', color);
  await page.evaluate(() => document.documentElement.style.setProperty('--state-current-bg', 'rgb(240, 230, 220)'));
  for (const id of ['card', 'leading', 'content', 'actions']) {
    await expect(page.locator(`#${id}`)).toHaveCSS('background-color', 'rgb(240, 230, 220)');
  }
});

test('highlight, focus and disabled controls compose without dimming the current item', async ({ page }) => {
  const card = page.locator('#card');
  await card.evaluate(element => element.setAttribute('data-highlighted', 'true'));
  await expect(card).toHaveCSS('outline-style', 'solid');
  await expect(card).not.toHaveCSS('box-shadow', 'none');
  await expect(card).toHaveCSS('opacity', '1');
  const control = page.locator('#control');
  await control.focus();
  await expect(control).toHaveCSS('outline-style', 'solid');
  await control.evaluate(element => { (element as HTMLButtonElement).disabled = true; });
  await expect(control).toHaveCSS('opacity', '0.45');
  await page.evaluate(() => document.documentElement.style.setProperty('--state-disabled-opacity', '0.3'));
  await expect(control).toHaveCSS('opacity', '0.3');
  await expect(card).toHaveCSS('opacity', '1');
});
