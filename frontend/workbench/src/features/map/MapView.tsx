import { useMapLabelStyle } from './useMapLabelStyle';
import type { Layer, PickingInfo } from '@deck.gl/core';
import { Deck, MapView as DeckMapView } from '@deck.gl/core';
import type { MapRouteEntry } from '@/api/types';
import { useMapCameraStore } from '@/state/map/useMapCameraStore';
import type { RouteComparisonTrajectory } from '@/api/types';
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  clampDeckZoom,
  createEmptyBounds,
  createViewport,
  DEFAULT_CAMERA,
  extendBoundsWithGeometry,
  fitBoundsToCamera,
  isValidBounds,
  type DeckPickItem,
  type GeoBounds2D,
  type MapCameraState,
} from './deckViewport';
import { findOverlappingSourceEdges } from './sourceEdgeLayer';
import type { MapPreviewLine, MapViewProps } from './types';
import { useDeckTrafficLayers } from './useDeckTrafficLayer';
import { useGraphDeckLayers } from './useGraphDeckLayers';
import { useMapBoxSelect } from './useMapBoxSelect';
import { useMapFocus } from './useMapFocus';
import { useMapPreviewLayers } from './useMapPreviewLayers';
import { useStandLabelRenderer } from './useStandLabelLayer';
import { useObservationLabelRenderer } from './useObservationLabelRenderer';

const EMPTY_ROUTES: Map<string, MapRouteEntry> = new Map();
const EMPTY_COMPARISONS: Map<string, RouteComparisonTrajectory> = new Map();
const EMPTY_PREVIEWS: MapPreviewLine[] = [];

export const MapView = memo(function MapView(props: MapViewProps) {
  const {
    state, flights, routes = EMPTY_ROUTES, comparisonTrajectories = EMPTY_COMPARISONS,
    baseLayer = 'none', showTaxiways = true, showRunways = true, showRunwayInterfaces = false,
    showSourceEdges = false, sourceEdges = null, sourceEdgesInteractive = false, selectedSourceEdgeId = null,
    showParking = true, showStandLabels = false, showIntermediateNodes = false, spreadRoutes = true, colorByCluster = false,
    zoomLocked = false, boxSelectEnabled = false, boxSelectSticky = false, mapId = 'map',
    selected = [], highlightOverlays = EMPTY_PREVIEWS, suppressIncidentHighlight = false,
    drawPoints = [], previewOverlays = EMPTY_PREVIEWS, focusFlightRequest, focusRouteRequest,
    routeFocusScope, flightFocusScope, routeFocusEnabled, flightFocusEnabled, flightFocusEntries, routeFocusEntries,
    focusFeatureRequest, fitMapVersion = 0, fitRoutesVersion = 0,
    onObservationClick, onFeature, onSourceEdgeClick, onMapClick, onBoxSelect, onFlightClick, onRouteClick, onComparisonFlightClick,
  } = props;

  const containerRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const labelCanvasRef = useRef<HTMLCanvasElement>(null);
  const tooltipRef = useRef<HTMLDivElement>(null);
  const deckRef = useRef<Deck<DeckMapView> | null>(null);
  const restoredCamera = useRef(useMapCameraStore.getState().camera);
  const cameraRef = useRef<MapCameraState>(restoredCamera.current ?? { ...DEFAULT_CAMERA });
  const sizeRef = useRef<{ width: number; height: number }>({ width: 0, height: 0 });
  const [viewportSize, setViewportSize] = useState({ width: 0, height: 0 });
  const initialBoundsRef = useRef<GeoBounds2D | null>(null);
  const fittedRef = useRef(Boolean(restoredCamera.current));
  const layersRef = useRef<Layer[]>([]);
  const boxSelectDraggingRef = useRef(false);

  const [deckZoom, setDeckZoom] = useState(cameraRef.current.zoom);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [hoveredTraffic, setHoveredTraffic] = useState<{ kind: 'route' | 'flight'; key: string } | null>(null);
  const [clickedTraffic, setClickedTraffic] = useState<{ kind: 'route' | 'flight'; key: string } | null>(null);
  const [boxSelectDragging, setBoxSelectDragging] = useState(false);

  const flightsRef = useRef(flights);
  const routesRef = useRef(routes);
  const sourceEdgesRef = useRef(sourceEdges);
  const zoomLockedRef = useRef(zoomLocked);
  const boxSelectStickyRef = useRef(boxSelectEnabled && boxSelectSticky);
  const observationClickHandler = useRef(onObservationClick);
  observationClickHandler.current = onObservationClick;
  const featureHandler = useRef(onFeature);
  const sourceEdgeClickHandler = useRef(onSourceEdgeClick);
  const mapClickHandler = useRef(onMapClick);
  const boxSelectHandler = useRef(onBoxSelect);
  const comparisonClickHandler = useRef(onComparisonFlightClick);
  comparisonClickHandler.current = onComparisonFlightClick;
  const flightClickHandler = useRef(onFlightClick);
  const routeClickHandler = useRef(onRouteClick);
  flightsRef.current = flights;
  routesRef.current = routes;
  sourceEdgesRef.current = sourceEdges;
  zoomLockedRef.current = zoomLocked;
  boxSelectStickyRef.current = boxSelectEnabled && boxSelectSticky;
  featureHandler.current = onFeature;
  sourceEdgeClickHandler.current = onSourceEdgeClick;
  mapClickHandler.current = onMapClick;
  boxSelectHandler.current = onBoxSelect;
  flightClickHandler.current = onFlightClick;
  routeClickHandler.current = onRouteClick;

  const observation = useMemo(() => props.observation ?? {
    flights, layers: [], points: [], selectedId: null, showNumbers: false, numberCount: 0,
  }, [props.observation, flights]);
  const renderObservationLabels = useObservationLabelRenderer(observation.points, observation.selectedId, hoveredId, observation.showNumbers);
  const renderStandLabels = useStandLabelRenderer({
    state,
    visible: showParking && showStandLabels,
    annotations: renderObservationLabels,
  });

  const mapLabelStyle = useMapLabelStyle();
  const drawStandLabels = useCallback(() => {
    const { width, height } = sizeRef.current;
    const viewport = width > 0 && height > 0 ? createViewport(cameraRef.current, width, height) : null;
    renderStandLabels(labelCanvasRef.current, viewport, width, height);
  }, [renderStandLabels]);

  const syncDeckCamera = useCallback((next: MapCameraState) => {
    cameraRef.current = next;
    useMapCameraStore.setState({ camera: next });
    const container = containerRef.current;
    if (container) {
      container.dataset.zoom = next.zoom.toFixed(2);
      container.dataset.camera = JSON.stringify(next);
    }
    const quantized = Math.round(next.zoom * 2) / 2;
    setDeckZoom(current => (current === quantized ? current : quantized));
    const deck = deckRef.current;
    if (deck) {
      deck.setProps({ viewState: next });
    }
  }, []);

  const updateCamera = useCallback(
    (updater: (current: MapCameraState) => MapCameraState) => {
      syncDeckCamera(updater(cameraRef.current));
    },
    [syncDeckCamera],
  );

  const getViewportSize = useCallback(() => {
    const el = containerRef.current;
    if (el && el.clientWidth > 0 && el.clientHeight > 0) {
      sizeRef.current = { width: el.clientWidth, height: el.clientHeight };
    }
    return sizeRef.current;
  }, []);

  const getViewport = useCallback(() => {
    const { width, height } = getViewportSize();
    if (width <= 0 || height <= 0) return null;
    return createViewport(cameraRef.current, width, height);
  }, [getViewportSize]);

  const controllerConfig = useMemo(
    () => ({
      dragPan: !boxSelectDragging && !(boxSelectEnabled && boxSelectSticky),
      dragRotate: false,
      touchRotate: false,
      doubleClickZoom: true,
      scrollZoom: { speed: 0.01, smooth: false },
      keyboard: true,
    }),
    [boxSelectDragging, boxSelectEnabled, boxSelectSticky],
  );

  const handleBoxSelectDragging = useCallback((dragging: boolean) => {
    boxSelectDraggingRef.current = dragging;
    setBoxSelectDragging(dragging);
  }, []);

  const hideTooltip = useCallback(() => {
    const tip = tooltipRef.current;
    if (tip) tip.style.display = 'none';
    setHoveredId(null);
    setHoveredTraffic(null);
  }, []);

  const handleDeckHover = useCallback((info: PickingInfo) => {
    const item = info.object as DeckPickItem | undefined;
    const tip = tooltipRef.current;
    const container = containerRef.current;
    if (container && !boxSelectStickyRef.current) {
      container.style.cursor = item ? 'pointer' : '';
    }
    const nextHoverId = item?.hoverId ?? null;
    setHoveredId(current => (current === nextHoverId ? current : nextHoverId));
    if (item?.kind === 'flight' || item?.kind === 'route') {
      setHoveredTraffic(current =>
        current && current.kind === item.kind && current.key === item.key
          ? current
          : { kind: item.kind, key: item.key },
      );
    } else {
      setHoveredTraffic(current => (current === null ? null : null));
    }
    if (tip) {
      if (item?.tooltip) {
        tip.innerHTML = item.tooltip;
        tip.style.left = `${info.x}px`;
        tip.style.top = `${info.y}px`;
        tip.style.display = 'block';
      } else {
        tip.style.display = 'none';
      }
    }
  }, []);

  const handleDeckClick = useCallback(
    (info: PickingInfo) => {
      const item = info.object as DeckPickItem | undefined;
      const coord = info.coordinate as [number, number] | undefined;
      if (item?.kind === 'observation') {
        observationClickHandler.current?.(item.observationId);
        return;
      }
      if (item?.kind === 'graph-feature') {
        featureHandler.current(item.feature, coord);
        return;
      }
      if (item?.kind === 'source-edge') {
        const viewport = getViewport();
        const features = sourceEdgesRef.current?.features ?? [];
        const matches =
          viewport && features.length
            ? findOverlappingSourceEdges(viewport, features, [info.x, info.y])
            : [item.feature];
        sourceEdgeClickHandler.current?.(matches.length ? matches : [item.feature], coord ?? [0, 0]);
        return;
      }
      if (item?.kind === 'flight' && item.comparison) {
        comparisonClickHandler.current?.(item.key);
        return;
      }
      if (item?.kind === 'flight') {
        setClickedTraffic({ kind: 'flight', key: item.key });
        flightClickHandler.current?.(item.key);
        return;
      }
      if (item?.kind === 'route') {
        setClickedTraffic({ kind: 'route', key: item.key });
        routeClickHandler.current?.(item.key);
        return;
      }
      setClickedTraffic(null);
      if (coord && Number.isFinite(coord[0]) && Number.isFinite(coord[1])) {
        mapClickHandler.current?.(coord[0], coord[1]);
      }
    },
    [getViewport],
  );

  // Initialize single deck.gl WebGL instance and synchronous ResizeObserver.
  useEffect(() => {
    const container = containerRef.current;
    const canvas = canvasRef.current;
    if (!container || !canvas) return;

    const initialW = Math.max(1, container.clientWidth);
    const initialH = Math.max(1, container.clientHeight);
    sizeRef.current = { width: container.clientWidth, height: container.clientHeight };
    container.dataset.zoom = cameraRef.current.zoom.toFixed(2);
    container.dataset.camera = JSON.stringify(cameraRef.current);

    const deck = new Deck({
      canvas,
      width: initialW,
      height: initialH,
      views: new DeckMapView({ repeat: false }),
      viewState: cameraRef.current,
      controller: {
        dragPan: true,
        dragRotate: false,
        touchRotate: false,
        doubleClickZoom: true,
        scrollZoom: { speed: 0.01, smooth: false },
        keyboard: true,
      },
      useDevicePixels: true,
      pickingRadius: 6,
      layers: layersRef.current,
      onViewStateChange: ({ viewState }) => {
        const vs = viewState as Partial<MapCameraState>;
        const next: MapCameraState = {
          ...cameraRef.current,
          longitude: typeof vs.longitude === 'number' ? vs.longitude : cameraRef.current.longitude,
          latitude: typeof vs.latitude === 'number' ? vs.latitude : cameraRef.current.latitude,
          zoom: clampDeckZoom(typeof vs.zoom === 'number' ? vs.zoom : cameraRef.current.zoom),
          pitch: 0,
          bearing: 0,
        };
        syncDeckCamera(next);
      },
      onHover: handleDeckHover,
      onClick: handleDeckClick,
      onAfterRender: drawStandLabels,
    });
    deckRef.current = deck;

    const applySize = (width: number, height: number) => {
      sizeRef.current = { width, height };
      setViewportSize(current => current.width === width && current.height === height ? current : { width, height });
      if (width <= 0 || height <= 0) return;
      if (!fittedRef.current && isValidBounds(initialBoundsRef.current)) {
        const fitted = fitBoundsToCamera(initialBoundsRef.current, width, height, { padding: 24 });
        syncDeckCamera(fitted);
        fittedRef.current = true;
      }
      deck.setProps({
        width,
        height,
        viewState: cameraRef.current,
      });
      deck.redraw('resize');
    };

    const resizeObserver = new ResizeObserver(entries => {
      const entry = entries[0];
      const width = Math.round(entry?.contentRect.width ?? container.clientWidth);
      const height = Math.round(entry?.contentRect.height ?? container.clientHeight);
      applySize(width, height);
    });
    resizeObserver.observe(container);
    container.addEventListener('mouseleave', hideTooltip);

    return () => {
      resizeObserver.disconnect();
      container.removeEventListener('mouseleave', hideTooltip);
      deck.finalize();
      deckRef.current = null;
      fittedRef.current = false;
    };
  }, [drawStandLabels, handleDeckClick, handleDeckHover, hideTooltip, syncDeckCamera]);

  // Update controller options when box-select mode changes.
  useEffect(() => {
    deckRef.current?.setProps({ controller: controllerConfig });
  }, [controllerConfig]);

  // Compute initial airport bounds from graph state and fit once when visible.
  useEffect(() => {
    const bounds = createEmptyBounds();
    for (const edge of state.edges.features) {
      extendBoundsWithGeometry(bounds, edge.geometry);
    }
    for (const node of state.nodes.features) {
      extendBoundsWithGeometry(bounds, node.geometry);
    }
    initialBoundsRef.current = isValidBounds(bounds) ? bounds : null;
    if (!fittedRef.current && initialBoundsRef.current) {
      const { width, height } = getViewportSize();
      if (width > 0 && height > 0) {
        const fitted = fitBoundsToCamera(initialBoundsRef.current, width, height, { padding: 24 });
        syncDeckCamera(fitted);
        fittedRef.current = true;
      }
    }
  }, [state, getViewportSize, syncDeckCamera]);

  const hasOverlay = flights.size > 0 || routes.size > 0 || comparisonTrajectories.size > 0;

  const graphLayers = useGraphDeckLayers({
    state,
    baseLayer,
    showTaxiways,
    showRunways,
    showRunwayInterfaces,
    showSourceEdges,
    sourceEdges,
    sourceEdgesInteractive,
    selectedSourceEdgeId,
    showParking,
    showIntermediateNodes,
    colorByCluster,
    hasOverlay,
    hoveredId,
  });

  useEffect(() => {
    drawStandLabels();
  }, [mapLabelStyle, drawStandLabels, state, showParking, showStandLabels, observation.points, observation.selectedId, observation.showNumbers, hoveredId]);

  useEffect(() => {
    setClickedTraffic(current => {
      if (!current) return null;
      if (current.kind === 'flight' && !flights.has(current.key)) return null;
      if (current.kind === 'route' && !routes.has(current.key)) return null;
      return current;
    });
  }, [flights, routes]);

  const railHoveredTarget = props.railHoveredTarget ?? null;
  const traffic = useDeckTrafficLayers({
    flights: observation.flights,
    routes,
    comparisonTrajectories,
    spreadRoutes,
    deckZoom,
    hoveredTarget: hoveredTraffic ?? railHoveredTarget,
    clickedTarget: clickedTraffic,
    selectedComparisonKey: props.selectedComparisonKey ?? null,
  });

  const previewLayers = useMapPreviewLayers({
    selected,
    highlightOverlays,
    suppressIncidentHighlight,
    drawPoints,
    previewOverlays,
    state,
  });

  const allLayers = useMemo<Layer[]>(() => {
    return [
      ...graphLayers.baseLayers,
      ...graphLayers.lowerSourceLayers,
      ...graphLayers.edgeLayers,
      ...graphLayers.upperSourceLayers,
      ...graphLayers.nodeLayers,
      ...traffic.layers,
      ...previewLayers,
      ...observation.layers,
    ];
  }, [graphLayers, traffic.layers, previewLayers, observation.layers]);

  useEffect(() => {
    layersRef.current = allLayers;
    deckRef.current?.setProps({ layers: allLayers });
  }, [allLayers]);

  useMapFocus({
    history: useMapCameraStore.getState().focusHistory, viewportSize,
    routeFocusScope, flightFocusScope, routeFocusEnabled, flightFocusEnabled, flightFocusEntries, routeFocusEntries,
    routesRef,
    flightsRef,
    zoomLockedRef,
    getViewportSize,
    updateCamera,
    focusRouteRequest,
    fitRoutesVersion,
    focusFlightRequest,
    fitMapVersion,
    focusFeatureRequest,
  });

  useMapBoxSelect({
    containerRef,
    getViewport,
    boxSelectHandler,
    enabled: boxSelectEnabled,
    sticky: boxSelectSticky,
    onDraggingChange: handleBoxSelectDragging,
  });

  return (
    <div
      ref={containerRef}
      tabIndex={0}
      data-shortcut-context="map"
      onPointerDown={event => {
        if (!(event.target as HTMLElement).closest('button,input,select,textarea')) event.currentTarget.focus({ preventScroll: true });
      }}
      id={mapId}
      className="map-canvas-container relative h-full w-full overflow-hidden select-none"
      aria-label="机场工作台地图"
      data-map-engine="deckgl"
      data-selected-observation={observation.selectedId ?? undefined}
      data-observation-numbers={observation.showNumbers}
      data-observation-number-count={observation.numberCount}
      data-bulk-flights={traffic.isBulkFlights ? 'true' : 'false'}
      data-bulk-routes={traffic.isBulkRoutes ? 'true' : 'false'}
      data-origin-badges={String(traffic.originBadgeCount)}
    >
      <canvas ref={canvasRef} className="block" />
      <canvas ref={labelCanvasRef} className="pointer-events-none absolute top-0 left-0 block" />
      <div ref={tooltipRef} className="map-tooltip" />
    </div>
  );
});
