import { expect, test } from '@playwright/test';
import { readFile } from 'node:fs/promises';

test('SVG and PNG downloads honor format defaults and custom sizes with the scale included', async ({ page }) => {
  await page.goto('/tests/state-browser/harness.html');
  const download = async (format: string, longSide?: number) => {
    const pending = page.waitForEvent('download');
    await page.evaluate(async ({ format, longSide }) => {
      const modulePath = '/src/features/map/mapExport.ts';
      const { exportAirportMap } = await import(modulePath);
      const path = { features: [{ geometry: { type: 'LineString', coordinates: [[116, 40], [116.001, 40.04]] } }] };
      const routes = new Map(Array.from({ length: 6 }, (_, slot) => [String(slot), {
        slot, label: String(slot), visible: true, geometry: { path, route: { status: 'verified' } },
      }]));
      await exportAirportMap({ state: { nodes: { features: [] }, edges: { features: [] }, stand_clusters: [] },
        visibility: {}, spreadRoutes: true, includeAnnotations: true, longSide, routes, flights: new Map(), comparisonTrajectories: new Map() }, format);
    }, { format, longSide });
    const file = await pending;
    expect(file.suggestedFilename()).toMatch(new RegExp('[.]' + format + '$'));
    return readFile(await file.path());
  };
  const svg = (await download('svg')).toString();
  expect(svg.match(/<polyline /g)).toHaveLength(6);
  expect(svg).toContain('annotation-scale-bar');
  expect(svg).toContain('height="1200" viewBox=');
  const png = await download('png');
  expect(png.toString('ascii', 1, 4)).toBe('PNG');
  expect(png.readUInt32BE(20)).toBe(2400);
  const custom = (await download('svg', 1379)).toString();
  const dimensions = custom.match(/width="(\d+)" height="(\d+)"/)!;
  expect(Number(dimensions[2])).toBe(1379);
  expect(custom.slice(custom.indexOf('viewBox='))).toBe(svg.slice(svg.indexOf('viewBox=')));
  const bitmap = await download('png', 1379);
  expect(bitmap.readUInt32BE(16)).toBe(Number(dimensions[1]));
  expect(bitmap.readUInt32BE(20)).toBe(1379);
});

test('route export includes the optional scale and keeps all fibers', async ({ page }) => {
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
  expect(file.suggestedFilename()).toMatch(/^ZBAA-routes-8-\d{8}-\d{6}\.svg$/);
  const svg = (await readFile(await file.path())).toString();
  expect(svg).toContain('id="annotation-scale-bar"');
  expect(svg).not.toContain('corridor');
  expect(svg.match(/<polyline /g)).toHaveLength(8);
});
