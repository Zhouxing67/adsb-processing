import { expect, test } from '@playwright/test';
import { readFile } from 'node:fs/promises';

test('SVG and double-resolution PNG download the same aggregated scene', async ({ page }) => {
  await page.goto('/tests/state-browser/harness.html');
  const download = async (format: string) => {
    const pending = page.waitForEvent('download');
    await page.evaluate(async format => {
      const modulePath = '/src/features/map/mapExport.ts';
      const { exportAirportMap } = await import(modulePath);
      const path = { features: [{ geometry: { type: 'LineString', coordinates: [[116, 40], [116.01, 40]] } }] };
      const routes = new Map(Array.from({ length: 6 }, (_, slot) => [String(slot), {
        slot, label: String(slot), visible: true, geometry: { path, route: { status: 'verified' } },
      }]));
      await exportAirportMap({ state: { nodes: { features: [] }, edges: { features: [] }, stand_clusters: [] },
        visibility: {}, spreadRoutes: true, routes, flights: new Map(), comparisonTrajectories: new Map() }, format);
    }, format);
    const file = await pending;
    expect(file.suggestedFilename()).toMatch(new RegExp('[.]' + format + '$'));
    return readFile(await file.path());
  };
  const svg = (await download('svg')).toString();
  expect(svg.match(/<polyline /g)).toHaveLength(1);
  const dimensions = svg.match(/width="(\d+)" height="(\d+)"/)!;
  const png = await download('png');
  expect(png.toString('ascii', 1, 4)).toBe('PNG');
  expect(png.readUInt32BE(16)).toBe(Number(dimensions[1]) * 2);
  expect(png.readUInt32BE(20)).toBe(Number(dimensions[2]) * 2);
});
