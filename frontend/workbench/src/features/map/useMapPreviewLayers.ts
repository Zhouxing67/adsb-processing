import type { PointGeometry, SelectedFeature, WorkbenchState } from '@/api/types';
import { formatEdgeId } from '@/domain/features';
import { outwardAzimuthRadians } from '@/domain/geometry';
import { INCIDENT_EDGE_COLORS, MAP_SELECTION_COLOR } from '@/domain/palette';
import L from 'leaflet';
import type { RefObject } from 'react';
import { useEffect } from 'react';
import type { MapPreviewLine } from './types';

interface PreviewLayerOptions {
  previewGroup: RefObject<L.LayerGroup | null>;
  previewRendererRef: RefObject<L.Renderer | null>;
  selected: SelectedFeature[];
  highlightOverlays: MapPreviewLine[];
  suppressIncidentHighlight: boolean;
  drawPoints: Array<[number, number]>;
  previewOverlays: MapPreviewLine[];
  observationLocation: [number, number] | null | undefined;
  state: WorkbenchState;
}

function drawOverlayItem(
  group: L.LayerGroup,
  item: MapPreviewLine,
  pane: string,
  renderer: L.Renderer | undefined,
) {
  const color = item.color ?? '#db2777';
  if (item.geometry.type === 'Point') {
    const [lng, lat] = item.geometry.coordinates;
    L.circleMarker([lat, lng], {
      pane,
      renderer,
      interactive: false,
      radius: item.emphasis ? 10 : 8,
      color: '#fff',
      weight: 3,
      fillColor: color,
      fillOpacity: item.dashed ? 0.45 : 0.92,
    }).addTo(group);
    return;
  }
  const weight = item.emphasis ? 7 : 5;
  L.geoJSON({ type: 'Feature', geometry: item.geometry, properties: {} } as never, {
    style: { color: '#fff', weight: weight + 3.5, opacity: item.dashed ? 0.65 : 0.9, pane, renderer },
    interactive: false,
  }).addTo(group);
  L.geoJSON({ type: 'Feature', geometry: item.geometry, properties: {} } as never, {
    style: {
      color,
      weight,
      opacity: item.emphasis ? 1 : 0.88,
      dashArray: item.dashed ? '8 6' : undefined,
      pane,
      renderer,
    },
    interactive: false,
  }).addTo(group);
}

export function useMapPreviewLayers({
  previewGroup,
  previewRendererRef,
  selected,
  highlightOverlays,
  suppressIncidentHighlight,
  drawPoints,
  previewOverlays,
  observationLocation,
  state,
}: PreviewLayerOptions) {
  useEffect(() => {
    const group = previewGroup.current;
    if (!group) return;
    group.clearLayers();
    const pane = 'previewPane';
    const renderer = previewRendererRef.current ?? undefined;

    // 1. Highlight edges incident to selected node(s) in distinct per-edge colors ordered by azimuth.
    const selectedNodes = selected.filter(
      (feature): feature is Extract<SelectedFeature, { geometry: PointGeometry }> => feature.geometry.type === 'Point',
    );
    const selectedNodeIds = new Set(selectedNodes.map(feature => String(feature.properties.id)));
    if (selectedNodeIds.size > 0 && !suppressIncidentHighlight) {
      const incidentEdges = state.edges.features.filter(
        edge => selectedNodeIds.has(String(edge.properties.u)) || selectedNodeIds.has(String(edge.properties.v)),
      );
      if (incidentEdges.length > 0) {
        const anchor = selectedNodes.length === 1 ? selectedNodes[0].geometry.coordinates : null;
        const orderedIncident = anchor
          ? [...incidentEdges].sort((left, right) => {
              const angleDiff =
                outwardAzimuthRadians(left.geometry.coordinates, anchor) -
                outwardAzimuthRadians(right.geometry.coordinates, anchor);
              if (Math.abs(angleDiff) > 1e-6) return angleDiff;
              return formatEdgeId(left.properties.id).localeCompare(formatEdgeId(right.properties.id));
            })
          : incidentEdges;
        orderedIncident.forEach((edge, index) => {
          const color = INCIDENT_EDGE_COLORS[index % INCIDENT_EDGE_COLORS.length];
          L.geoJSON(edge as never, {
            style: { color: '#fff', weight: 8, opacity: 0.85, pane, renderer },
            interactive: false,
          }).addTo(group);
          L.geoJSON(edge as never, {
            style: { color, weight: 5, opacity: 0.95, pane, renderer },
            interactive: false,
          }).addTo(group);
        });
      }
    }

    // 2. Context highlights (e.g. stand cluster group edges, muted incident edges, warning clusters).
    for (const item of highlightOverlays) {
      if (!item.emphasis) drawOverlayItem(group, item, pane, renderer);
    }

    // 3. Standard selected features.
    selected.forEach(feature => {
      if (feature.geometry.type !== 'Point') {
        L.geoJSON(feature as never, {
          style: { color: '#fff', weight: 9.5, opacity: 0.92, pane, renderer },
          interactive: false,
        }).addTo(group);
      }
      L.geoJSON(feature as never, {
        style: { color: MAP_SELECTION_COLOR, weight: 6, opacity: 1, pane, renderer },
        interactive: false,
        pointToLayer: (_feature, latlng) =>
          L.circleMarker(latlng, {
            pane,
            renderer,
            interactive: false,
            radius: 8,
            color: MAP_SELECTION_COLOR,
            weight: 3,
            fillColor: '#fff',
            fillOpacity: 1,
          }),
      }).addTo(group);
    });

    // 4. Emphasized semantic highlights (e.g. blocked turns in red, focused stand in cluster review).
    for (const item of highlightOverlays) {
      if (item.emphasis) drawOverlayItem(group, item, pane, renderer);
    }

    // 5. Active edit/preview overlays.
    const orderedPreviews = [...previewOverlays].sort(
      (left, right) => Number(Boolean(left.emphasis)) - Number(Boolean(right.emphasis)),
    );
    orderedPreviews.forEach(item => drawOverlayItem(group, item, pane, renderer));

    if (drawPoints.length > 1) {
      L.polyline(
        drawPoints.map(([longitude, latitude]) => [latitude, longitude]),
        { color: MAP_SELECTION_COLOR, weight: 4, dashArray: '6 4', pane, renderer, interactive: false },
      ).addTo(group);
    }
    drawPoints.forEach(([longitude, latitude]) =>
      L.circleMarker([latitude, longitude], {
        pane,
        renderer,
        interactive: false,
        radius: 5,
        color: MAP_SELECTION_COLOR,
        fillOpacity: 1,
      }).addTo(group),
    );
    if (observationLocation) {
      L.circleMarker(observationLocation, {
        pane,
        renderer,
        interactive: false,
        radius: 9,
        color: '#111827',
        weight: 3,
        fillColor: '#facc15',
        fillOpacity: 1,
      }).addTo(group);
    }
  }, [
    selected,
    highlightOverlays,
    suppressIncidentHighlight,
    drawPoints,
    previewOverlays,
    observationLocation,
    state,
    previewGroup,
    previewRendererRef,
  ]);
}
