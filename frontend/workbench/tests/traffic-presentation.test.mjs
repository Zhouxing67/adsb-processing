import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
const { routePresentation, flightPresentation } = await import('../src/features/map/trafficLayerData.ts');
const { buildAirportMapSvg } = await import('../src/features/map/mapExport.ts');

for (const count of [3, 4, 5, 6]) {
  test(`traffic and SVG agree for ${count} shared paths`, () => {
    const path = { features: [{ geometry: { type: 'LineString', coordinates: [[116, 40], [116.01, 40]] } }] };
    const routes = new Map();
    const flights = new Map();
    for (let slot = 0; slot <= count; slot++) {
      const label = String(slot);
      routes.set(label, { slot, label, visible: slot < count, geometry: { path, route: { status: 'rejected' } } });
      flights.set(label, { slot, label, pathVisible: slot < count, geometry: { path } });
    }
    const route = routePresentation(routes, true, 17);
    const flight = flightPresentation(flights, true, 17);
    assert.equal(route.useRouteCorridor, count === 6);
    assert.equal(flight.useFlightCorridor, count === 6);
    assert.equal(route.routeAllData.length, count === 6 ? 1 : count);
    assert.equal(flight.flightPathData.length, route.routeAllData.length);
    if (count < 6) {
      assert.equal(route.routeDashedData[0].width, count < 4 ? 3.4 : 2.6);
      assert.equal(flight.flightPathData[0].width, count < 4 ? 4.6 : 3.5);
    }
    const { svg } = buildAirportMapSvg({ state: { nodes: { features: [] }, edges: { features: [] }, stand_clusters: [] },
      flights, routes, visibility: {}, spreadRoutes: true, comparisonTrajectories: new Map() });
    assert.equal((svg.match(/<polyline /g) ?? []).length, count === 6 ? 2 : 4 * count);
    assert.equal(svg.includes('stroke-dasharray'), count < 6);
    for (const item of [...route.routeAllData, ...flight.flightPathData]) {
      const color = item.color.slice(0, 3).map(c => c.toString(16).padStart(2, '0')).join('');
      assert.ok(svg.includes(`stroke="#${color}"`));
    }
  });
}
