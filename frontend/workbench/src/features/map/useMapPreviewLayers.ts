import type { Layer } from '@deck.gl/core';
import type { PathStyleExtensionProps } from '@deck.gl/extensions';
import { PathStyleExtension } from '@deck.gl/extensions';
import { PathLayer, ScatterplotLayer } from '@deck.gl/layers';
import type { PointGeometry, SelectedFeature, WorkbenchState } from '@/api/types';
import { formatEdgeId } from '@/domain/features';
import { outwardAzimuthRadians } from '@/domain/geometry';
import { hexToRgba, INCIDENT_EDGE_COLORS, MAP_SELECTION_COLOR, type RgbaColor } from '@/domain/palette';
import { useMemo } from 'react';
import type { MapPreviewLine } from './types';

const DASH_EXTENSION = new PathStyleExtension({ dash: true });

interface PreviewLineDatum {
  path: Array<[number, number]>;
  color: RgbaColor;
  haloAlpha: number;
  width: number;
  haloWidth: number;
  dashed: boolean;
}

interface PreviewPointDatum {
  position: [number, number];
  fillColor: RgbaColor;
  lineColor: RgbaColor;
  radius: number;
  lineWidth: number;
}

interface PreviewLayerOptions {
  selected: SelectedFeature[];
  highlightOverlays: MapPreviewLine[];
  suppressIncidentHighlight: boolean;
  drawPoints: Array<[number, number]>;
  previewOverlays: MapPreviewLine[];
  observationLocation: [number, number] | null | undefined;
  state: WorkbenchState;
}

function collectOverlayItem(
  item: MapPreviewLine,
  lines: PreviewLineDatum[],
  points: PreviewPointDatum[],
): void {
  const colorHex = item.color ?? '#db2777';
  if (item.geometry.type === 'Point') {
    points.push({
      position: item.geometry.coordinates,
      fillColor: hexToRgba(colorHex, Math.round((item.dashed ? 0.45 : 0.92) * 255)),
      lineColor: [255, 255, 255, 255],
      radius: item.emphasis ? 10 : 8,
      lineWidth: 3,
    });
    return;
  }
  const coords = item.geometry.coordinates;
  if (coords.length < 2) return;
  const weight = item.emphasis ? 7 : 5;
  lines.push({
    path: coords,
    color: hexToRgba(colorHex, Math.round((item.emphasis ? 1 : 0.88) * 255)),
    haloAlpha: Math.round((item.dashed ? 0.65 : 0.9) * 255),
    width: weight,
    haloWidth: weight + 3.5,
    dashed: Boolean(item.dashed),
  });
}

function buildLinePair(idPrefix: string, data: PreviewLineDatum[]): Layer[] {
  if (data.length === 0) return [];
  const solid = data.filter(d => !d.dashed);
  const dashed = data.filter(d => d.dashed);
  const layers: Layer[] = [
    new PathLayer<PreviewLineDatum>({
      id: `${idPrefix}-halo`,
      data,
      getPath: d => d.path,
      getColor: d => [255, 255, 255, d.haloAlpha],
      getWidth: d => d.haloWidth,
      widthUnits: 'pixels',
      capRounded: true,
      jointRounded: true,
      pickable: false,
    }),
  ];
  if (solid.length > 0) {
    layers.push(
      new PathLayer<PreviewLineDatum>({
        id: `${idPrefix}-solid`,
        data: solid,
        getPath: d => d.path,
        getColor: d => d.color,
        getWidth: d => d.width,
        widthUnits: 'pixels',
        capRounded: true,
        jointRounded: true,
        pickable: false,
      }),
    );
  }
  if (dashed.length > 0) {
    layers.push(
      new PathLayer<PreviewLineDatum, PathStyleExtensionProps<PreviewLineDatum>>({
        id: `${idPrefix}-dashed`,
        data: dashed,
        getPath: d => d.path,
        getColor: d => d.color,
        getWidth: d => d.width,
        getDashArray: d => [8 / d.width, 6 / d.width],
        dashJustified: true,
        extensions: [DASH_EXTENSION],
        widthUnits: 'pixels',
        capRounded: true,
        jointRounded: true,
        pickable: false,
      }),
    );
  }
  return layers;
}

export function useMapPreviewLayers({
  selected,
  highlightOverlays,
  suppressIncidentHighlight,
  drawPoints,
  previewOverlays,
  observationLocation,
  state,
}: PreviewLayerOptions): Layer[] {
  return useMemo(() => {
    const layers: Layer[] = [];

    // 1. Highlight edges incident to selected node(s) in distinct per-edge colors ordered by azimuth.
    const incidentLines: PreviewLineDatum[] = [];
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
          if (edge.geometry.coordinates.length < 2) return;
          incidentLines.push({
            path: edge.geometry.coordinates,
            color: hexToRgba(INCIDENT_EDGE_COLORS[index % INCIDENT_EDGE_COLORS.length], 242),
            haloAlpha: 217,
            width: 5,
            haloWidth: 8,
            dashed: false,
          });
        });
      }
    }
    layers.push(...buildLinePair('preview-incident', incidentLines));

    // 2. Context highlights (non-emphasis).
    const contextLines: PreviewLineDatum[] = [];
    const contextPoints: PreviewPointDatum[] = [];
    for (const item of highlightOverlays) {
      if (!item.emphasis) collectOverlayItem(item, contextLines, contextPoints);
    }
    layers.push(...buildLinePair('preview-context', contextLines));

    // 3. Standard selected features.
    const selectedLines: PreviewLineDatum[] = [];
    const selectedPoints: PreviewPointDatum[] = [];
    const selectionColor = hexToRgba(MAP_SELECTION_COLOR, 255);
    for (const feature of selected) {
      if (feature.geometry.type === 'Point') {
        selectedPoints.push({
          position: feature.geometry.coordinates,
          fillColor: [255, 255, 255, 255],
          lineColor: selectionColor,
          radius: 8,
          lineWidth: 3,
        });
      } else if (feature.geometry.coordinates.length >= 2) {
        selectedLines.push({
          path: feature.geometry.coordinates,
          color: selectionColor,
          haloAlpha: 235,
          width: 6,
          haloWidth: 9.5,
          dashed: false,
        });
      }
    }
    layers.push(...buildLinePair('preview-selected', selectedLines));

    // 4. Emphasized highlights + active edit/preview overlays.
    const activeLines: PreviewLineDatum[] = [];
    const activePoints: PreviewPointDatum[] = [...contextPoints, ...selectedPoints];
    for (const item of highlightOverlays) {
      if (item.emphasis) collectOverlayItem(item, activeLines, activePoints);
    }
    const orderedPreviews = [...previewOverlays].sort(
      (left, right) => Number(Boolean(left.emphasis)) - Number(Boolean(right.emphasis)),
    );
    for (const item of orderedPreviews) {
      collectOverlayItem(item, activeLines, activePoints);
    }
    layers.push(...buildLinePair('preview-active', activeLines));

    // 5. Draw polyline + points + observation location.
    if (drawPoints.length > 1) {
      layers.push(
        new PathLayer<{ path: Array<[number, number]> }, PathStyleExtensionProps<{ path: Array<[number, number]> }>>({
          id: 'preview-draw-line',
          data: [{ path: drawPoints }],
          getPath: d => d.path,
          getColor: selectionColor,
          getWidth: 4,
          getDashArray: [6 / 4, 4 / 4],
          dashJustified: true,
          extensions: [DASH_EXTENSION],
          widthUnits: 'pixels',
          capRounded: true,
          jointRounded: true,
          pickable: false,
        }),
      );
    }
    for (const coord of drawPoints) {
      activePoints.push({
        position: coord,
        fillColor: selectionColor,
        lineColor: selectionColor,
        radius: 5,
        lineWidth: 1,
      });
    }
    if (observationLocation) {
      const [lat, lng] = observationLocation;
      activePoints.push({
        position: [lng, lat],
        fillColor: [250, 204, 21, 255],
        lineColor: [17, 24, 39, 255],
        radius: 9,
        lineWidth: 3,
      });
    }
    if (activePoints.length > 0) {
      layers.push(
        new ScatterplotLayer<PreviewPointDatum>({
          id: 'preview-points',
          data: activePoints,
          getPosition: d => d.position,
          getFillColor: d => d.fillColor,
          getLineColor: d => d.lineColor,
          getRadius: d => d.radius,
          radiusUnits: 'pixels',
          stroked: true,
          lineWidthUnits: 'pixels',
          getLineWidth: d => d.lineWidth,
          pickable: false,
        }),
      );
    }

    return layers;
  }, [selected, highlightOverlays, suppressIncidentHighlight, drawPoints, previewOverlays, observationLocation, state]);
}
