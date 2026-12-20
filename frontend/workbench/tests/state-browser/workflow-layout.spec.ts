import { test, expect } from '@playwright/test';

test('graph mount and editing do not initialize flight split storage or listeners', async ({ page }) => {
  await page.addInitScript(() => {
    const reads: string[] = [];
    const writes: string[] = [];
    const listeners: string[] = [];
    const get = Storage.prototype.getItem;
    const set = Storage.prototype.setItem;
    Storage.prototype.getItem = function(key) { reads.push(key); return get.call(this, key); };
    Storage.prototype.setItem = function(key, value) { writes.push(key); return set.call(this, key, value); };
    const add = window.addEventListener.bind(window);
    window.addEventListener = ((...args: Parameters<typeof window.addEventListener>) => {
      listeners.push(args[0]); add(...args);
    }) as typeof window.addEventListener;
    Object.assign(window, { layoutProbe: { reads, writes, listeners } });
  });
  await page.goto('/tests/state-browser/workflow-layout.html');
  await expect(page.getByTestId('editing')).toHaveText('false');
  await page.getByRole('button', { name: 'edit', exact: true }).click();
  await expect(page.getByTestId('editing')).toHaveText('true');
  const probe = await page.evaluate(() => (window as unknown as { layoutProbe: { reads: string[]; writes: string[]; listeners: string[] } }).layoutProbe);
  expect(probe.reads).not.toContain('airport-workbench.map-split-width');
  expect(probe.writes).not.toContain('airport-workbench.map-split-width');
  expect(probe.listeners).not.toContain('pointercancel');
});

test('flight layout retains split transitions and width independently of graph editing', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('airport-workbench.map-split-width', '60'));
  await page.goto('/tests/state-browser/workflow-layout.html?flight');
  await expect(page.getByTestId('width')).toHaveText('60');
  await page.getByRole('button', { name: 'flights', exact: true }).click();
  await expect(page.getByTestId('split')).toHaveText('["map","flights"]');
  await page.getByRole('button', { name: 'routes', exact: true }).click();
  await expect(page.getByTestId('view')).toHaveText('routes');
  await expect(page.getByTestId('split')).toHaveText('["map","routes"]');
  await page.getByRole('button', { name: 'pick point', exact: true }).click();
  await expect(page.getByTestId('split')).toHaveText('["map","flights"]');
  await page.getByRole('button', { name: 'back', exact: true }).click();
  await expect(page.getByTestId('split')).toHaveText('["map","routes"]');
  await page.getByRole('button', { name: 'resize', exact: true }).click();
  await expect(page.getByTestId('width')).toHaveText('65');
  expect(await page.evaluate(() => localStorage.getItem('airport-workbench.map-split-width'))).toBe('65');
});
