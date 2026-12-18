import './register-typescript.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
const { continuous, edgeKey } = await import('../src/features/surface/routing.ts');
const { routingScene } = await import('../src/features/map/routingScene.ts');

function edge(u, v, key=0, role=null) {
  return {properties:{id:{u,v,key},aeroway:'taxiway',editable_attributes:{role}},
    geometry:{coordinates:[[0,0],[1,0],[2,0]]}};
}

test('continuous selection respects forks, parallel edges and manual boundaries', () => {
  const a=edge('1','2'), b=edge('2','3'), c=edge('3','4');
  assert.deepEqual(continuous([a,b,c],[b]),[b,a,c]);
  assert.deepEqual(continuous([a,b,c,edge('3','5')],[a]),[a,b]);
  assert.deepEqual(continuous([a,b,c,edge('2','3',1)],[a]),[a]);
  assert.deepEqual(continuous([a,b,edge('3','4',0,'normal')],[a]),[a,b]);
});

test('map follows returned start nodes even when canonical ID reverses geometry', () => {
  const feature=edge('2','1');
  const edgeId={u:'1',v:'2',key:0};
  function arrows(mode, effective, starts) {
    const batches=routingScene({edges:{features:[feature]}},{
      mode,keys:new Set([edgeKey(edgeId)]),
      preview:{edges:[{edge:edgeId,effective,[mode]:starts}]},
    });
    return batches.find(b=>b.id==='routing-arrows').render({arrow:b=>b.data});
  }
  const incoming=arrows('arrival','rapid_exit',['1']);
  assert.equal(Math.abs(incoming[0].angle),180);
  assert.equal(arrows('departure','rapid_exit',[]).length,0);
  for (const mode of ['arrival','departure']) {
    const pair=arrows(mode,'runway_crossing',['1','2']);
    assert.equal(pair.length,2);
    assert.equal(Math.abs(pair[0].angle-pair[1].angle),180);
    assert.equal(arrows(mode,'runway_crossing',[]).length,0);
  }
  const stand=arrows('departure','parking_position',['1','2']);
  assert.equal(stand.length,2);
  assert.equal(Math.abs(stand[0].angle-stand[1].angle),180);
  assert.ok(stand[0].position[0]<stand[1].position[0]);
  assert.equal(arrows('physical','parking_position',['1','2']).length,0);
});
