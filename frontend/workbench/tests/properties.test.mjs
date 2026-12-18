import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { propertyPatch } from '../src/domain/properties.ts';
import { resolveEffectiveStands } from '../src/domain/features.ts';
import {
  canonicalSegmentKey,
  segmentScreenAngleDegrees,
} from '../src/domain/geometry.ts';

test('property edits allow only the three business fields', () => {
 assert.deepEqual(propertyPatch({ aeroway: 'parking_position', name: ' A ', ref: '01', source_id: 'overwrite' }), {aeroway:'parking_position',name:'A',ref:'01'});
 assert.throws(() => propertyPatch({aeroway:'invalid'}));
 assert.deepEqual(propertyPatch({aeroway:'taxiway',name:' ',ref:''}),{aeroway:'taxiway',name:null,ref:null});
});
test('segment screen angle rotates arrow toward actual travel direction', () => {
 assert.equal(Math.round(segmentScreenAngleDegrees([116.5, 40.0], [116.6, 40.0])), 0);
 assert.equal(Math.round(segmentScreenAngleDegrees([116.5, 40.0], [116.5, 40.1])), -90);
 assert.equal(Math.round(segmentScreenAngleDegrees([116.5, 40.0], [116.5, 39.9])), 90);
 assert.equal(Math.abs(Math.round(segmentScreenAngleDegrees([116.5, 40.0], [116.4, 40.0]))), 180);
});
test('canonicalSegmentKey normalizes forward and reverse segment orientation', () => {
 const fwd = [[116.5, 40.0], [116.501, 40.0]];
 const rev = [[116.501, 40.0], [116.5, 40.0]];
 assert.equal(canonicalSegmentKey(fwd).key, canonicalSegmentKey(rev).key);
 assert.equal(canonicalSegmentKey(fwd).reversed, false);
 assert.equal(canonicalSegmentKey(rev).reversed, true);
});

test('resolveEffectiveStands unions selected stands and clusters and guards empty clusters', () => {
  const clusters = [
    { c_id: 1, name: 'A', stands: [], stand_refs: ['103', '104'] },
    { c_id: 2, name: 'Empty', stands: [], stand_refs: [] },
  ];
  assert.deepEqual(resolveEffectiveStands(['105'], [], clusters), ['105']);
  assert.deepEqual(resolveEffectiveStands(['104', '105'], [1], clusters), ['104', '105', '103']);
  assert.deepEqual(resolveEffectiveStands([], [2], clusters), ['__unmatched_cluster__']);
});
