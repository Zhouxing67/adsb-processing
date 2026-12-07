import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  buildEdgeGeometryIndex,
  buildFlightFeatureCollectionFromCompact,
  buildPathFeatureCollectionFromEdges,
  flattenPathCoordinates,
} from '../src/domain/edgeGeometryIndex.ts';
import { hexToRgba } from '../src/domain/palette.ts';

const { mergeCorridorChains } = await import('../src/features/map/pathOverlay.ts');

test('buildEdgeGeometryIndex indexes forward and reversed edge coordinates', () => {
  const index = buildEdgeGeometryIndex({
    features: [
      {
        geometry: { type: 'LineString', coordinates: [[116.5, 40.0], [116.51, 40.0]] },
        properties: { u: '10', v: '20', key: 0 },
      },
      {
        geometry: { type: 'LineString', coordinates: [[116.51, 40.0], [116.52, 40.01]] },
        properties: { u: '20', v: '30', key: 0 },
      },
    ],
  });

  const reconstructed = buildPathFeatureCollectionFromEdges(
    [['10', '20', 0], ['20', '30', 0]],
    index,
  );
  assert.equal(reconstructed.features.length, 2);
  assert.deepEqual(reconstructed.features[0].geometry.coordinates, [[116.5, 40.0], [116.51, 40.0]]);

  const reversed = buildPathFeatureCollectionFromEdges([['20', '10', 0]], index);
  assert.equal(reversed.features.length, 1);
  assert.deepEqual(reversed.features[0].geometry.coordinates, [[116.51, 40.0], [116.5, 40.0]]);

  const flattened = flattenPathCoordinates(reconstructed);
  assert.equal(flattened.length, 1);
  assert.deepEqual(flattened[0], [[116.5, 40.0], [116.51, 40.0], [116.52, 40.01]]);
});

test('buildEdgeGeometryIndex orients edges whose stored coordinates run from v to u', () => {
  const nodes = {
    features: [
      { geometry: { type: 'Point', coordinates: [116.5, 40.0] }, properties: { id: '10' } },
      { geometry: { type: 'Point', coordinates: [116.51, 40.0] }, properties: { id: '20' } },
      { geometry: { type: 'Point', coordinates: [116.52, 40.01] }, properties: { id: '30' } },
    ],
  };
  // Edge (10, 20) is stored reversed (v -> u), while (20, 30) is stored forward (u -> v)
  const edges = {
    features: [
      {
        geometry: { type: 'LineString', coordinates: [[116.51, 40.0], [116.505, 40.0], [116.5, 40.0]] },
        properties: { u: '10', v: '20', key: 0 },
      },
      {
        geometry: { type: 'LineString', coordinates: [[116.51, 40.0], [116.52, 40.01]] },
        properties: { u: '20', v: '30', key: 0 },
      },
    ],
  };
  const index = buildEdgeGeometryIndex(edges, nodes);
  const path = buildPathFeatureCollectionFromEdges([['10', '20', 0], ['20', '30', 0]], index);
  assert.deepEqual(path.features[0].geometry.coordinates, [[116.5, 40.0], [116.505, 40.0], [116.51, 40.0]]);
  // Continuous path stays merged into one polyline instead of splitting into disconnected pieces
  const flattened = flattenPathCoordinates(path);
  assert.equal(flattened.length, 1);
  assert.deepEqual(flattened[0], [[116.5, 40.0], [116.505, 40.0], [116.51, 40.0], [116.52, 40.01]]);
});

test('buildFlightFeatureCollectionFromCompact emits only trajectory polyline and origin point', () => {
  const fc = buildFlightFeatureCollectionFromCompact(
    [[116.5, 40.0], [116.505, 40.002], [116.51, 40.005]],
    [116.5, 40.0],
    'departure:F001',
  );
  assert.equal(fc.features.length, 2);
  assert.equal(fc.features[0].geometry.type, 'LineString');
  assert.equal(fc.features[1].geometry.type, 'Point');
  assert.deepEqual(fc.features[1].geometry.coordinates, [116.5, 40.0]);
});

test('hexToRgba converts 6-digit and 3-digit hex strings accurately', () => {
  assert.deepEqual(hexToRgba('#1d5fa7', 180), [29, 95, 167, 180]);
  assert.deepEqual(hexToRgba('#fff', 255), [255, 255, 255, 255]);
});

test('mergeCorridorChains merges consecutive edges only when count and primaryKey match', () => {
  const chains = mergeCorridorChains([
    {
      edgeKey: 'e1',
      coordinates: [[116.5, 40.0], [116.51, 40.0]],
      count: 1,
      forwardCount: 1,
      reverseCount: 0,
      primaryKey: 'flight:A',
    },
    {
      edgeKey: 'e2',
      coordinates: [[116.51, 40.0], [116.52, 40.0]],
      count: 1,
      forwardCount: 1,
      reverseCount: 0,
      primaryKey: 'flight:B',
    },
    {
      edgeKey: 'e3',
      coordinates: [[116.52, 40.0], [116.53, 40.0]],
      count: 1,
      forwardCount: 1,
      reverseCount: 0,
      primaryKey: 'flight:B',
    },
  ]);

  assert.equal(chains.length, 2);
  const byKey = new Map(chains.map(chain => [chain.primaryKey, chain.coordinates]));
  assert.deepEqual(byKey.get('flight:A'), [[116.5, 40.0], [116.51, 40.0]]);
  assert.deepEqual(byKey.get('flight:B'), [[116.51, 40.0], [116.52, 40.0], [116.53, 40.0]]);
});
