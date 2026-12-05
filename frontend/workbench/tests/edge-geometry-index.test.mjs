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
