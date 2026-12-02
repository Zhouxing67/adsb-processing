import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { propertyPatch, requireRevision } from '../src/domain/properties.ts';
import { resolveEffectiveStands } from '../src/domain/features.ts';
import {
  canonicalSegmentKey,
  computeOffsetMiterJoin,
  offsetPolylineSegment,
  offsetSegmentWithPinnedEndpoints,
  segmentScreenAngleDegrees,
} from '../src/domain/geometry.ts';

test('property edits allow only the three business fields', () => {
 assert.deepEqual(propertyPatch({ aeroway: 'parking_position', name: ' A ', ref: '01', source_id: 'overwrite' }), {aeroway:'parking_position',name:'A',ref:'01'});
 assert.throws(() => propertyPatch({aeroway:'invalid'}));
 assert.deepEqual(propertyPatch({aeroway:'taxiway',name:' ',ref:''}),{aeroway:'taxiway',name:null,ref:null});
});
test('graph revision must be a nonnegative safe integer', () => {
 assert.equal(requireRevision(3),3);
 for(const value of [-1,1.5,NaN,Infinity,Number.MAX_SAFE_INTEGER+1])assert.throws(()=>requireRevision(value));
});
test('segment screen angle rotates arrow toward actual travel direction', () => {
 assert.equal(Math.round(segmentScreenAngleDegrees([116.5, 40.0], [116.6, 40.0])), 0);
 assert.equal(Math.round(segmentScreenAngleDegrees([116.5, 40.0], [116.5, 40.1])), -90);
 assert.equal(Math.round(segmentScreenAngleDegrees([116.5, 40.0], [116.5, 39.9])), 90);
 assert.equal(Math.abs(Math.round(segmentScreenAngleDegrees([116.5, 40.0], [116.4, 40.0]))), 180);
});
test('route fan-out keeps endpoints strictly pinned and offsets interior symmetrically', () => {
 const fwd = [[116.5, 40.0], [116.501, 40.0]];
 const rev = [[116.501, 40.0], [116.5, 40.0]];
 assert.equal(canonicalSegmentKey(fwd).key, canonicalSegmentKey(rev).key);
 assert.equal(canonicalSegmentKey(fwd).reversed, false);
 assert.equal(canonicalSegmentKey(rev).reversed, true);
 const shifted = offsetSegmentWithPinnedEndpoints(fwd, 5.5, false);
 assert.equal(shifted.length, 4);
 assert.deepEqual(shifted[0], fwd[0]);
 assert.deepEqual(shifted[3], fwd[1]);
 assert.ok(shifted[1][1] > 40.0);
 assert.ok(shifted[2][1] > 40.0);
});

test('continuous miter join flows smoothly across turns and pins U-turn reversals to the turnaround node', () => {
  const p0 = [116.5, 40.0];
  const p1 = [116.501, 40.0];
  const p2 = [116.501, 40.001];

  const corner = computeOffsetMiterJoin(p0, p1, p2, 5, 5);
  assert.ok(corner !== null);
  assert.ok(corner[0] < p1[0]);
  assert.ok(corner[1] > p1[1]);

  const joinedSeg = offsetPolylineSegment([p0, p1], { offsetMeters: 5, startPoint: [116.5, 40.000045], endPoint: corner });
  assert.equal(joinedSeg.length, 2);
  assert.deepEqual(joinedSeg[1], corner);

  const reversal = computeOffsetMiterJoin(p0, p1, p0, -5, 5);
  assert.equal(reversal, null);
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
