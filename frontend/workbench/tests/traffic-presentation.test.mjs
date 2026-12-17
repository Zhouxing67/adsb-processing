import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
const { routePresentation, flightPresentation } = await import('../src/features/map/trafficLayerData.ts');
const { buildAirportMapSvg } = await import('../src/features/map/mapExport.ts');

for (const count of [2, 3, 4, 5, 6, 229]) {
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
    const flight = flightPresentation(flights, true);
    assert.equal(route.useRouteCorridor, count >= 6);
    assert.equal(flight.bundle, true);
    assert.equal(route.routeAllData.length, count >= 6 ? 1 : count);
    assert.equal(flight.flightPathData.length, count);
    if (count < 6) {
      assert.equal(route.routeDashedData[0].width, count < 4 ? 3.4 : 2.6);
      assert.equal(flight.flightPathData[0].width, 1.46);
    }
    const { svg } = buildAirportMapSvg({ state: { nodes: { features: [] }, edges: { features: [] }, stand_clusters: [] },
      flights, routes, visibility: {}, spreadRoutes: true, comparisonTrajectories: new Map() });
    assert.equal((svg.match(/<polyline /g) ?? []).length, count >= 6 ? 1 + count : 3 * count);
    assert.equal(svg.includes('stroke-dasharray'), count < 6);
    for (const item of [...route.routeAllData, ...flight.flightPathData]) {
      const color = item.color.slice(0, 3).map(c => c.toString(16).padStart(2, '0')).join('');
      assert.ok(svg.includes(`stroke="#${color}"`));
    }
  });
}

const { buildTrafficHighlightData } = await import('../src/features/map/trafficLayerData.ts');
const { prepareSnapshot } = await import('../src/features/map/airportScene.ts');
const { headlessStyle } = await import('../src/features/map/sceneStyle.ts');
const line = coordinates => ({ geometry: { type: 'LineString', coordinates } });
const start = [116, 40], end = [116.05, 40];
const flightEntry = (...features) => ({
  slot: 0, label: 'F', pathVisible: true, trajectoryVisible: false,
  geometry: { path: { features }, flight: { features: [line([start, end])] } },
});
const view = flights => ({
  state: { nodes: { features: [] }, edges: { features: [] }, stand_clusters: [] },
  flights, routes: new Map(), visibility: {}, spreadRoutes: true, comparisonTrajectories: new Map(),
});

test('only drawable matches count, with single endpoints, tapered strokes and sparse direction marks', () => {
  const raw = { ...flightEntry(), trajectoryVisible: true };
  const flights = new Map([['departure:1', flightEntry(line([start, end]))], ['raw', raw],
    ['hidden', { ...flightEntry(line([start, end])), pathVisible: false }]]);
  const scene = prepareSnapshot(view(flights), headlessStyle).atZoom(13);
  const { flight, batches } = scene;
  assert.equal(flight.bundle, false);
  assert.equal(flight.flightArrows.length, 7);
  assert.equal(flight.flightPathData[0].width, 3.72);
  assert.deepEqual(flight.flightTrajData, flightPresentation(new Map([['raw', raw]]), false).flightTrajData);
  const batch = id => batches.find(b => b.id === id).render({ circle: b => b, path: b => b });
  const endpoints = batch('traffic-match-endpoints');
  assert.deepEqual(endpoints.data.map(endpoints.getPosition), [start, end]);
  const strokes = batch('traffic-flight-paths');
  assert.ok(strokes.data.some(d => d.width < 3));
  assert.ok(strokes.data.every(d => d.key === 'departure:1'));
  const { svg } = buildAirportMapSvg(view(flights));
  assert.match(svg, /stroke="#007975"[^>]+stroke-width="3.72"/);
  assert.match(svg, /r="7\.00"[^>]*fill="#007975"/);
});

test('reversed flights share density, preserve endpoints and keep their own highlight and picking geometry', () => {
  const flights = new Map([['departure:1', flightEntry(line([start, end]))],
    ['arrival:2', flightEntry(line([end, start]))]]);
  const data = flightPresentation(flights, true);
  assert.equal(data.flightArrows.length, 0);
  const [a, b] = data.flightPathData;
  assert.deepEqual(a.color, [0, 121, 117, 130]);
  assert.deepEqual(b.color, [205, 92, 41, 130]);
  assert.deepEqual([b.path[0], b.path.at(-1)], [end, start]);
  assert.ok(b.path.some(p => Math.abs(p[1] - 40) > 1e-6));
  assert.deepEqual(flightPresentation(new Map([...flights].reverse()), true).flightByKey.get(b.key)[0], b);
  assert.ok(flightPresentation(flights, false).flightPathData.every(d => d.path.every(p => Math.abs(p[1] - 40) < 1e-9)));
  const hover = buildTrafficHighlightData(b, new Map(), data.flightByKey, flights);
  assert.equal(hover.highlightData.length, 1);
  assert.equal(hover.highlightData[0].path, b.path);
  assert.equal(hover.highlightData[0].color[3], 255);
  assert.equal(b.color[3], 130);
});

test('disconnected runs stay separate and short, repeated segments remain finite', () => {
  const flights = new Map([['a', flightEntry(line([start, start, [116.000001, 40]]), line([end, [116.051, 40]]))],
    ['b', flightEntry(line([end, start]))]]);
  const data = flightPresentation(flights, true);
  assert.equal(data.flightByKey.get('a').length, 2);
  for (const item of data.flightPathData) assert.ok(item.path.flat().every(Number.isFinite));
});
