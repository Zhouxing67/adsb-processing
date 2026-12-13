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

test('renderMapSvg includes visible sourceEdges in bounds when no derived edges or nodes exist', async () => {
  if (typeof globalThis.window === 'undefined') {
    const doc = {
      documentElement: { style: {} },
      createElement: () => ({ style: {}, getContext: () => null }),
      addEventListener: () => {},
      removeEventListener: () => {},
    };
    globalThis.window = {
      devicePixelRatio: 1,
      document: doc,
      navigator: { userAgent: 'node', platform: 'node' },
      addEventListener: () => {},
      removeEventListener: () => {},
    };
    globalThis.document = doc;
  }
  const { buildAirportMapSvg } = await import('../src/features/map/mapExport.ts');
  const emptyState = {
    nodes: { type: 'FeatureCollection', features: [] },
    edges: { type: 'FeatureCollection', features: [] },
    stand_clusters: [],
  };
  const sourceEdges = {
    type: 'FeatureCollection',
    features: [
      {
        type: 'Feature',
        geometry: {
          type: 'LineString',
          coordinates: [
            [116.58, 40.07],
            [116.60, 40.08],
          ],
        },
        properties: {
          source_id: 'src-1',
          derived_edge_count: 0,
        },
      },
    ],
  };

  const result = buildAirportMapSvg({
    state: emptyState,
    sourceEdges,
    flights: new Map(),
    routes: new Map(),
    comparisonTrajectories: new Map(),
    visibility: {
      sourceEdges: true,
      taxiwayEdges: true,
      runwayEdges: true,
      parkingEdges: true,
      runwayInterfaceNodes: true,
      parkingEndpointNodes: true,
      intermediateNodes: true,
      flightTrajectories: true,
      flightPaths: true,
      routes: true,
    },
    colorByCluster: false,
  });

  assert.match(result.svg, /id="layer-source-edges"/);
  assert.match(result.svg, /<polyline /);
});

test('buildAirportMapSvg draws all observation dots for compact batch flights', async () => {
  const { buildFlightFeatureCollectionFromCompact } = await import('../src/domain/edgeGeometryIndex.ts');
  const { buildAirportMapSvg } = await import('../src/features/map/mapExport.ts');
  const compactFlight = buildFlightFeatureCollectionFromCompact(
    [
      [116.58, 40.07],
      [116.585, 40.072],
      [116.59, 40.074],
      [116.595, 40.076],
    ],
    [116.58, 40.07],
    'departure:F001',
  );
  const flights = new Map([
    [
      'departure:F001',
      {
        label: 'F001',
        slot: 0,
        trajectoryVisible: true,
        pathVisible: false,
        geometry: { flight: compactFlight, path: null },
      },
    ],
  ]);
  const emptyState = {
    nodes: { type: 'FeatureCollection', features: [] },
    edges: { type: 'FeatureCollection', features: [] },
    stand_clusters: [],
  };
  const result = buildAirportMapSvg({
    state: emptyState,
    flights,
    routes: new Map(),
    comparisonTrajectories: new Map(),
    visibility: {
      sourceEdges: false,
      taxiwayEdges: false,
      runwayEdges: false,
      parkingEdges: false,
      runwayInterfaceNodes: false,
      parkingEndpointNodes: false,
      intermediateNodes: false,
      flightTrajectories: true,
      flightPaths: false,
      routes: false,
    },
    colorByCluster: false,
    spreadRoutes: false,
  });

  // 4 observation dots (fill="#ffffff") + 1 origin badge circle
  const observationDots = result.svg.match(/<circle cx="[^"]+" cy="[^"]+" r="[^"]+" fill="#ffffff"/g) ?? [];
  assert.equal(observationDots.length, 4);
});

test('buildAirportMapSvg exports stand labels, source edge parity, highlights, and optional annotations', async () => {
  const { buildAirportMapSvg, buildExportFilename } = await import('../src/features/map/mapExport.ts');
  const { SOURCE_EDGE_COLORS } = await import('../src/domain/palette.ts');
  const state = {
    graph_id: 'ZBAA',
    nodes: {
      type: 'FeatureCollection',
      features: [
        makeNode('n1', 116.584, 40.072, { degree: 2 }),
        makeNode('n2', 116.590, 40.074, { degree: 1 }),
      ],
    },
    edges: {
      type: 'FeatureCollection',
      features: [
        {
          ...makeEdge('n1', 'n2', 'parking_position', [[116.584, 40.072], [116.590, 40.074]], 1),
          properties: { id: { u: 'n1', v: 'n2', key: 0 }, u: 'n1', v: 'n2', key: 0, aeroway: 'parking_position', ref: '201', cluster_id: 1 },
        },
      ],
    },
    stand_clusters: [],
  };
  const sourceEdges = {
    type: 'FeatureCollection',
    features: [
      {
        type: 'Feature',
        geometry: { type: 'LineString', coordinates: [[116.584, 40.072], [116.588, 40.072]] },
        properties: { source_id: 'src-manual', source_type: 'manual', derived_edge_count: 1 },
      },
      {
        type: 'Feature',
        geometry: { type: 'LineString', coordinates: [[116.588, 40.072], [116.590, 40.074]] },
        properties: { source_id: 'src-selected', source_type: 'osm', derived_edge_count: 1 },
      },
    ],
  };

  const hiddenRoute = new Map([
    ['r-hidden', { label: '01 -> 201', slot: 0, visible: false, geometry: { route: { status: 'verified' }, path: { features: [] } } }],
  ]);

  const res = buildAirportMapSvg({
    state,
    flights: new Map(),
    routes: hiddenRoute,
    comparisonTrajectories: new Map(),
    sourceEdges,
    selectedSourceEdgeId: 'src-selected',
    highlightOverlays: [{ geometry: { type: 'LineString', coordinates: [[116.584, 40.072], [116.590, 40.074]] }, color: '#db2777', emphasis: true }],
    visibility: { taxiways: true, runways: true, runwayInterfaces: false, parking: true, standLabels: true, intermediateNodes: false, sourceEdges: true },
    colorByCluster: true,
    spreadRoutes: true,
    includeAnnotations: true,
  });

  // Stand labels exported
  assert.match(res.svg, /id="layer-stand-labels"/);
  assert.match(res.svg, />201<\/text>/);
  // Manual source edge uses amber; selected source edge uses cobalt
  assert.ok(res.svg.includes(`stroke="${SOURCE_EDGE_COLORS.manual}"`));
  assert.ok(res.svg.includes(`stroke="${SOURCE_EDGE_COLORS.selected}"`));
  // Highlight overlay exported
  assert.match(res.svg, /id="layer-highlights"/);
  // Hidden route does not dim base graph (edge opacity stays ~0.82 instead of 0.34)
  assert.match(res.svg, /id="layer-parking-edges"[^>]*>.*stroke-opacity="0\.82"/);
  // Optional scale bar exported when includeAnnotations=true
  assert.match(res.svg, /id="layer-annotations"/);
  assert.match(res.svg, /id="annotation-scale-bar"/);

  // Semantic filename convention
  const fixedDate = new Date(2026, 2, 1, 8, 5, 9);
  assert.equal(
    buildExportFilename(
      {
        state,
        flights: new Map(),
        routes: hiddenRoute,
        comparisonTrajectories: new Map(),
        sourceEdges,
        visibility: { taxiways: true, runways: true, runwayInterfaces: false, parking: true, intermediateNodes: false, sourceEdges: true },
        colorByCluster: false,
        spreadRoutes: true,
      },
      'svg',
      fixedDate,
    ),
    'ZBAA-graph-sources-20260301-080509.svg',
  );
});
