import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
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
