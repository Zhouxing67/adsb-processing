import { expect, test } from '@playwright/test';

for (const kind of ['feature', 'flights', 'routes']) {
  test(`${kind} focus issued while the map is absent runs on remount without replaying consumed requests`, async ({ page }) => {
    await page.goto(`/tests/state-browser/map-focus-regressions.html?kind=${kind}`);
    const camera = () => page.getByTestId('camera').textContent().then(value => JSON.parse(value!));
    await expect.poll(async () => (await camera()).longitude).toBeLessThan(3);
    await page.getByRole('button', { name: 'pan', exact: true }).click();
    const panned = await page.getByTestId('camera').textContent();
    await page.getByRole('button', { name: 'toggle map', exact: true }).click();
    await expect(page.getByTestId('mounted')).toHaveCount(0);
    await page.getByRole('button', { name: 'toggle map', exact: true }).click();
    await expect(page.getByTestId('mounted')).toHaveText('map');
    await expect(page.getByTestId('camera')).toHaveText(panned!);
    await page.getByRole('button', { name: 'toggle map', exact: true }).click();
    await page.getByRole('button', { name: 'focus B', exact: true }).click();
    await page.getByRole('button', { name: 'toggle map', exact: true }).click();
    await expect.poll(async () => (await camera()).longitude).toBeCloseTo(kind === 'feature' ? 30 : 30.5, 2);
    await page.getByRole('button', { name: 'pan', exact: true }).click();
    const after = await page.getByTestId('camera').textContent();
    await page.getByRole('button', { name: 'toggle map', exact: true }).click();
    await page.getByRole('button', { name: 'toggle map', exact: true }).click();
    await expect(page.getByTestId('mounted')).toHaveText('map');
    await expect(page.getByTestId('camera')).toHaveText(after!);
  });
}
for (const kind of ['flights', 'routes']) test(`${kind} remount focus waits for its missing geometry`, async ({ page }) => {
  await page.goto(`/tests/state-browser/map-focus-regressions.html?kind=${kind}`);
  await expect.poll(async () => JSON.parse((await page.getByTestId('camera').textContent())!).longitude).toBeLessThan(3);
  await page.getByRole('button', { name: 'pan', exact: true }).click();
  await page.getByRole('button', { name: 'toggle map', exact: true }).click();
  await page.getByRole('button', { name: 'hide geometry', exact: true }).click();
  await page.getByRole('button', { name: 'focus B', exact: true }).click();
  await page.getByRole('button', { name: 'toggle map', exact: true }).click();
  await expect(page.getByTestId('mounted')).toHaveText('map');
  await expect(page.getByTestId('camera')).toContainText('"longitude":110');
  await page.getByRole('button', { name: 'load geometry', exact: true }).click();
  await expect.poll(async () => JSON.parse((await page.getByTestId('camera').textContent())!).longitude).toBeCloseTo(30.5, 2);
});


for (const kind of ['feature', 'flights', 'routes']) test(`${kind} pending focus runs when a hidden canvas becomes measurable`, async ({ page }) => {
  await page.goto(`/tests/state-browser/map-focus-regressions.html?kind=${kind}&zero-viewport`);
  await expect(page.getByTestId('mounted')).toHaveText('map');
  const before = await page.getByTestId('camera').textContent();
  await page.getByRole('button', { name: 'show viewport', exact: true }).click();
  await expect(page.getByTestId('camera')).not.toHaveText(before!);
  await expect.poll(async () => JSON.parse((await page.getByTestId('camera').textContent())!).longitude).toBeCloseTo(kind === 'feature' ? 1 : 1.5, 2);
  await page.getByRole('button', { name: 'pan', exact: true }).click();
  await page.getByRole('button', { name: 'toggle map', exact: true }).click();
  await page.getByRole('button', { name: 'toggle map', exact: true }).click();
  await expect(page.getByTestId('mounted')).toHaveText('map');
  await expect(page.getByTestId('camera')).toContainText('"longitude":110');
});
