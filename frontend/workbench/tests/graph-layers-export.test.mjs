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
  assert.doesNotMatch(res.svg, /id="layer-routes"/);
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

function parseHexRgb(hex) {
  const clean = hex.replace('#', '');
  return [
    Number.parseInt(clean.slice(0, 2), 16),
    Number.parseInt(clean.slice(2, 4), 16),
    Number.parseInt(clean.slice(4, 6), 16),
  ];
}

function sampleSvgGradientRgb(stops, pct) {
  if (pct <= stops[0].offset) return stops[0].rgb;
  if (pct >= stops[stops.length - 1].offset) return stops[stops.length - 1].rgb;
  for (let i = 0; i < stops.length - 1; i += 1) {
    const a = stops[i];
    const b = stops[i + 1];
    if (pct <= b.offset) {
      const t = b.offset > a.offset ? (pct - a.offset) / (b.offset - a.offset) : 0;
      return [
        Math.round(a.rgb[0] + (b.rgb[0] - a.rgb[0]) * t),
        Math.round(a.rgb[1] + (b.rgb[1] - a.rgb[1]) * t),
        Math.round(a.rgb[2] + (b.rgb[2] - a.rgb[2]) * t),
      ];
    }
  }
  return stops[stops.length - 1].rgb;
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

test('corridor legend gradient matches shared log1p color mapping for counts 1, 2, mid, max, max=1, and dual corridors', async () => {
  const { buildAirportMapSvg } = await import('../src/features/map/mapExport.ts');
  const { corridorFrequencyRatio, sampleCorridorColor } = await import('../src/features/map/trafficLayerData.ts');

  const seg = coords => ({ type: 'Feature', geometry: { type: 'LineString', coordinates: coords }, properties: {} });
  const makeRoute = (id, slot, segs) => [id, {
    label: id, slot, visible: true,
    geometry: { route: { status: 'verified', total_length_m: 100, edge_count: segs.length, flight_count: 1 }, path: { type: 'FeatureCollection', features: segs.map(seg) } },
  }];

  // Build 12 routes producing edge counts 12 (trunk), 4 (branch A), 2 (branch B), 1 (branch C)
  const eTrunk = [[116.580, 40.070], [116.584, 40.072]];
  const eBrA = [[116.584, 40.072], [116.590, 40.076]];
  const eBrB = [[116.584, 40.072], [116.590, 40.073]];
  const eBrC = [[116.584, 40.072], [116.590, 40.070]];
  const eBrD = [[116.584, 40.072], [116.590, 40.068]];
  const routes = new Map([
    ...Array.from({ length: 4 }, (_, i) => makeRoute(`A${i}`, i, [eTrunk, eBrA])),
    ...Array.from({ length: 2 }, (_, i) => makeRoute(`B${i}`, 4 + i, [eTrunk, eBrB])),
    makeRoute('C0', 6, [eTrunk, eBrC]),
    ...Array.from({ length: 5 }, (_, i) => makeRoute(`D${i}`, 7 + i, [eTrunk, eBrD])),
  ]);

  const emptyState = { graph_id: 'ZBAA', nodes: { type: 'FeatureCollection', features: [] }, edges: { type: 'FeatureCollection', features: [] }, stand_clusters: [] };
  const res = buildAirportMapSvg({
    state: emptyState,
    flights: new Map(),
    routes,
    comparisonTrajectories: new Map(),
    sourceEdges: null,
    visibility: { taxiways: false, runways: false, runwayInterfaces: false, parking: false, intermediateNodes: false, sourceEdges: false },
    colorByCluster: false,
    spreadRoutes: true,
    includeAnnotations: true,
  });

  // Parse gradient stops from SVG
  const gradMatch = res.svg.match(/<linearGradient id="corridor-heatmap"[^>]*>([\s\S]*?)<\/linearGradient>/);
  assert.ok(gradMatch, 'missing corridor-heatmap gradient');
  const stops = [...gradMatch[1].matchAll(/<stop offset="([\d.]+)%" stop-color="(#[0-9a-f]{6})"\/>/g)]
    .map(m => ({ offset: Number(m[1]), rgb: parseHexRgb(m[2]) }));
  assert.ok(stops.length >= 2);

  // Verify color mapping at counts 1, 2, 4, 12 against shared sampleCorridorColor
  const maxCount = 12;
  const rMin = corridorFrequencyRatio(1, maxCount);
  for (const count of [1, 2, 4, 12]) {
    const expected = sampleCorridorColor(count, maxCount);
    const pct = ((corridorFrequencyRatio(count, maxCount) - rMin) / (1 - rMin)) * 100;
    const sampled = sampleSvgGradientRgb(stops, pct);
    for (let ch = 0; ch < 3; ch += 1) {
      assert.ok(
        Math.abs(sampled[ch] - expected[ch]) <= 2,
        `count=${count} channel ${ch}: gradient=${sampled[ch]} vs expected=${expected[ch]}`,
      );
    }
    const hex = '#' + expected.map(v => v.toString(16).padStart(2, '0')).join('');
    assert.ok(res.svg.includes(`stroke="${hex}"`), `rendered SVG missing corridor stroke ${hex} for count=${count}`);
  }

  // Case maxCount = 1 (6 disjoint routes)
  const disjointRoutes = new Map(
    Array.from({ length: 6 }, (_, i) => makeRoute(`U${i}`, i, [[[116.58, 40.07 + i * 0.001], [116.59, 40.07 + i * 0.001]]])),
  );
  const resOne = buildAirportMapSvg({
    state: emptyState,
    flights: new Map(),
    routes: disjointRoutes,
    comparisonTrajectories: new Map(),
    sourceEdges: null,
    visibility: { taxiways: false, runways: false, runwayInterfaces: false, parking: false, intermediateNodes: false, sourceEdges: false },
    colorByCluster: false,
    spreadRoutes: true,
    includeAnnotations: true,
  });
  const gradOne = resOne.svg.match(/<linearGradient id="corridor-heatmap"[^>]*>([\s\S]*?)<\/linearGradient>/);
  assert.ok(gradOne);
  const oneColor = '#' + sampleCorridorColor(1, 1).map(v => v.toString(16).padStart(2, '0')).join('');
  assert.ok(gradOne[1].includes(`offset="0.00%" stop-color="${oneColor}"`));
  assert.ok(gradOne[1].includes(`offset="100.00%" stop-color="${oneColor}"`));

  // Dual corridor (both route corridor and flight corridor) + narrow vertical canvas layout (no overlap, in-bounds)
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
  assert.match(resNarrow.svg, /id="annotation-corridor-legend"/);
  assert.match(resNarrow.svg, /id="annotation-flight-corridor-legend"/);
  assert.match(resNarrow.svg, /id="annotation-scale-bar"/);

  const boxes = ['annotation-corridor-legend', 'annotation-flight-corridor-legend', 'annotation-scale-bar'].map(id => {
    const m = resNarrow.svg.match(new RegExp(`<g id="${id}"[^>]*><rect x="([\\d.]+)" y="([\\d.]+)" width="([\\d.]+)" height="([\\d.]+)"`));
    assert.ok(m, `missing box for ${id}`);
    return { id, x: Number(m[1]), y: Number(m[2]), w: Number(m[3]), h: Number(m[4]) };
  });
  for (const box of boxes) {
    assert.ok(box.x >= 0 && box.x + box.w <= resNarrow.width + 0.5, `${box.id} overflows canvas width`);
    assert.ok(box.y >= 0 && box.y + box.h <= resNarrow.height + 0.5, `${box.id} overflows canvas height`);
  }
  for (let i = 0; i < boxes.length; i += 1) {
    for (let j = i + 1; j < boxes.length; j += 1) {
      const a = boxes[i];
      const b = boxes[j];
      const overlaps = a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
      assert.equal(overlaps, false, `${a.id} overlaps ${b.id} on narrow vertical canvas`);
    }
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
