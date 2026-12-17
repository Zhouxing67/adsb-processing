import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';

const { previewObservationOrder, resolveObservationMoveAnchor } = await import('../src/domain/observations.ts');

const sampleRows = [
  { observation_id: '1', longitude: 116.5, latitude: 40.07 },
  { observation_id: '2', longitude: 116.5, latitude: 40.07 },
  { observation_id: '3', longitude: 116.5, latitude: 40.07 },
  { observation_id: '4', longitude: 116.51, latitude: 40.07 },
  { observation_id: '5', longitude: 116.52, latitude: 40.07 },
  { observation_id: '6', longitude: 116.52, latitude: 40.07 },
];

test('previewObservationOrder moves the entire same-coordinate group and aligns to target group boundary', () => {
  // Moving single point '4' into the middle of group A (index 1) places it before group A.
  const movedBefore = previewObservationOrder(sampleRows, '4', 1);
  assert.deepEqual(movedBefore.map(row => row.observation_id), ['4', '1', '2', '3', '5', '6']);
  assert.deepEqual(resolveObservationMoveAnchor(movedBefore, '4'), { anchor_id: '1', placement: 'before' });

  // Moving group A ('1','2','3') onto index 4 (start of group C) places group A after group C.
  const movedAfter = previewObservationOrder(sampleRows, '2', 4);
  assert.deepEqual(movedAfter.map(row => row.observation_id), ['4', '5', '6', '1', '2', '3']);
  assert.deepEqual(resolveObservationMoveAnchor(movedAfter, '2'), { anchor_id: '6', placement: 'after' });
});

test('previewObservationOrder returns original array reference when target stays inside the same group', () => {
  assert.equal(previewObservationOrder(sampleRows, '1', 2), sampleRows);
  assert.equal(previewObservationOrder(sampleRows, '5', 5), sampleRows);
  assert.equal(previewObservationOrder(sampleRows, '1', null), sampleRows);
});
