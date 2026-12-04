import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';

const {
  partitionAirportGraph,
  resolveEdgeColor,
  resolveParkingColor,
} = await import('../src/features/map/graphLayers.ts');
const { AEROWAY_EDGE_COLORS, standClusterColor } = await import('../src/domain/palette.ts');

function makeNode(id, lng, lat, { nodeType = 'unclassified', degree = 2, color = '#416878' } = {}) {
  return {
    type: 'Feature',
    geometry: { type: 'Point', coordinates: [lng, lat] },
    properties: {
      id,
      node_type: nodeType,
      degree,
      color,
      radius: degree === 1 ? 4 : 2.75,
    },
  };
}

function makeEdge(u, v, aeroway, coords, clusterId = null) {
  return {
    type: 'Feature',
    geometry: { type: 'LineString', coordinates: coords },
    properties: {
      id: { u, v, key: 0 },
      u,
      v,
      key: 0,
      aeroway,
      cluster_id: clusterId,
    },
  };
}

test('partitionAirportGraph separates taxiways, runways, parking + degree-1 endpoints, runway interfaces, and intermediate nodes', () => {
  const state = {
    nodes: {
      type: 'FeatureCollection',
      features: [
        makeNode('n_rwy_end', 116.50, 40.00, { degree: 1 }),
        makeNode('n_rwy_int', 116.51, 40.00, { nodeType: 'runway_interface', degree: 3 }),
        makeNode('n_twy_mid', 116.52, 40.00, { degree: 3 }),
        makeNode('n_stand_end', 116.52, 40.01, { degree: 1 }),
        makeNode('n_iso', 116.53, 40.00, { degree: 0 }),
      ],
    },
    edges: {
      type: 'FeatureCollection',
      features: [
        makeEdge('n_rwy_end', 'n_rwy_int', 'runway', [[116.50, 40.00], [116.51, 40.00]]),
        makeEdge('n_rwy_int', 'n_twy_mid', 'taxiway', [[116.51, 40.00], [116.52, 40.00]]),
        makeEdge('n_twy_mid', 'n_iso', null, [[116.52, 40.00], [116.53, 40.00]]),
        makeEdge('n_twy_mid', 'n_stand_end', 'parking_position', [[116.52, 40.00], [116.52, 40.01]], 2),
      ],
    },
  };

  const partition = partitionAirportGraph(state);

  assert.equal(partition.runwayEdges.length, 1);
  assert.equal(partition.taxiwayEdges.length, 2); // taxiway + unclassified fallback
  assert.equal(partition.parkingEdges.length, 1);

  assert.deepEqual(
    partition.runwayInterfaceNodes.map(n => n.properties.id),
    ['n_rwy_int'],
  );
  assert.deepEqual(
    partition.parkingEndpointNodes.map(item => ({ id: item.feature.properties.id, clusterId: item.clusterId })),
    [{ id: 'n_stand_end', clusterId: 2 }],
  );
  assert.deepEqual(
    partition.intermediateNodes.map(n => n.properties.id),
    ['n_rwy_end', 'n_twy_mid', 'n_iso'],
  );

  assert.equal(
    partition.runwayInterfaceNodes.length +
      partition.parkingEndpointNodes.length +
      partition.intermediateNodes.length,
    state.nodes.features.length,
  );
});

test('resolveParkingColor and resolveEdgeColor follow cluster coloring and taxiway fallback', () => {
  assert.equal(resolveParkingColor(2, false), AEROWAY_EDGE_COLORS.parking_position);
  assert.equal(resolveParkingColor(2, true), standClusterColor(2));
  assert.equal(resolveEdgeColor('runway', null, false), AEROWAY_EDGE_COLORS.runway);
  assert.equal(resolveEdgeColor(null, null, false), AEROWAY_EDGE_COLORS.taxiway);
});
