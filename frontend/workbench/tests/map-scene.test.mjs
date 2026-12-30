import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
const { stemColor, FLIGHT_COLORS } = await import('../src/domain/palette.ts');
const { normalizeMapSceneInput } = await import('../src/features/map/sceneInput.ts');
const { prepareSnapshot } = await import('../src/features/map/airportScene.ts');
const { headlessStyle } = await import('../src/features/map/sceneStyle.ts');
const { buildAirportMapSvg } = await import('../src/features/map/mapExport.ts');
const { buildEdgeScene, prepareAirportScene } = await import('../src/features/map/graphScene.ts');

const geometry = { type: 'LineString', coordinates: [[116, 40], [116.01, 40]] };
const edge = { geometry, properties: { id: { u: 'a', v: 'b', key: 0 }, aeroway: 'taxiway' } };
const state = { nodes: { features: [] }, edges: { features: [edge] }, stand_clusters: [] };
const input = normalizeMapSceneInput({ state, flights: new Map() });
const inspect = { path: p => p, circle: p => p, text: p => p, arrow: p => p };

test('hover reuses graph geometry and picking identity without mutating the normal style', () => {
  const prepared = prepareAirportScene(state);
  const layer = id => buildEdgeScene(prepared, input.visibility, false, false, id)[0].render(inspect);
  const normal = layer(null);
  const d = normal.data[0];
  const hovered = layer(d.hoverId);
  assert.equal(normal.data, hovered.data);
  assert.equal(d.feature, edge);
  assert.equal(normal.getPath(d), geometry.coordinates);
  assert.equal(hovered.getWidth(d), 5);
  assert.equal(normal.getColor(d)[3], 209);
  assert.match(buildAirportMapSvg(input).svg, /id="layer-taxiways"><polyline [^>]*stroke-opacity="0\.82"/);
});

test('source order, traffic hit targets, overlay halos and dashes follow the interactive stack', () => {
  const route = { visible: true, slot: 0, label: 'A', geometry: {
    path: { features: [{ geometry }] }, route: { status: 'rejected' },
  } };
  const view = { state, flights: new Map(), routes: new Map([['A', route]]), showSourceEdges: true,
    sourceEdges: { features: [{ geometry, properties: { source_id: 'A', source_type: 'manual', derived_edge_count: 1 } }] },
    highlightOverlays: [{ geometry, dashed: true, emphasis: true },
      { geometry: { type: 'Point', coordinates: [116, 40] }, emphasis: true }] };
  for (const sourceEdgesInteractive of [true, false]) {
    const scene = normalizeMapSceneInput({ ...view, sourceEdgesInteractive });
    const snapshot = prepareSnapshot(scene, headlessStyle);
    const batches = snapshot.batches;
    const ids = batches.map(b => b.id);
    assert.equal(ids.indexOf('airport-source-edges') > ids.indexOf('airport-taxiways'), sourceEdgesInteractive);
    const hit = batches.find(b => b.id === 'traffic-match-paths').render(inspect);
    assert.ok(hit.pickable && hit.data.every(d => d.kind === 'route'));
    assert.ok(ids.includes('traffic-match-endpoints'));
    const { svg } = buildAirportMapSvg(scene);
    assert.equal(svg.indexOf('layer-source-edges') > svg.indexOf('layer-taxiways'), sourceEdgesInteractive);
    assert.ok(svg.indexOf('layer-highlights') > svg.indexOf('layer-matched-paths'));
    assert.doesNotMatch(svg, /stroke="#000000"/);
    const highlights = svg.split('id="layer-highlights"')[1];
    assert.match(highlights, /stroke="#ffffff"[^>]*stroke-width="10\.50"/);
    assert.match(highlights, /stroke-width="7\.00" stroke-dasharray="8\.00 6\.00"/);
    assert.match(highlights, /r="10\.00"/);
  }
});

test('read-only stems and links retain their picking keys and colors in the shared traffic scene and export', () => {
  const stem = { visible: true, owner: 'S1', movement: 'arrival', label: 'S1', color: stemColor(0),
    geometry: { path: { features: [{ geometry }] } } };
  const link = { ...stem, label: 'L1', color: FLIGHT_COLORS[2] };
  const routes = new Map([['S1', stem], ['link:L1', link]]);
  const scene = normalizeMapSceneInput({ state, routes, flights: new Map() });
  const { batches } = prepareSnapshot(scene, headlessStyle);
  const paths = batches.find(batch => batch.id === 'traffic-match-paths').render(inspect);
  assert.ok(paths.pickable);
  assert.deepEqual(paths.data.map(row => row.key), [...routes.keys()]);
  assert.ok(paths.data.every(row => row.width === 1.46 && row.color[3] === 130));
  assert.ok(!batches.some(batch => batch.id.includes('-foreground')));
  const svg = buildAirportMapSvg(scene).svg.toLowerCase();
  for (const entry of routes.values()) assert.ok(svg.includes(`stroke="${entry.color.toLowerCase()}"`));
});

test('overlapping routes keep their lanes while stems retain standalone styling above them', () => {
  const path = { features: [{ geometry }] };
  const stem = { visible: true, owner: 'S', movement: 'arrival', label: 'S', color: stemColor(0), geometry: { path } };
  const route = { visible: true, label: 'R', geometry: { path, route: { movement: 'arrival' } } };
  for (const spreadRoutes of [true, false]) {
    const scene = entries => normalizeMapSceneInput({ state, flights: new Map(), routes: new Map(entries), spreadRoutes });
    const alone = scene([['S', stem]]);
    const mixed = scene([['S', { ...stem, foreground: true }], ['R', route]]);
    const baseline = scene([['S', route], ['R', route]]);
    const layers = view => prepareSnapshot(view, headlessStyle).batches.map(batch => batch.render(inspect));
    const overlay = layers(mixed);
    const ids = ['paths-halo', 'paths', 'arrows', 'arrows-halo', 'endpoints', 'start'];
    const single = layers(alone);
    const background = overlay.findIndex(layer => layer.id === 'traffic-match-paths');
    assert.ok(background >= 0);
    assert.deepEqual(overlay[background].data, layers(baseline).find(layer =>
      layer.id === 'traffic-match-paths').data.filter(row => row.key === 'R'));
    for (const name of ids) {
      const id = 'traffic-match-' + name;
      const topId = name === 'arrows-halo' ? 'traffic-match-arrows-foreground-halo' : id + '-foreground';
      const index = overlay.findIndex(layer => layer.id === topId);
      assert.ok(index > background, topId);
      assert.ok(overlay[index].pickable === single.find(layer => layer.id === id).pickable);
      assert.deepEqual(overlay[index].data, single.find(layer => layer.id === id).data);
    }
    const svg = buildAirportMapSvg(mixed).svg;
    assert.ok(svg.indexOf('id="layer-foreground"') > svg.indexOf('id="layer-matched-paths"'));
  }
});
