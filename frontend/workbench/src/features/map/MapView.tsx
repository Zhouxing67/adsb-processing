import type { RouteComparisonTrajectory } from '@/state/routes/useRouteInspectionStore';
import type { Map as LeafletMap, LeafletMouseEvent } from 'leaflet';
import L from 'leaflet';
import { memo, useEffect, useRef, useState } from 'react';
import type { MapRouteEntry, SelectedFeature, SourceEdgeFeature } from '../../api/types';
import { formatEdgeId } from '../../domain/features';
import { AEROWAY_EDGE_COLORS, standClusterColor, UNCLUSTERED_STAND_COLOR } from '../../domain/palette';
import { escapeHtml } from './mapFormatting';
import { fitGeoJsonEntries } from './pathOverlay';
import { findOverlappingSourceEdges, sourceEdgeStyle, sourceEdgeTooltip } from './sourceEdgeLayer';
import type { MapPreviewLine, MapViewProps } from './types';
import { useMapBoxSelect } from './useMapBoxSelect';
import { useMapPreviewLayers } from './useMapPreviewLayers';
import { useTrafficLayers } from './useTrafficLayers';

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
const EMPTY_COMPARISONS: Map<string, RouteComparisonTrajectory> = new Map();
const EMPTY_PREVIEWS: MapPreviewLine[] = [];

export const MapView = memo(function MapView({ state, flights, routes = EMPTY_ROUTES, comparisonTrajectories = EMPTY_COMPARISONS, baseLayer = 'none', showEdges = true, showSourceEdges = false, sourceEdges = null, sourceEdgesInteractive = false, selectedSourceEdgeId = null, showParking = true, showNodes = true, spreadRoutes = true, colorByCluster = false, zoomLocked = false, boxSelectEnabled = false, boxSelectSticky = false, mapId = 'map', selected = [], highlightOverlays = EMPTY_PREVIEWS, suppressIncidentHighlight = false, drawPoints = [], previewOverlays = EMPTY_PREVIEWS, focusFlightRequest, focusRouteRequest, focusFeatureRequest, fitMapVersion = 0, fitRoutesVersion = 0, observationLocation, onFeature, onSourceEdgeClick, onMapClick, onBoxSelect, onFlightClick, onRouteClick }: MapViewProps) {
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
  const flightHaloGroup = useRef<L.LayerGroup | null>(null);
  const flightGroup = useRef<L.LayerGroup | null>(null);
  const comparisonGroup = useRef<L.LayerGroup | null>(null);
  const routeHaloGroup = useRef<L.LayerGroup | null>(null);
  const routeGroup = useRef<L.LayerGroup | null>(null);
  const previewGroup = useRef<L.LayerGroup | null>(null);
  const [mapZoom, setMapZoom] = useState(17.5);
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

  const hasOverlay = flights.size > 0 || routes.size > 0 || comparisonTrajectories.size > 0;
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
    flightHaloGroup.current = L.layerGroup().addTo(map);
    flightGroup.current = L.layerGroup().addTo(map);
    comparisonGroup.current = L.layerGroup().addTo(map);
    routeHaloGroup.current = L.layerGroup().addTo(map);
    routeGroup.current = L.layerGroup().addTo(map);
    previewGroup.current = L.layerGroup().addTo(map);
    map.on('zoomend', () => {
      const quantized = Math.round(map.getZoom() * 2) / 2;
      setMapZoom(current => (current === quantized ? current : quantized));
    });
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
      flightHaloGroup.current = null;
      flightGroup.current = null;
      comparisonGroup.current = null;
      routeHaloGroup.current = null;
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

  useTrafficLayers({
    flights,
    routes,
    comparisonTrajectories,
    spreadRoutes,
    mapZoom,
    flightHaloGroup,
    flightGroup,
    comparisonGroup,
    routeHaloGroup,
    routeGroup,
    flightClickHandler,
    routeClickHandler,
  });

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

  useMapPreviewLayers({ previewGroup, previewRendererRef, selected, highlightOverlays, suppressIncidentHighlight, drawPoints, previewOverlays, observationLocation, state });

  useMapBoxSelect({
    mapRef,
    previewRendererRef,
    boxSelectHandler,
    enabled: boxSelectEnabled,
    sticky: boxSelectSticky,
  });

  return <div ref={element} id={mapId} className="h-full w-full" aria-label="机场工作台地图" />;
});
