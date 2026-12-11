import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { layoutMapLabels, rectsOverlap } from '../src/domain/mapLabelLayout.ts';

const item = (id, x = 100, y = 100, extra = {}) => ({ id: String(id), text: String(id), x, y, radius: 5, width: 24, height: 20, priority: 1, required: false, ...extra });
const options = extra => ({ width: 400, height: 300, gap: 4, pointGap: 4, points: [], segments: [], background: [], ...extra });
function assertReadable(labels, width = 400, height = 300) {
  for (let i = 0; i < labels.length; i++) {
    const box = labels[i].box;
    assert.ok(box.x >= 0 && box.y >= 0 && box.x + box.width <= width && box.y + box.height <= height);
    for (let j = 0; j < i; j++) assert.equal(rectsOverlap(box, labels[j].box, 4), false);
  }
}
test('dense and coincident labels stay separate and retain the current identity and true sequence', () => {
  const items = Array.from({ length: 200 }, (_, index) => item(index, 100, 100, { text: String(index + 1),
    priority: index === 70 ? 4 : index === 71 ? 3 : 1, required: index === 70 }));
  const result = layoutMapLabels(items, options({ points: items }));
  assertReadable(result);
  assert.ok(result.length < items.length);
  assert.equal(result[0].id, '70');
  assert.equal(result[0].text, '71');
  assert.ok(result.some(label => label.id === '71'));
});
test('the current on-screen label survives blocked positions, clamping at the viewport edge', () => {
  const result = layoutMapLabels([item('current', 0, 0, { required: true, priority: 4 }), item('ordinary', 0, 0)],
    options({ points: [item('obstacle', 0, 0, { radius: 500 })] }));
  assertReadable(result);
  assert.equal(result.length, 1);
  assert.equal(result[0].leader, true);
  assert.equal(result[0].id, 'current');
});
test('normal labels avoid background stands while priority annotations can reserve the area', () => {
  const background = [{ x: 0, y: 0, width: 400, height: 300 }];
  assert.equal(layoutMapLabels([item('ordinary')], options({ background })).length, 0);
  assert.equal(layoutMapLabels([item('hovered', 100, 100, { priority: 3 })], options({ background })).length, 1);
});
test('labels avoid trajectory segments and nearby observation dots', () => {
  const result = layoutMapLabels([item('1')], options({ segments: [{ from: [100, 100], to: [200, 0] }] }));
  assert.equal(result[0].corner, 1);
  const dotResult = layoutMapLabels([item('1')], options({ points: [item('dot', 120, 80, { radius: 8 })] }));
  assert.notEqual(dotResult[0].corner, 0);
});
test('small pans retain preferred placements; sparse labels keep their original numbers', () => {
  const items = [item('8', 80, 100), item('27', 240, 100)];
  const first = layoutMapLabels(items, options());
  const previous = new Map(first.map(label => [label.id, label.corner]));
  const second = layoutMapLabels(items.map(point => ({ ...point, x: point.x + 1 })), options({ previous }));
  assert.deepEqual(second.map(label => label.text), ['8', '27']);
  assert.deepEqual(second.map(label => label.corner), first.map(label => label.corner));
  assert.equal(second[0].box.x, first[0].box.x + 1);
});
test('off-screen and invalid anchors are omitted without pinning a label to the screen', () => {
  assert.equal(layoutMapLabels([item('outside', -1, 20, { required: true }), item('invalid', NaN, 20)], options()).length, 0);
});
