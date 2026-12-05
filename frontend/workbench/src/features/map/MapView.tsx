import type { RouteComparisonTrajectory } from '@/state/routes/useRouteInspectionStore';
import type { Map as LeafletMap, LeafletMouseEvent } from 'leaflet';
import L from 'leaflet';
import { memo, useEffect, useMemo, useRef, useState } from 'react';
import type { MapRouteEntry, SelectedFeature, SourceEdgeFeature } from '../../api/types';
import { DeckLeafletOverlay } from './deckOverlay';
import {
  formatGraphFeatureTooltip,
  partitionAirportGraph,
  resolveEdgeColor,
  resolveEdgeWeight,
  resolveParkingColor,
} from './graphLayers';
import { fitGeoJsonEntries } from './pathOverlay';
import { findOverlappingSourceEdges, sourceEdgeStyle, sourceEdgeTooltip } from './sourceEdgeLayer';
import type { MapPreviewLine, MapViewProps } from './types';
import { useDeckTrafficLayer, WEBGL_TRAFFIC_THRESHOLD } from './useDeckTrafficLayer';
import { useMapBoxSelect } from './useMapBoxSelect';
import { useMapPreviewLayers } from './useMapPreviewLayers';
import { useTrafficLayers } from './useTrafficLayers';

const EMPTY_ROUTES: Map<string, MapRouteEntry> = new Map();
const EMPTY_COMPARISONS: Map<string, RouteComparisonTrajectory> = new Map();
const EMPTY_PREVIEWS: MapPreviewLine[] = [];

export const MapView = memo(function MapView(props: MapViewProps) {
  const {
    state, flights, routes = EMPTY_ROUTES, comparisonTrajectories = EMPTY_COMPARISONS,
    baseLayer = 'none', showTaxiways = true, showRunways = true, showRunwayInterfaces = false,
    showSourceEdges = false, sourceEdges = null, sourceEdgesInteractive = false, selectedSourceEdgeId = null,
    showParking = true, showIntermediateNodes = false, spreadRoutes = true, colorByCluster = false,
    zoomLocked = false, boxSelectEnabled = false, boxSelectSticky = false, mapId = 'map',
    selected = [], highlightOverlays = EMPTY_PREVIEWS, suppressIncidentHighlight = false,
    drawPoints = [], previewOverlays = EMPTY_PREVIEWS, focusFlightRequest, focusRouteRequest,
    focusFeatureRequest, fitMapVersion = 0, fitRoutesVersion = 0, observationLocation,
    onFeature, onSourceEdgeClick, onMapClick, onBoxSelect, onFlightClick, onRouteClick,
  } = props;
  const element = useRef<HTMLDivElement>(null);
  const mapRef = useRef<LeafletMap | null>(null);
  const deckOverlayRef = useRef<DeckLeafletOverlay | null>(null);
  const sourceEdgesRendererRef = useRef<L.Renderer | null>(null);
  const nodesRendererRef = useRef<L.Renderer | null>(null);
  const previewRendererRef = useRef<L.Renderer | null>(null);
  const initialBoundsRef = useRef<L.LatLngBounds | null>(null);
  const taxiwaysGroup = useRef<L.LayerGroup | null>(null);
  const runwaysGroup = useRef<L.LayerGroup | null>(null);
  const runwayInterfacesGroup = useRef<L.LayerGroup | null>(null);
  const sourceEdgesGroup = useRef<L.LayerGroup | null>(null);
  const sourceEdgesLayerRef = useRef<L.GeoJSON | null>(null);
  const parkingGroup = useRef<L.LayerGroup | null>(null);
  const intermediateNodesGroup = useRef<L.LayerGroup | null>(null);
  const taxiwaysLayerRef = useRef<L.GeoJSON | null>(null);
  const runwaysLayerRef = useRef<L.GeoJSON | null>(null);
  const parkingLayerRef = useRef<L.GeoJSON | null>(null);
  const parkingEndpointMarkersRef = useRef<Array<{ marker: L.CircleMarker; clusterId: number | null }>>([]);
  const flightHaloGroup = useRef<L.LayerGroup | null>(null);
  const flightGroup = useRef<L.LayerGroup | null>(null);
  const comparisonGroup = useRef<L.LayerGroup | null>(null);
  const routeHaloGroup = useRef<L.LayerGroup | null>(null);
  const routeGroup = useRef<L.LayerGroup | null>(null);
  const previewGroup = useRef<L.LayerGroup | null>(null);
  const [mapZoom, setMapZoom] = useState(17.5);
  const [deckReady, setDeckReady] = useState(false);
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
  const wantWebGLFlights = useMemo(() => {
    let count = 0;
    for (const entry of flights.values()) {
      if (entry.trajectoryVisible || entry.pathVisible) count += 1;
      if (count > WEBGL_TRAFFIC_THRESHOLD) return true;
    }
    return false;
  }, [flights]);
  const wantWebGLRoutes = useMemo(() => {
    let count = 0;
    for (const entry of routes.values()) {
      if (entry.visible) count += 1;
      if (count > WEBGL_TRAFFIC_THRESHOLD) return true;
    }
    return false;
  }, [routes]);
  const useWebGLFlights = wantWebGLFlights && deckReady;
  const useWebGLRoutes = wantWebGLRoutes && deckReady;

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
      zoomSnap: 0.25,
      zoomDelta: 0.5,
      inertiaDeceleration: 6000,
      inertiaMaxSpeed: 450,
      easeLinearity: 0.1,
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
    const osm = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxNativeZoom: 19,
      maxZoom: 26,
      attribution: '© OpenStreetMap contributors',
    });
    const satellite = L.tileLayer(
      'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
      { maxNativeZoom: 19, maxZoom: 26, attribution: 'Esri, Maxar, Earthstar Geographics' },
    );
    baseLayers.current = { osm, satellite };
    taxiwaysGroup.current = L.layerGroup();
    runwaysGroup.current = L.layerGroup();
    runwayInterfacesGroup.current = L.layerGroup();
    sourceEdgesGroup.current = L.layerGroup();
    parkingGroup.current = L.layerGroup();
    intermediateNodesGroup.current = L.layerGroup();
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
    map.on('click', (event: LeafletMouseEvent) => {
      if (deckOverlayRef.current?.handleMapClick(event)) return;
      mapClickHandler.current(event.latlng.lng, event.latlng.lat);
    });
    deckOverlayRef.current = new DeckLeafletOverlay(map, setDeckReady);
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
      deckOverlayRef.current?.destroy();
      deckOverlayRef.current = null;
      setDeckReady(false);
      map.remove();
      mapRef.current = null;
      sourceEdgesRendererRef.current = null;
      nodesRendererRef.current = null;
      previewRendererRef.current = null;
      initialBoundsRef.current = null;
      fitted.current = false;
      taxiwaysGroup.current = null;
      runwaysGroup.current = null;
      runwayInterfacesGroup.current = null;
      sourceEdgesGroup.current = null;
      sourceEdgesLayerRef.current = null;
      parkingGroup.current = null;
      intermediateNodesGroup.current = null;
      taxiwaysLayerRef.current = null;
      runwaysLayerRef.current = null;
      parkingLayerRef.current = null;
      parkingEndpointMarkersRef.current = [];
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
    const tGroup = taxiwaysGroup.current;
    const rGroup = runwaysGroup.current;
    const riGroup = runwayInterfacesGroup.current;
    const pGroup = parkingGroup.current;
    const nGroup = intermediateNodesGroup.current;
    if (!map || !tGroup || !rGroup || !riGroup || !pGroup || !nGroup) return;
    tGroup.clearLayers();
    rGroup.clearLayers();
    riGroup.clearLayers();
    pGroup.clearLayers();
    nGroup.clearLayers();
    parkingEndpointMarkersRef.current = [];

    const makeEdgeLayer = (features: typeof state.edges.features) => {
      const geo = L.geoJSON({ ...state.edges, features } as never, {
        style: edgeStyle,
        onEachFeature: (feature, layer) => {
          layer.bindTooltip(formatGraphFeatureTooltip(feature), { sticky: true, direction: 'top', offset: [0, -8] });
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

    const partition = partitionAirportGraph(state);
    const taxiwaysLayer = makeEdgeLayer(partition.taxiwayEdges).addTo(tGroup);
    const runwaysLayer = makeEdgeLayer(partition.runwayEdges).addTo(rGroup);
    const parkingLayer = makeEdgeLayer(partition.parkingEdges).addTo(pGroup);
    taxiwaysLayerRef.current = taxiwaysLayer;
    runwaysLayerRef.current = runwaysLayer;
    parkingLayerRef.current = parkingLayer;

    const parkingEndpointMarkers: Array<{ marker: L.CircleMarker; clusterId: number | null }> = [];
    for (const { feature, clusterId } of partition.parkingEndpointNodes) {
      const [lng, lat] = feature.geometry.coordinates;
      const marker = L.circleMarker([lat, lng], {
        pane: 'nodesPane',
        renderer: nodesRendererRef.current ?? undefined,
        radius: 3.6,
        color: '#fff',
        weight: 1,
        fillColor: resolveParkingColor(clusterId, colorByClusterRef.current),
        fillOpacity: hasOverlayRef.current ? 0.45 : 0.9,
      });
      marker.bindTooltip(formatGraphFeatureTooltip(feature as unknown as GeoJSON.Feature), { direction: 'top', offset: [0, -8] });
      marker.on('click', event => {
        L.DomEvent.stopPropagation(event);
        featureHandler.current(feature as SelectedFeature);
      });
      marker.addTo(pGroup);
      parkingEndpointMarkers.push({ marker, clusterId });
    }
    parkingEndpointMarkersRef.current = parkingEndpointMarkers;

    const runwayInterfacesLayer = L.geoJSON(
      { ...state.nodes, features: partition.runwayInterfaceNodes } as never,
      {
        pointToLayer: (_feature, latlng) =>
          L.marker(latlng, {
            pane: 'nodesPane',
            icon: L.divIcon({ className: 'business-node-icon runway-interface', html: 'R', iconSize: [16, 16] }),
          }),
        onEachFeature: (feature, layer) => {
          layer.bindTooltip(formatGraphFeatureTooltip(feature), { direction: 'top', offset: [0, -8] });
          layer.on('click', event => {
            L.DomEvent.stopPropagation(event);
            featureHandler.current(feature as SelectedFeature);
          });
        },
      },
    ).addTo(riGroup);

    const intermediateNodesLayer = L.geoJSON(
      { ...state.nodes, features: partition.intermediateNodes } as never,
      {
        pointToLayer: (feature, latlng) => {
          const p = feature.properties as Record<string, unknown>;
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
          layer.bindTooltip(formatGraphFeatureTooltip(feature), { direction: 'top', offset: [0, -8] });
          layer.on('click', event => {
            L.DomEvent.stopPropagation(event);
            featureHandler.current(feature as SelectedFeature);
          });
        },
      },
    ).addTo(nGroup);

    const bounds = L.featureGroup([
      taxiwaysLayer,
      runwaysLayer,
      parkingLayer,
      runwayInterfacesLayer,
      intermediateNodesLayer,
    ]).getBounds();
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
    sync(taxiwaysGroup.current, showTaxiways);
    sync(runwaysGroup.current, showRunways);
    sync(runwayInterfacesGroup.current, showRunwayInterfaces);
    sync(sourceEdgesGroup.current, showSourceEdges);
    sync(parkingGroup.current, showParking);
    sync(intermediateNodesGroup.current, showIntermediateNodes);
    const pane = map.getPane('sourceEdgesPane');
    if (pane) {
      pane.style.zIndex = sourceEdgesInteractive ? '450' : '390';
      pane.style.pointerEvents = sourceEdgesInteractive ? 'auto' : 'none';
    }
    flightGroup.current?.eachLayer(() => {});
  }, [showTaxiways, showRunways, showRunwayInterfaces, showSourceEdges, sourceEdgesInteractive, showParking, showIntermediateNodes]);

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
    taxiwaysLayerRef.current?.setStyle(edgeStyle);
    runwaysLayerRef.current?.setStyle(edgeStyle);
    parkingLayerRef.current?.setStyle(edgeStyle);
    const fillOpacity = hasOverlay ? 0.45 : 0.9;
    for (const { marker, clusterId } of parkingEndpointMarkersRef.current) {
      marker.setStyle({
        fillColor: resolveParkingColor(clusterId, colorByCluster),
        fillOpacity,
      });
    }
  }, [hasOverlay, colorByCluster]);

  useTrafficLayers({
    flights,
    routes,
    comparisonTrajectories,
    spreadRoutes,
    mapZoom,
    useWebGLFlights,
    useWebGLRoutes,
    flightHaloGroup,
    flightGroup,
    comparisonGroup,
    routeHaloGroup,
    routeGroup,
    flightClickHandler,
    routeClickHandler,
  });

  useDeckTrafficLayer({
    overlayRef: deckOverlayRef,
    flights,
    routes,
    useWebGLFlights: wantWebGLFlights,
    useWebGLRoutes: wantWebGLRoutes,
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
