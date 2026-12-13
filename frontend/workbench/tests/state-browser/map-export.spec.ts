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

test('corridor export includes optional scale bar, colorbar legend, and semantic filename', async ({ page }) => {
  await page.goto('/tests/state-browser/harness.html');
  const pending = page.waitForEvent('download');
  await page.evaluate(async () => {
    const modulePath = '/src/features/map/mapExport.ts';
    const { exportAirportMap } = await import(modulePath);
    const path = { features: [{ geometry: { type: 'LineString', coordinates: [[116.58, 40.07], [116.60, 40.075]] } }] };
    const routes = new Map(Array.from({ length: 8 }, (_, slot) => [String(slot), {
      slot, label: String(slot), visible: true, geometry: { path, route: { status: 'verified' } },
    }]));
    await exportAirportMap({
      state: { graph_id: 'ZBAA', nodes: { features: [] }, edges: { features: [] }, stand_clusters: [] },
      visibility: { taxiways: false, runways: false, runwayInterfaces: false, parking: false, intermediateNodes: false, sourceEdges: false },
      spreadRoutes: true,
      includeAnnotations: true,
      routes,
      flights: new Map(),
      comparisonTrajectories: new Map(),
    }, 'svg');
  });
  const file = await pending;
  expect(file.suggestedFilename()).toMatch(/^ZBAA-routes-corridor-8-\d{8}-\d{6}\.svg$/);
  const svg = (await readFile(await file.path())).toString();
  expect(svg).toContain('id="annotation-scale-bar"');
  expect(svg).toContain('id="annotation-corridor-legend"');
  expect(svg).toContain('linearGradient id="corridor-heatmap"');
});
