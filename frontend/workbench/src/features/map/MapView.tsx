import { memo, useEffect, useRef } from 'react';
import L from 'leaflet';
import type { LeafletMouseEvent, Map as LeafletMap } from 'leaflet';
import type { LineGeometry, MapFlightEntry, MapRouteEntry, PointGeometry, SelectedFeature, SourceEdgeFeature, SourceEdgeFeatureCollection, WorkbenchState } from '../../api/types';
import type { FocusFeatureRequest, FocusFlightRequest } from '../../app/WorkbenchContext';
import { formatEdgeId } from '../../domain/features';
import { outwardAzimuthRadians } from '../../domain/geometry';
import type { GeoBounds } from '../../domain/geometry';
import {
  AEROWAY_EDGE_COLORS,
  FLIGHT_COLORS as colors,
  INCIDENT_EDGE_COLORS,
  MAP_SELECTION_COLOR,
  ROUTE_COLORS as routeColors,
  ROUTE_STATUS_LABELS as routeStatusLabels,
  UNCLUSTERED_STAND_COLOR,
  standClusterColor,
} from '../../domain/palette';
import { useMapBoxSelect } from './useMapBoxSelect';
import {
  addStyledPathOverlay,
  applySpreadOffset,
  buildEdgeOccupants,
  computeSpreadSignature,
  fitGeoJsonEntries,
} from './pathOverlay';
import {
  findOverlappingSourceEdges,
  sourceEdgeStyle,
  sourceEdgeTooltip,
} from './sourceEdgeLayer';

export interface MapPreviewLine {
  geometry: LineGeometry | PointGeometry;
  color?: string;
  emphasis?: boolean;
  dashed?: boolean;
}
function escapeHtml(value: unknown) { return String(value ?? '—').replace(/[&<>"']/g, character => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[character]!); }
function featureTooltip(feature: GeoJSON.Feature) {
  const properties = feature.properties ?? {};
  const node = feature.geometry.type === 'Point';
  const identity = node ? properties.id : formatEdgeId(properties.id);
  const details = [
    properties.aeroway,
    properties.ref,
    properties.name,
    properties.cluster_id != null ? `类别 #${properties.cluster_id}` : null,
  ].filter(
    value => value !== null && value !== undefined && value !== '',
  );
  const suffix = details.length ? ` · ${details.map(escapeHtml).join(' / ')}` : '';
  return `<strong>${node ? '节点' : '边'} ${escapeHtml(identity)}</strong>${suffix}`;
}
interface Props {
  state: WorkbenchState;
  flights: Map<string, MapFlightEntry>;
  routes?: Map<string, MapRouteEntry>;
  baseLayer?: 'none' | 'osm' | 'satellite';
  showEdges?: boolean;
  showSourceEdges?: boolean;
  sourceEdges?: SourceEdgeFeatureCollection | null;
  sourceEdgesInteractive?: boolean;
  selectedSourceEdgeId?: string | null;
  showParking?: boolean;
  showNodes?: boolean;
  spreadRoutes?: boolean;
  colorByCluster?: boolean;
  zoomLocked?: boolean;
  boxSelectEnabled?: boolean;
  boxSelectSticky?: boolean;
  mapId?: string;
  selected?: SelectedFeature[];
  suppressIncidentHighlight?: boolean;
  drawPoints?: Array<[number, number]>;
  previewOverlays?: MapPreviewLine[];
  focusFlightRequest?: FocusFlightRequest | null;
  focusRouteRequest?: FocusFlightRequest | null;
  focusFeatureRequest?: FocusFeatureRequest | null;
  fitMapVersion?: number;
  fitRoutesVersion?: number;
  observationLocation?: [number, number] | null;
  onFeature(feature: SelectedFeature, clickPoint?: [number, number]): void;
  onSourceEdgeClick?(matches: SourceEdgeFeature[], clickPoint: [number, number]): void;
  onMapClick(longitude: number, latitude: number): void;
  onBoxSelect?(bounds: GeoBounds): void;
  onFlightClick?(flightKey: string): void;
  onRouteClick?(routeId: string): void;
}

function resolveEdgeColor(
  aeroway: unknown,
  clusterId: number | null,
  clusterMode: boolean,
): string {
  if (aeroway === 'parking_position') {
    if (!clusterMode) return AEROWAY_EDGE_COLORS.parking_position;
    return clusterId !== null ? standClusterColor(clusterId) : UNCLUSTERED_STAND_COLOR;
  }
  if (aeroway === 'runway') return AEROWAY_EDGE_COLORS.runway;
  if (aeroway === 'taxiway') return AEROWAY_EDGE_COLORS.taxiway;
  return AEROWAY_EDGE_COLORS.other;
}

function resolveEdgeWeight(
  aeroway: unknown,
  clusterId: number | null,
  dimmed: boolean,
  clusterMode: boolean,
): number {
  if (dimmed) return aeroway === 'parking_position' ? 2.2 : 1.9;
  if (aeroway === 'runway') return 4.2;
  if (aeroway === 'parking_position') return clusterMode && clusterId !== null ? 3.8 : 3.2;
  return 2.8;
}

const EMPTY_ROUTES: Map<string, MapRouteEntry> = new Map();
const EMPTY_PREVIEWS: MapPreviewLine[] = [];

export const MapView = memo(function MapView({ state, flights, routes = EMPTY_ROUTES, baseLayer = 'none', showEdges = true, showSourceEdges = false, sourceEdges = null, sourceEdgesInteractive = false, selectedSourceEdgeId = null, showParking = true, showNodes = true, spreadRoutes = true, colorByCluster = false, zoomLocked = false, boxSelectEnabled = false, boxSelectSticky = false, mapId = 'map', selected = [], suppressIncidentHighlight = false, drawPoints = [], previewOverlays = EMPTY_PREVIEWS, focusFlightRequest, focusRouteRequest, focusFeatureRequest, fitMapVersion = 0, fitRoutesVersion = 0, observationLocation, onFeature, onSourceEdgeClick, onMapClick, onBoxSelect, onFlightClick, onRouteClick }: Props) {
  const element = useRef<HTMLDivElement>(null);
  const mapRef = useRef<LeafletMap | null>(null);
  const sourceEdgesRendererRef = useRef<L.Renderer | null>(null);
  const nodesRendererRef = useRef<L.Renderer | null>(null);
  const previewRendererRef = useRef<L.Renderer | null>(null);
  const initialBoundsRef = useRef<L.LatLngBounds | null>(null);
  const edgesGroup = useRef<L.LayerGroup | null>(null);
  const sourceEdgesGroup = useRef<L.LayerGroup | null>(null);
  const sourceEdgesLayerRef = useRef<L.GeoJSON | null>(null);
  const parkingGroup = useRef<L.LayerGroup | null>(null);
  const nodesGroup = useRef<L.LayerGroup | null>(null);
  const edgesLayerRef = useRef<L.GeoJSON | null>(null);
  const parkingLayerRef = useRef<L.GeoJSON | null>(null);
  const flightGroup = useRef<L.LayerGroup | null>(null);
  const flightLayersRef = useRef<Map<string, { entry: MapFlightEntry; spreadSig: string; layer: L.LayerGroup }>>(new Map());
  const routeGroup = useRef<L.LayerGroup | null>(null);
  const routeLayersRef = useRef<Map<string, { entry: MapRouteEntry; spreadSig: string; layer: L.LayerGroup }>>(new Map());
  const previewGroup = useRef<L.LayerGroup | null>(null);
  const baseLayers = useRef<Record<'osm' | 'satellite', L.TileLayer> | null>(null);
  const fitted = useRef(false);
  const flightsRef = useRef(flights);
  const routesRef = useRef(routes);
  const colorByClusterRef = useRef(colorByCluster);
  const zoomLockedRef = useRef(zoomLocked);
  const selectedSourceEdgeIdRef = useRef(selectedSourceEdgeId);
  const featureHandler = useRef(onFeature);
  const sourceEdgeClickHandler = useRef(onSourceEdgeClick);
  const mapClickHandler = useRef(onMapClick);
  const boxSelectHandler = useRef(onBoxSelect);
  const flightClickHandler = useRef(onFlightClick);
  const routeClickHandler = useRef(onRouteClick);
  flightsRef.current = flights;
  routesRef.current = routes;
  colorByClusterRef.current = colorByCluster;
  zoomLockedRef.current = zoomLocked;
  selectedSourceEdgeIdRef.current = selectedSourceEdgeId;
  featureHandler.current = onFeature;
  sourceEdgeClickHandler.current = onSourceEdgeClick;
  mapClickHandler.current = onMapClick;
  boxSelectHandler.current = onBoxSelect;
  flightClickHandler.current = onFlightClick;
  routeClickHandler.current = onRouteClick;

  const hasOverlay = flights.size > 0 || routes.size > 0;
  const hasOverlayRef = useRef(hasOverlay);
  hasOverlayRef.current = hasOverlay;

  const edgeStyle = (feature?: GeoJSON.Feature) => {
    const properties = feature?.properties as Record<string, unknown> | undefined;
    const aeroway = properties?.aeroway;
    const clusterMode = colorByClusterRef.current;
    const dimmed = hasOverlayRef.current;
    const rawClusterId = properties?.cluster_id;
    const clusterId = typeof rawClusterId === 'number' ? rawClusterId : null;
    return {
      color: resolveEdgeColor(aeroway, clusterId, clusterMode),
      weight: resolveEdgeWeight(aeroway, clusterId, dimmed, clusterMode),
      opacity: dimmed ? 0.34 : 0.82,
    };
  };

  useEffect(() => {
    if (!element.current) return;
    const flightLayers = flightLayersRef.current;
    const routeLayers = routeLayersRef.current;
    const map = L.map(element.current, {
      preferCanvas: true,
      renderer: L.canvas({ padding: 1.0, tolerance: 8 }),
      zoomControl: false,
      minZoom: 3,
      maxZoom: 26,
      zoomSnap: .25,
      zoomDelta: .5,
      inertiaDeceleration: 6000,
      inertiaMaxSpeed: 450,
      easeLinearity: .1,
    });
    L.control.zoom({ position: 'bottomright' }).addTo(map);
    const sourceEdgesPane = map.createPane('sourceEdgesPane');
    sourceEdgesPane.style.zIndex = '450';
    sourceEdgesPane.style.pointerEvents = 'auto';
    const nodesPane = map.createPane('nodesPane');
    nodesPane.style.zIndex = '620';
    nodesPane.style.pointerEvents = 'none';
    const previewPane = map.createPane('previewPane');
    previewPane.style.zIndex = '630';
    previewPane.style.pointerEvents = 'none';
    sourceEdgesRendererRef.current = L.svg({ padding: 1.0, pane: 'sourceEdgesPane' });
    nodesRendererRef.current = L.svg({ padding: 1.0, pane: 'nodesPane' });
    previewRendererRef.current = L.svg({ padding: 1.0, pane: 'previewPane' });
    const osm = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxNativeZoom: 19, maxZoom: 26, attribution: '© OpenStreetMap contributors' });
    const satellite = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', { maxNativeZoom: 19, maxZoom: 26, attribution: 'Esri, Maxar, Earthstar Geographics' });
    baseLayers.current = { osm, satellite };
    edgesGroup.current = L.layerGroup();
    sourceEdgesGroup.current = L.layerGroup();
    parkingGroup.current = L.layerGroup();
    nodesGroup.current = L.layerGroup();
    flightGroup.current = L.layerGroup().addTo(map);
    routeGroup.current = L.layerGroup().addTo(map);
    previewGroup.current = L.layerGroup().addTo(map);
    map.on('click', (event: LeafletMouseEvent) => mapClickHandler.current(event.latlng.lng, event.latlng.lat));
    mapRef.current = map;
    let resizeFrame = 0;
    const resizeObserver = new ResizeObserver(() => {
      window.cancelAnimationFrame(resizeFrame);
      resizeFrame = window.requestAnimationFrame(() => {
        map.invalidateSize({ animate: false, pan: false });
        if (
          !fitted.current &&
          initialBoundsRef.current?.isValid() &&
          element.current &&
          element.current.clientWidth > 0 &&
          element.current.clientHeight > 0
        ) {
          map.fitBounds(initialBoundsRef.current, { padding: [24, 24] });
          fitted.current = true;
        }
      });
    });
    resizeObserver.observe(element.current);
    return () => {
      resizeObserver.disconnect();
      window.cancelAnimationFrame(resizeFrame);
      map.remove();
      mapRef.current = null;
      sourceEdgesRendererRef.current = null;
      nodesRendererRef.current = null;
      previewRendererRef.current = null;
      initialBoundsRef.current = null;
      fitted.current = false;
      edgesGroup.current = null;
      sourceEdgesGroup.current = null;
      sourceEdgesLayerRef.current = null;
      parkingGroup.current = null;
      nodesGroup.current = null;
      edgesLayerRef.current = null;
      parkingLayerRef.current = null;
      flightLayers.clear();
      flightGroup.current = null;
      routeLayers.clear();
      routeGroup.current = null;
      previewGroup.current = null;
      baseLayers.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current, layers = baseLayers.current;
    if (!map || !layers) return;
    Object.values(layers).forEach(layer => { if (map.hasLayer(layer)) map.removeLayer(layer); });
    if (baseLayer !== 'none') layers[baseLayer].addTo(map);
  }, [baseLayer]);

  useEffect(() => {
    const map = mapRef.current;
    const eGroup = edgesGroup.current;
    const pGroup = parkingGroup.current;
    const nGroup = nodesGroup.current;
    if (!map || !eGroup || !pGroup || !nGroup) return;
    eGroup.clearLayers();
    pGroup.clearLayers();
    nGroup.clearLayers();

    const makeEdgeLayer = (features: typeof state.edges.features) => {
      const geo = L.geoJSON({ ...state.edges, features } as never, {
        style: edgeStyle,
        onEachFeature: (feature, layer) => {
          layer.bindTooltip(featureTooltip(feature), { sticky: true, direction: 'top', offset: [0, -8] });
          layer.on('click', event => {
            L.DomEvent.stopPropagation(event);
            featureHandler.current(feature as SelectedFeature, [event.latlng.lng, event.latlng.lat]);
          });
          if (layer instanceof L.Path) {
            layer.on('mouseover', () => layer.setStyle({ weight: 5, color: '#243746', opacity: 1 }));
            layer.on('mouseout', () => geo.resetStyle(layer));
          }
        },
      });
      return geo;
    };

    const derivedFeatures = state.edges.features.filter(feature => feature.properties.aeroway !== 'parking_position');
    const parkingFeatures = state.edges.features.filter(feature => feature.properties.aeroway === 'parking_position');
    const derivedLayer = makeEdgeLayer(derivedFeatures).addTo(eGroup);
    const parkingLayer = makeEdgeLayer(parkingFeatures).addTo(pGroup);
    edgesLayerRef.current = derivedLayer;
    parkingLayerRef.current = parkingLayer;

    const nodesLayer = L.geoJSON(state.nodes as never, {
      pointToLayer: (feature, latlng) => {
        const p = feature.properties as Record<string, unknown>;
        if (p.node_type === 'runway_interface') {
          return L.marker(latlng, {
            pane: 'nodesPane',
            icon: L.divIcon({ className: 'business-node-icon runway-interface', html: 'R', iconSize: [16, 16] }),
          });
        }
        return L.circleMarker(latlng, {
          pane: 'nodesPane',
          renderer: nodesRendererRef.current ?? undefined,
          radius: Math.max(Number(p.radius) || 0, 3.2),
          color: '#fff',
          weight: 1,
          fillColor: String(p.color || '#416878'),
          fillOpacity: 0.85,
        });
      },
      onEachFeature: (feature, layer) => {
        layer.bindTooltip(featureTooltip(feature), { direction: 'top', offset: [0, -8] });
        layer.on('click', event => {
          L.DomEvent.stopPropagation(event);
          featureHandler.current(feature as SelectedFeature);
        });
      },
    }).addTo(nGroup);

    const bounds = L.featureGroup([derivedLayer, parkingLayer, nodesLayer]).getBounds();
    initialBoundsRef.current = bounds.isValid() ? bounds : null;
    if (!fitted.current && bounds.isValid() && element.current && element.current.clientWidth > 0 && element.current.clientHeight > 0) {
      map.invalidateSize({ animate: false, pan: false });
      map.fitBounds(bounds, { padding: [24, 24] });
      fitted.current = true;
    }
  }, [state]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const sync = (group: L.LayerGroup | null, visible: boolean) => {
      if (!group) return;
      if (visible && !map.hasLayer(group)) group.addTo(map);
      else if (!visible && map.hasLayer(group)) map.removeLayer(group);
    };
    sync(edgesGroup.current, showEdges);
    sync(sourceEdgesGroup.current, showSourceEdges);
    sync(parkingGroup.current, showParking);
    sync(nodesGroup.current, showNodes);
    const pane = map.getPane('sourceEdgesPane');
    if (pane) {
      pane.style.zIndex = sourceEdgesInteractive ? '450' : '390';
      pane.style.pointerEvents = sourceEdgesInteractive ? 'auto' : 'none';
    }
    flightGroup.current?.eachLayer(() => {});
  }, [showEdges, showSourceEdges, sourceEdgesInteractive, showParking, showNodes]);

  useEffect(() => {
    const map = mapRef.current;
    const sGroup = sourceEdgesGroup.current;
    if (!map || !sGroup) return;
    sGroup.clearLayers();
    sourceEdgesLayerRef.current = null;
    if (!sourceEdges?.features.length) return;

    const geo = L.geoJSON(sourceEdges as never, {
      pane: 'sourceEdgesPane',
      style: feature => ({
        ...sourceEdgeStyle(feature as unknown as SourceEdgeFeature, selectedSourceEdgeIdRef.current),
        pane: 'sourceEdgesPane',
        renderer: sourceEdgesRendererRef.current ?? undefined,
      }),
      onEachFeature: (feature, layer) => {
        const sourceFeature = feature as unknown as SourceEdgeFeature;
        layer.bindTooltip(sourceEdgeTooltip(sourceFeature), { sticky: true, direction: 'top', offset: [0, -8] });
        layer.on('click', event => {
          L.DomEvent.stopPropagation(event);
          const matches = findOverlappingSourceEdges(map, sourceEdges.features, event.latlng);
          sourceEdgeClickHandler.current?.(
            matches.length ? matches : [sourceFeature],
            [event.latlng.lng, event.latlng.lat],
          );
        });
        if (layer instanceof L.Path) {
          layer.on('mouseover', () => layer.setStyle({ weight: 5, opacity: 1 }));
          layer.on('mouseout', () => geo.resetStyle(layer));
        }
      },
    }).addTo(sGroup);
    sourceEdgesLayerRef.current = geo;
  }, [sourceEdges]);

  useEffect(() => {
    sourceEdgesLayerRef.current?.setStyle(feature =>
      sourceEdgeStyle(feature as unknown as SourceEdgeFeature, selectedSourceEdgeId),
    );
  }, [selectedSourceEdgeId]);

  useEffect(() => {
    edgesLayerRef.current?.setStyle(edgeStyle);
    parkingLayerRef.current?.setStyle(edgeStyle);
  }, [hasOverlay, colorByCluster]);

  useEffect(() => {
    const group = flightGroup.current;
    if (!group) return;
    const rendered = flightLayersRef.current;

    for (const [key, record] of rendered.entries()) {
      if (!flights.has(key)) {
        group.removeLayer(record.layer);
        rendered.delete(key);
      }
    }

    const edgeOccupants = spreadRoutes
      ? buildEdgeOccupants(
          [...flights.entries()]
            .filter(([, entry]) => entry.pathVisible && Boolean(entry.geometry.path))
            .sort((a, b) => a[1].slot - b[1].slot)
            .map(([id, entry]) => ({ id, path: entry.geometry.path! })),
        )
      : new Map<string, string[]>();

    for (const [key, entry] of flights.entries()) {
      const spreadSig = entry.pathVisible
        ? computeSpreadSignature(key, entry.geometry.path, edgeOccupants, spreadRoutes)
        : 'hidden';
      const existing = rendered.get(key);
      if (
        existing &&
        existing.spreadSig === spreadSig &&
        existing.entry.geometry === entry.geometry &&
        existing.entry.slot === entry.slot &&
        existing.entry.label === entry.label &&
        existing.entry.trajectoryVisible === entry.trajectoryVisible &&
        existing.entry.pathVisible === entry.pathVisible
      ) {
        continue;
      }
      if (existing) group.removeLayer(existing.layer);

      const subGroup = L.layerGroup();
      const color = colors[entry.slot % colors.length];
      const geometry = entry.geometry;
      const interactiveLayers: Array<L.GeoJSON> = [];
      const handleFlightClick = (event: LeafletMouseEvent) => {
        L.DomEvent.stopPropagation(event);
        interactiveLayers.forEach(layer => layer.bringToFront());
        flightClickHandler.current?.(key);
      };
      if (entry.pathVisible && geometry.path) {
        const displayPath = applySpreadOffset(geometry.path, key, edgeOccupants, spreadRoutes);
        interactiveLayers.push(
          ...addStyledPathOverlay(displayPath, { color, onClick: handleFlightClick }, subGroup),
        );
      }
      if (entry.trajectoryVisible) {
        const trajLayer = L.geoJSON(geometry.flight as never, {
          style: { color, weight: 3, dashArray: '7 6', opacity: .9 },
          pointToLayer: (_f, ll) => L.circleMarker(ll, { radius: 4, color, fillColor: '#fff', weight: 2, fillOpacity: 1 }),
          onEachFeature: (_feature, layer) => {
            layer.on('click', handleFlightClick);
          },
        }).addTo(subGroup);
        interactiveLayers.push(trajLayer);
      }
      const point = geometry.flight.features.find(feature => feature.geometry.type === 'Point');
      if (entry.trajectoryVisible && point?.geometry.type === 'Point') {
        const marker = L.marker([point.geometry.coordinates[1], point.geometry.coordinates[0]], {
          icon: L.divIcon({
            className: 'flight-map-label',
            html: `<b style="background:${color}">${entry.slot + 1}</b>`,
            iconSize: [20, 20],
            iconAnchor: [10, 10],
          }),
        });
        marker.bindTooltip(escapeHtml(entry.label), { direction: 'top', offset: [0, -10] });
        marker.on('click', handleFlightClick);
        marker.addTo(subGroup);
      }
      subGroup.addTo(group);
      rendered.set(key, { entry, spreadSig, layer: subGroup });
    }
  }, [flights, spreadRoutes]);

  useEffect(() => {
    const group = routeGroup.current;
    if (!group) return;
    const rendered = routeLayersRef.current;

    for (const [routeId, record] of rendered.entries()) {
      if (!routes.has(routeId)) {
        group.removeLayer(record.layer);
        rendered.delete(routeId);
      }
    }

    const edgeOccupants = spreadRoutes
      ? buildEdgeOccupants(
          [...routes.entries()]
            .filter(([, entry]) => entry.visible)
            .sort((a, b) => a[1].slot - b[1].slot)
            .map(([id, entry]) => ({ id, path: entry.geometry.path })),
        )
      : new Map<string, string[]>();

    for (const [routeId, entry] of routes.entries()) {
      const spreadSig = entry.visible
        ? computeSpreadSignature(routeId, entry.geometry.path, edgeOccupants, spreadRoutes)
        : 'hidden';
      const existing = rendered.get(routeId);
      if (
        existing &&
        existing.spreadSig === spreadSig &&
        existing.entry.geometry === entry.geometry &&
        existing.entry.slot === entry.slot &&
        existing.entry.label === entry.label &&
        existing.entry.visible === entry.visible
      ) {
        continue;
      }
      if (existing) group.removeLayer(existing.layer);

      const subGroup = L.layerGroup();
      if (entry.visible) {
        const color = routeColors[entry.slot % routeColors.length];
        const route = entry.geometry.route;
        const rejected = route.status === 'rejected';
        const verified = route.status === 'verified' || route.status === 'manual';
        const displayPath = applySpreadOffset(entry.geometry.path, routeId, edgeOccupants, spreadRoutes);

        const interactiveLayers: Array<L.GeoJSON> = [];
        const handleRouteClick = (event: LeafletMouseEvent) => {
          L.DomEvent.stopPropagation(event);
          interactiveLayers.forEach(layer => layer.bringToFront());
          routeClickHandler.current?.(routeId);
        };
        const tooltip = `<strong>${escapeHtml(entry.label)}</strong> · ${Math.round(route.total_length_m)} m · ${route.edge_count} 边 · ${route.flight_count ?? 0} 架次 · ${escapeHtml(routeStatusLabels[route.status] ?? route.status)}`;
        interactiveLayers.push(
          ...addStyledPathOverlay(
            displayPath,
            {
              color,
              weight: verified ? 5.5 : rejected ? 3.5 : 4.5,
              opacity: rejected ? 0.65 : 0.95,
              dashArray: rejected ? '8 6' : undefined,
              haloWeight: verified ? 9 : 7.5,
              haloOpacity: rejected ? 0.5 : 0.88,
              tooltip,
              onClick: handleRouteClick,
            },
            subGroup,
          ),
        );
      }
      subGroup.addTo(group);
      rendered.set(routeId, { entry, spreadSig, layer: subGroup });
    }
  }, [routes, spreadRoutes]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || (!focusRouteRequest && fitRoutesVersion === 0)) return;
    fitGeoJsonEntries(map, routesRef.current, focusRouteRequest?.key, entry => entry.geometry.path, {
      single: 20,
      all: 19,
    });
  }, [focusRouteRequest, fitRoutesVersion]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || (!focusFlightRequest && fitMapVersion === 0)) return;
    fitGeoJsonEntries(map, flightsRef.current, focusFlightRequest?.key, entry => entry.geometry.flight, {
      single: 21,
      all: 20,
    });
  }, [focusFlightRequest, fitMapVersion]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !focusFeatureRequest) return;
    map.invalidateSize({ animate: false, pan: false });
    const { feature } = focusFeatureRequest;
    if (feature.geometry.type === 'Point') {
      const [lng, lat] = feature.geometry.coordinates;
      if (zoomLockedRef.current) {
        map.panTo([lat, lng], { animate: false });
      } else {
        map.setView([lat, lng], Math.max(map.getZoom(), 18), { animate: false });
      }
    } else {
      const bounds = L.geoJSON(feature as never).getBounds();
      if (bounds.isValid()) {
        if (zoomLockedRef.current) {
          map.panTo(bounds.getCenter(), { animate: false });
        } else {
          map.fitBounds(bounds, { padding: [80, 80], maxZoom: 18.5, animate: false });
        }
      }
    }
  }, [focusFeatureRequest]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !observationLocation) return;
    map.invalidateSize({ animate: false, pan: false });
    map.setView(observationLocation, Math.max(map.getZoom(), 18), { animate: false });
  }, [observationLocation]);

  useEffect(() => {
    const group = previewGroup.current;
    if (!group) return;
    group.clearLayers();
    const pane = 'previewPane';
    const renderer = previewRendererRef.current ?? undefined;

    // Highlight edges incident to selected node(s) in distinct per-edge colors ordered by azimuth.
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
        pointToLayer: (_feature, latlng) => L.circleMarker(latlng, { pane, renderer, interactive: false, radius: 8, color: MAP_SELECTION_COLOR, weight: 3, fillColor: '#fff', fillOpacity: 1 }),
      }).addTo(group);
    });
    const orderedPreviews = [...previewOverlays].sort(
      (left, right) => Number(Boolean(left.emphasis)) - Number(Boolean(right.emphasis)),
    );
    orderedPreviews.forEach(item => {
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
          opacity: item.emphasis ? 1 : 0.92,
          dashArray: item.dashed ? '8 6' : undefined,
          pane,
          renderer,
        },
        interactive: false,
      }).addTo(group);
    });
    if (drawPoints.length > 1) L.polyline(drawPoints.map(([longitude, latitude]) => [latitude, longitude]), { color: MAP_SELECTION_COLOR, weight: 4, dashArray: '6 4', pane, renderer, interactive: false }).addTo(group);
    drawPoints.forEach(([longitude, latitude]) => L.circleMarker([latitude, longitude], { pane, renderer, interactive: false, radius: 5, color: MAP_SELECTION_COLOR, fillOpacity: 1 }).addTo(group));
    if (observationLocation) L.circleMarker(observationLocation, { pane, renderer, interactive: false, radius: 9, color: '#111827', weight: 3, fillColor: '#facc15', fillOpacity: 1 }).addTo(group);
  }, [selected, suppressIncidentHighlight, drawPoints, previewOverlays, observationLocation, state]);

  useMapBoxSelect({
    mapRef,
    previewRendererRef,
    boxSelectHandler,
    enabled: boxSelectEnabled,
    sticky: boxSelectSticky,
  });

  return <div ref={element} id={mapId} className="h-full w-full" aria-label="机场工作台地图" />;
});
