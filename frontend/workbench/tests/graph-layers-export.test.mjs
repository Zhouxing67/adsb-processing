import './register-typescript.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';

const {
  collectRunwayThresholdLabels,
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
  // Like MapView, a loaded route dims the base even when its path is hidden.
  assert.match(res.svg, /id="layer-parking-edges"><polyline [^>]*stroke-opacity="0\.34"/);
  assert.doesNotMatch(res.svg, /id="layer-matched-paths"/);
  assert.ok(res.svg.indexOf('layer-stand-labels') > res.svg.indexOf('layer-highlights'));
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

function parseScaleLabelToMeters(label) {
  const m = label.trim().match(/^([\d.]+)\s*(cm|m|km)$/);
  assert.ok(m, `unexpected scale label: ${label}`);
  const value = Number(m[1]);
  if (m[2] === 'km') return value * 1000;
  if (m[2] === 'cm') return value / 100;
  return value;
}

test('scale bar ground distance strictly matches SVG Mercator pixel distance across local to regional scales', async () => {
  const { buildAirportMapSvg } = await import('../src/features/map/mapExport.ts');
  const EARTH_CIRC_M = 2 * Math.PI * 6_378_137;
  const lat = 40.075;
  const metersPerDegLng = (EARTH_CIRC_M * Math.cos((lat * Math.PI) / 180)) / 360;

  // Cover local stand (20 m), short trajectory (150 m), full airport (3,000 m), regional extent (60,000 m)
  for (const groundSpanM of [20, 150, 3000, 60000]) {
    const dLng = groundSpanM / metersPerDegLng;
    const state = {
      graph_id: 'ZBAA',
      nodes: { type: 'FeatureCollection', features: [] },
      edges: {
        type: 'FeatureCollection',
        features: [makeEdge('a', 'b', 'taxiway', [[116.58, lat], [116.58 + dLng, lat]])],
      },
      stand_clusters: [],
    };
    const res = buildAirportMapSvg({
      state,
      flights: new Map(),
      routes: new Map(),
      comparisonTrajectories: new Map(),
      sourceEdges: null,
      visibility: { taxiways: true, runways: false, runwayInterfaces: false, parking: false, intermediateNodes: false, sourceEdges: false },
      colorByCluster: false,
      spreadRoutes: false,
      includeAnnotations: true,
    });

    // Extract actual drawn polyline pixel span
    const ptsMatch = res.svg.match(/id="layer-taxiways"[^>]*><polyline[^>]*points="([\d.]+),([\d.]+) ([\d.]+),([\d.]+)"/);
    assert.ok(ptsMatch, `missing taxiway polyline for ${groundSpanM}m`);
    const segPx = Math.hypot(Number(ptsMatch[3]) - Number(ptsMatch[1]), Number(ptsMatch[4]) - Number(ptsMatch[2]));
    const actualMetersPerPx = groundSpanM / segPx;

    // Extract scale bar line length and text label
    const scaleGroup = res.svg.match(/<g id="annotation-scale-bar"[^>]*>([\s\S]*?)<\/g>/);
    assert.ok(scaleGroup, `missing scale bar for ${groundSpanM}m`);
    const lineMatch = scaleGroup[1].match(/<line x1="([\d.]+)" y1="([\d.]+)" x2="([\d.]+)" y2="([\d.]+)"/);
    const labelMatch = scaleGroup[1].match(/<text[^>]*>([^<]+)<\/text>/);
    assert.ok(lineMatch && labelMatch);
    const barPx = Number(lineMatch[3]) - Number(lineMatch[1]);
    const labelMeters = parseScaleLabelToMeters(labelMatch[1]);
    const scaleBarMetersPerPx = labelMeters / barPx;

    // Scale bar ratio must strictly match actual SVG Mercator ground-meters-per-pixel (<0.5% tolerance)
    const relError = Math.abs(scaleBarMetersPerPx - actualMetersPerPx) / actualMetersPerPx;
    assert.ok(
      relError < 0.005,
      `scale bar mismatch at ${groundSpanM}m: label=${labelMatch[1]} (${barPx.toFixed(2)}px -> ${scaleBarMetersPerPx.toFixed(4)} m/px) vs actual ${actualMetersPerPx.toFixed(4)} m/px`,
    );

    // Label mantissa must be one of {1, 2, 2.5, 5} * 10^n
    const exp = Math.floor(Math.log10(labelMeters));
    const mantissa = Math.round((labelMeters / Math.pow(10, exp)) * 100) / 100;
    assert.ok([1, 2, 2.5, 5].includes(mantissa), `unexpected mantissa ${mantissa} for ${labelMatch[1]}`);
  }
});

test('mixed fibers export separately with an in-bounds scale on narrow canvases', async () => {
  const { buildAirportMapSvg } = await import('../src/features/map/mapExport.ts');
  const seg = coords => ({ type: 'Feature', geometry: { type: 'LineString', coordinates: coords }, properties: {} });
  const makeRoute = (id, slot, segs) => [id, {
    label: id, slot, visible: true,
    geometry: { route: { status: 'verified', total_length_m: 100, edge_count: segs.length, flight_count: 1 }, path: { type: 'FeatureCollection', features: segs.map(seg) } },
  }];

  const narrowState = {
    graph_id: 'ZBAA',
    nodes: { type: 'FeatureCollection', features: [] },
    edges: {
      type: 'FeatureCollection',
      features: [makeEdge('n1', 'n2', 'runway', [[116.580, 40.060], [116.5805, 40.090]])],
    },
    stand_clusters: [],
  };
  const narrowFlights = new Map(
    Array.from({ length: 6 }, (_, i) => [`F${i}`, {
      label: `F${i}`, slot: i, trajectoryVisible: false, pathVisible: true,
      geometry: { flight: { type: 'FeatureCollection', features: [] }, path: { type: 'FeatureCollection', features: [seg([[116.580, 40.060], [116.5805, 40.090]])] } },
    }]),
  );
  const narrowRoutes = new Map(
    Array.from({ length: 6 }, (_, i) => makeRoute(`NR${i}`, i, [[[116.580, 40.060], [116.5805, 40.090]]])),
  );
  const resNarrow = buildAirportMapSvg({
    state: narrowState,
    flights: narrowFlights,
    routes: narrowRoutes,
    comparisonTrajectories: new Map(),
    sourceEdges: null,
    visibility: { taxiways: false, runways: true, runwayInterfaces: false, parking: false, intermediateNodes: false, sourceEdges: false },
    colorByCluster: false,
    spreadRoutes: true,
    includeAnnotations: true,
  });
  assert.doesNotMatch(resNarrow.svg, /corridor|航班频次/);
  const paths = resNarrow.svg.split('id="layer-matched-paths"')[1].split('</g>')[0];
  assert.equal(paths.match(/<polyline /g).length, 12);
  assert.match(resNarrow.svg, /id="annotation-scale-bar"/);

  const boxes = ['annotation-scale-bar'].map(id => {
    const m = resNarrow.svg.match(new RegExp(`<g id="${id}"[^>]*><rect x="([\\d.]+)" y="([\\d.]+)" width="([\\d.]+)" height="([\\d.]+)"`));
    assert.ok(m, `missing box for ${id}`);
    return { id, x: Number(m[1]), y: Number(m[2]), w: Number(m[3]), h: Number(m[4]) };
  });
  const [, viewWidth, viewHeight] = resNarrow.svg.match(/viewBox="0 0 (\d+) (\d+)"/);
  assert.equal(resNarrow.height, 1200);
  for (const box of boxes) {
    assert.ok(box.x >= 0 && box.x + box.w <= Number(viewWidth) + 0.5, `${box.id} overflows canvas width`);
    assert.ok(box.y >= 0 && box.y + box.h <= Number(viewHeight) + 0.5, `${box.id} overflows canvas height`);
  }
});

test('collectRunwayThresholdLabels places bidirectional designators at matching physical thresholds and exports SVG badges', async () => {
  const { buildAirportMapSvg } = await import('../src/features/map/mapExport.ts');
  const makeRunwayEdge = (u, v, coords, ref) => {
    const edge = makeEdge(u, v, 'runway', coords);
    edge.properties.ref = ref;
    return edge;
  };
  const runwayEdges = [
    makeRunwayEdge('r1', 'r2', [[116.618, 40.055], [116.615, 40.075]], '01/19'),
    makeRunwayEdge('r2', 'r3', [[116.615, 40.075], [116.611, 40.095]], '01/19'),
    makeRunwayEdge('r4', 'r5', [[116.599, 40.055], [116.594, 40.090]], '18L/36R'),
  ];

  const labels = collectRunwayThresholdLabels(runwayEdges);
  const byLabel = new Map(labels.map(item => [item.label, item]));

  assert.equal(labels.length, 4);
  // 01 heads north -> placed at south threshold (lower lat), outward south (+Y in screen coords)
  assert.equal(byLabel.get('01').lat, 40.055);
  assert.ok(byLabel.get('01').outwardY > 0.9);
  // 19 heads south -> placed at north threshold (higher lat), outward north (-Y in screen coords)
  assert.equal(byLabel.get('19').lat, 40.095);
  assert.ok(byLabel.get('19').outwardY < -0.9);
  // 36R at south end, 18L at north end
  assert.equal(byLabel.get('36R').lat, 40.055);
  assert.equal(byLabel.get('18L').lat, 40.090);

  const state = {
    airport_code: 'ZBAA',
    nodes: { type: 'FeatureCollection', features: [] },
    edges: { type: 'FeatureCollection', features: runwayEdges },
  };
  const withLabels = buildAirportMapSvg({
    state,
    flights: new Map(),
    routes: new Map(),
    comparisonTrajectories: new Map(),
    sourceEdges: null,
    visibility: {
      taxiways: false,
      runways: true,
      runwayInterfaces: false,
      runwayLabels: true,
      parking: false,
      intermediateNodes: false,
      sourceEdges: false,
    },
    colorByCluster: false,
    spreadRoutes: true,
  });
  assert.match(withLabels.svg, /id="layer-runway-labels"/);
  assert.match(withLabels.svg, />01<\/text>/);
  assert.match(withLabels.svg, />19<\/text>/);
  assert.match(withLabels.svg, />18L<\/text>/);
  assert.match(withLabels.svg, />36R<\/text>/);

  const withoutLabels = buildAirportMapSvg({
    state,
    flights: new Map(),
    routes: new Map(),
    comparisonTrajectories: new Map(),
    sourceEdges: null,
    visibility: {
      taxiways: false,
      runways: true,
      runwayInterfaces: false,
      runwayLabels: false,
      parking: false,
      intermediateNodes: false,
      sourceEdges: false,
    },
    colorByCluster: false,
    spreadRoutes: true,
  });
  assert.doesNotMatch(withoutLabels.svg, /id="layer-runway-labels"/);
});

test('output sizing preserves the entire logical map including annotations in both orientations', async () => {
  const { buildAirportMapSvg } = await import('../src/features/map/mapExport.ts');
  for (const end of [[116.04, 40.001], [116.001, 40.04]]) {
    const edge = makeEdge('a', 'b', 'taxiway', [[116, 40], end]);
    const input = {
      state: { nodes: { features: [] }, edges: { features: [edge] }, stand_clusters: [] },
      visibility: { taxiways: true }, flights: new Map(), routes: new Map(), comparisonTrajectories: new Map(),
      includeAnnotations: true,
    };
    const base = buildAirportMapSvg(input);
    assert.equal(Math.max(base.width, base.height), 1200);
    assert.ok(base.svg.includes('annotation-scale-bar'));
    const [, w, h] = base.svg.match(/viewBox="0 0 (\d+) (\d+)"/);
    for (const longSide of [800, 1379, 2400, 8192]) {
      const resized = buildAirportMapSvg({ ...input, longSide });
      assert.equal(Math.max(resized.width, resized.height), longSide);
      assert.equal(resized.width, Math.round(w * longSide / Math.max(w, h)));
      assert.equal(resized.height, Math.round(h * longSide / Math.max(w, h)));
      assert.ok(resized.svg.endsWith(base.svg.slice(base.svg.indexOf('viewBox='))));
    }
  }
});

test('empty maps honor requested output size and invalid sizes fail before drawing', async () => {
  const { buildAirportMapSvg } = await import('../src/features/map/mapExport.ts');
  const input = {
    state: { nodes: { features: [] }, edges: { features: [] }, stand_clusters: [] },
    visibility: {}, flights: new Map(), routes: new Map(), comparisonTrajectories: new Map(),
  };
  const empty = buildAirportMapSvg({ ...input, longSide: 900 });
  assert.deepEqual([empty.width, empty.height], [900, 600]);
  for (const longSide of [0, -10, 1.5, NaN, Infinity]) {
    assert.throws(() => buildAirportMapSvg({ ...input, longSide }), RangeError);
  }
  assert.throws(() => buildAirportMapSvg({ ...input, longSide: 8193 }, 'png'), /8192/);
});
