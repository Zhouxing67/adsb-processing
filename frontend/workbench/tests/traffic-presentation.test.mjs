import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
const { pathPresentation, trajectoryPresentation, buildTrafficHighlightData } = await import('../src/features/map/trafficLayerData.ts');
const { buildAirportMapSvg } = await import('../src/features/map/mapExport.ts');
const pathsFor = (flights, spread) => pathPresentation(flights, new Map(), spread);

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
  const scene = prepareSnapshot(view(flights), headlessStyle);
  const { batches } = scene;
  const flight = pathsFor(flights, true);
  assert.equal(flight.bundle, false);
  assert.equal(flight.arrows.length, 7);
  assert.equal(flight.data[0].width, 3.72);
  assert.deepEqual(trajectoryPresentation(flights).flightTrajData, trajectoryPresentation(new Map([['raw', raw]])).flightTrajData);
  const batch = id => batches.find(b => b.id === id).render({ circle: b => b, path: b => b });
  const endpoints = batch('traffic-match-endpoints');
  assert.deepEqual(endpoints.data.map(endpoints.getPosition), [start, end]);
  const strokes = batch('traffic-match-paths');
  assert.ok(strokes.data.some(d => d.width < 3));
  assert.ok(strokes.data.every(d => d.key === 'departure:1'));
  const { svg } = buildAirportMapSvg(view(flights));
  assert.match(svg, /stroke="#007975"[^>]+stroke-width="3.72"/);
  assert.match(svg, /r="7\.00"[^>]*fill="#007975"/);
});

test('reversed flights share density, preserve endpoints and keep their own highlight and picking geometry', () => {
  const flights = new Map([['departure:1', flightEntry(line([start, end]))],
    ['arrival:2', flightEntry(line([end, start]))]]);
  const data = pathsFor(flights, true);
  assert.equal(data.arrows.length, 0);
  const [a, b] = data.data;
  assert.deepEqual(a.color, [0, 121, 117, 130]);
  assert.deepEqual(b.color, [205, 92, 41, 130]);
  assert.deepEqual([b.path[0], b.path.at(-1)], [end, start]);
  assert.ok(b.path.some(p => Math.abs(p[1] - 40) > 1e-6));
  assert.deepEqual(pathsFor(new Map([...flights].reverse()), true).byId.get(b.hoverId)[0], b);
  assert.ok(pathsFor(flights, false).data.every(d => d.path.every(p => Math.abs(p[1] - 40) < 1e-9)));
  const hover = buildTrafficHighlightData(b, data.byId, new Map(), flights);
  assert.equal(hover.highlightData.length, 1);
  assert.equal(hover.highlightData[0].path, b.path);
  assert.equal(hover.highlightData[0].color[3], 255);
  assert.equal(b.color[3], 130);
});

test('disconnected runs stay separate and short, repeated segments remain finite', () => {
  const flights = new Map([['a', flightEntry(line([start, start, [116.000001, 40]]), line([end, [116.051, 40]]))],
    ['b', flightEntry(line([end, start]))]]);
  const data = pathsFor(flights, true);
  assert.equal(data.byId.get('flight:a').length, 2);
  for (const item of data.data) assert.ok(item.path.flat().every(Number.isFinite));
});

function routeEntry(movement, status = 'verified') {
  return { visible: true, label: 'route', slot: 3, geometry: {
    route: { movement, status, total_length_m: 3000, edge_count: 1, flight_count: 23 },
    path: { features: [line([start, end])] },
  } };
}

for (const movement of ['arrival', 'departure']) {
  test(movement + ' single route and flight produce identical SVG across review states', () => {
    const flights = new Map([[movement + ':1', flightEntry(line([start, end]))]]);
    const reference = buildAirportMapSvg(view(flights)).svg;
    for (const status of ['verified', 'manual', 'rejected']) {
      const routes = new Map([['1', routeEntry(movement, status)]]);
      const input = { ...view(new Map()), routes };
      assert.equal(buildAirportMapSvg(input).svg, reference);
      const item = pathPresentation(input.flights, routes, true).data[0];
      assert.equal(item.kind, 'route');
      assert.match(item.tooltip, /23 架次/);
    }
  });
}

test('one route and one match share density, with independent picks even when keys coincide', () => {
  const key = 'arrival:1';
  const flights = new Map([[key, flightEntry(line([start, end]))]]);
  const routes = new Map([[key, routeEntry('arrival')]]);
  const paths = pathPresentation(flights, routes, true);
  assert.equal(paths.bundle, true);
  assert.equal(paths.arrows.length, 0);
  const [route, flight] = paths.data;
  assert.notDeepEqual(route.path, flight.path);
  assert.deepEqual(route.color, flight.color);
  assert.equal(route.width, flight.width);
  for (const item of paths.data) {
    assert.ok(item.path.some(p => Math.abs(p[1] - 40) > 1e-6));
    const hover = buildTrafficHighlightData(item, paths.byId, new Map(), flights);
    assert.equal(hover.highlightData.length, 1);
    assert.equal(hover.highlightData[0].path, item.path);
    assert.equal(hover.highlightArrows.length, 7);
  }
  const straight = pathPresentation(flights, routes, false);
  assert.deepEqual(straight.data[0].path, straight.data[1].path);
  routes.get(key).visible = false;
  assert.equal(pathPresentation(flights, routes, true).bundle, false);
});

for (const count of [2, 5, 6, 31, 229]) {
  test(count + ' shared routes retain every fiber in the scene and SVG', () => {
    const routes = new Map(Array.from({ length: count }, (_, i) => [String(i), routeEntry('departure')]));
    const input = { ...view(new Map()), routes, includeAnnotations: true };
    const paths = pathPresentation(input.flights, routes, true);
    assert.equal(paths.byId.size, count);
    assert.equal(paths.data.length, count);
    const { svg } = buildAirportMapSvg(input);
    assert.equal((svg.match(/<polyline /g) ?? []).length, count);
    assert.doesNotMatch(svg, /corridor|stroke-dasharray/);
    assert.match(svg, /annotation-scale-bar/);
    assert.ok(paths.data.every(d => d.width === 1.46 && d.color[3] === 130));
  });
}

test('raw observations stay above the matched line and below its endpoint markers', () => {
  const flights = new Map([['departure:1', { ...flightEntry(line([start, end])), trajectoryVisible: true }]]);
  const input = view(flights);
  const ids = prepareSnapshot(input, headlessStyle).batches.map(b => b.id);
  const { svg } = buildAirportMapSvg(input);
  const layers = ['traffic-match-paths', 'traffic-flight-trajectories-dashed', 'traffic-match-endpoints'];
  const groups = ['layer-matched-paths', 'layer-flights', 'layer-matched-markers'];
  for (let i = 0; i < layers.length; i++) {
    assert.ok(ids.includes(layers[i]) && svg.includes(groups[i]));
    if (i) {
      assert.ok(ids.indexOf(layers[i - 1]) < ids.indexOf(layers[i]));
      assert.ok(svg.indexOf(groups[i - 1]) < svg.indexOf(groups[i]));
    }
  }
});

test('turnarounds retain their endpoints and never generate non-finite strokes', () => {
  const route = routeEntry('departure');
  route.geometry.path.features = [line([start, end, start])];
  const paths = pathPresentation(new Map(), new Map([['R', route]]), true);
  const { path } = paths.data[0];
  assert.deepEqual([path[0], path.at(-1)], [start, start]);
  assert.ok(paths.strokes.every(d => d.path.flat().every(Number.isFinite)));
});

test('straight runs compact to endpoints in both sources without losing a turn', () => {
  const key = 'departure:1';
  const flights = new Map([[key, flightEntry(line([start, end]))]]);
  const route = routeEntry('departure');
  const routes = new Map([['1', route]]);
  const data = pathPresentation(flights, routes, false).data;
  for (const item of data) assert.deepEqual(item.path, [start, end]);
  route.geometry.path.features = [line([start, end, [end[0], 40.03]])];
  const turn = pathPresentation(flights, routes, false).byId.get('route:1')[0];
  assert.ok(turn.path.length > 2);
  assert.deepEqual(turn.path.at(-1), [end[0], 40.03]);
});
