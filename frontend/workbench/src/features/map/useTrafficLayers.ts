import type { MapFlightEntry, MapRouteEntry } from '@/api/types';
import { extractFlightObservationCoords } from '@/domain/edgeGeometryIndex';
import { FLIGHT_COLORS as colors, ROUTE_COLORS as routeColors, ROUTE_STATUS_LABELS as routeStatusLabels } from '@/domain/palette';
import type { RouteComparisonTrajectory } from '@/state/routes/useRouteInspectionStore';
import type { LeafletMouseEvent } from 'leaflet';
import L from 'leaflet';
import type { RefObject } from 'react';
import { useEffect, useMemo, useRef } from 'react';
import { escapeHtml } from './mapFormatting';
import {
  addStyledPathOverlay,
  applySpreadOffset,
  buildEdgeOccupants,
  computeMaxEdgeOccupancy,
  computeSpreadSignature,
} from './pathOverlay';

type LayerCache<T> = Map<string, { entry: T; spreadSig: string; layer: L.LayerGroup; haloLayer: L.LayerGroup }>;

interface TrafficLayerOptions {
  flights: Map<string, MapFlightEntry>;
  routes: Map<string, MapRouteEntry>;
  comparisonTrajectories: Map<string, RouteComparisonTrajectory>;
  spreadRoutes: boolean;
  mapZoom: number;
  useWebGLFlights?: boolean;
  useWebGLRoutes?: boolean;
  flightHaloGroup: RefObject<L.LayerGroup | null>;
  flightGroup: RefObject<L.LayerGroup | null>;
  comparisonGroup: RefObject<L.LayerGroup | null>;
  routeHaloGroup: RefObject<L.LayerGroup | null>;
  routeGroup: RefObject<L.LayerGroup | null>;
  flightClickHandler: RefObject<((key: string) => void) | undefined>;
  routeClickHandler: RefObject<((key: string) => void) | undefined>;
}

/** Incrementally update only changed flight/route/comparison layers; keep Leaflet caches local. */
export function useTrafficLayers({
  flights,
  routes,
  comparisonTrajectories,
  spreadRoutes,
  mapZoom,
  useWebGLFlights = false,
  useWebGLRoutes = false,
  flightHaloGroup,
  flightGroup,
  comparisonGroup,
  routeHaloGroup,
  routeGroup,
  flightClickHandler,
  routeClickHandler,
}: TrafficLayerOptions) {
  const flightLayersRef = useRef<LayerCache<MapFlightEntry>>(new Map());
  const routeLayersRef = useRef<LayerCache<MapRouteEntry>>(new Map());
  const comparisonLayersRef = useRef<Map<string, { entry: RouteComparisonTrajectory; layer: L.LayerGroup }>>(new Map());
  useEffect(() => {
    const flightsCache = flightLayersRef.current;
    const routesCache = routeLayersRef.current;
    const comparisonsCache = comparisonLayersRef.current;
    return () => {
      flightsCache.clear();
      routesCache.clear();
      comparisonsCache.clear();
    };
  }, []);

  const flightEdgeOccupants = useMemo(
    () =>
      spreadRoutes && !useWebGLFlights
        ? buildEdgeOccupants(
            [...flights.entries()]
              .filter(([, entry]) => entry.pathVisible && Boolean(entry.geometry.path))
              .sort((a, b) => a[1].slot - b[1].slot)
              .map(([id, entry]) => ({ id, path: entry.geometry.path! })),
          )
        : new Map<string, string[]>(),
    [flights, spreadRoutes, useWebGLFlights],
  );

  const routeEdgeOccupants = useMemo(
    () =>
      spreadRoutes && !useWebGLRoutes
        ? buildEdgeOccupants(
            [...routes.entries()]
              .filter(([, entry]) => entry.visible)
              .sort((a, b) => a[1].slot - b[1].slot)
              .map(([id, entry]) => ({ id, path: entry.geometry.path })),
          )
        : new Map<string, string[]>(),
    [routes, spreadRoutes, useWebGLRoutes],
  );

  useEffect(() => {
    const group = flightGroup.current;
    const haloGroup = flightHaloGroup.current;
    if (!group || !haloGroup) return;
    const rendered = flightLayersRef.current;

    if (useWebGLFlights) {
      if (rendered.size > 0) {
        group.clearLayers();
        haloGroup.clearLayers();
        rendered.clear();
      }
      return;
    }

    for (const [key, record] of rendered.entries()) {
      if (!flights.has(key)) {
        group.removeLayer(record.layer);
        haloGroup.removeLayer(record.haloLayer);
        rendered.delete(key);
      }
    }

    for (const [key, entry] of flights.entries()) {
      const spreadSig = entry.pathVisible
        ? computeSpreadSignature(key, entry.geometry.path, flightEdgeOccupants, spreadRoutes, mapZoom)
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
      if (existing) {
        group.removeLayer(existing.layer);
        haloGroup.removeLayer(existing.haloLayer);
      }

      const subGroup = L.layerGroup();
      const subHaloGroup = L.layerGroup();
      const color = colors[entry.slot % colors.length];
      const geometry = entry.geometry;
      const interactiveLayers: Array<L.GeoJSON> = [];
      const handleFlightClick = (event: LeafletMouseEvent) => {
        L.DomEvent.stopPropagation(event);
        interactiveLayers.forEach(layer => layer.bringToFront());
        flightClickHandler.current?.(key);
      };
      if (entry.pathVisible && geometry.path) {
        const displayPath = applySpreadOffset(geometry.path, key, flightEdgeOccupants, spreadRoutes, mapZoom);
        const dense = spreadRoutes && computeMaxEdgeOccupancy(geometry.path, flightEdgeOccupants) >= 5;
        interactiveLayers.push(
          ...addStyledPathOverlay(
            displayPath,
            {
              color,
              weight: dense ? 3.5 : 4.8,
              haloWeight: dense ? 6 : 8,
              haloGroup: subHaloGroup,
              onClick: handleFlightClick,
            },
            subGroup,
          ),
        );
      }
      if (entry.trajectoryVisible) {
        const trajLayer = L.geoJSON(geometry.flight as never, {
          style: { color, weight: 3, dashArray: '7 6', opacity: 0.9 },
          pointToLayer: (_f, ll) => L.circleMarker(ll, { radius: 4, color, fillColor: '#fff', weight: 2, fillOpacity: 1 }),
          onEachFeature: (_feature, layer) => {
            layer.on('click', handleFlightClick);
          },
        }).addTo(subGroup);
        interactiveLayers.push(trajLayer);

        // Compact batch flight geometries omit per-observation Point features to stay lightweight
        // for large WebGL batches; reconstruct the observation dots when Leaflet renders detailed views.
        let pointFeatureCount = 0;
        for (const feature of geometry.flight.features) {
          if (feature.geometry.type === 'Point') pointFeatureCount += 1;
        }
        if (pointFeatureCount <= 1) {
          const obsCoords = extractFlightObservationCoords(geometry.flight);
          const startIndex = pointFeatureCount === 1 ? 1 : 0;
          for (let i = startIndex; i < obsCoords.length; i += 1) {
            const [lng, lat] = obsCoords[i];
            const dot = L.circleMarker([lat, lng], {
              radius: 4,
              color,
              fillColor: '#fff',
              weight: 2,
              fillOpacity: 1,
            });
            dot.on('click', handleFlightClick);
            dot.addTo(subGroup);
          }
        }
      }
      const point = geometry.flight.features.find(feature => feature.geometry.type === 'Point');
      if (entry.trajectoryVisible && point?.geometry.type === 'Point') {
        const marker = L.marker([point.geometry.coordinates[1], point.geometry.coordinates[0]], {
          pane: 'flightMarkersPane',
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
      subHaloGroup.addTo(haloGroup);
      subGroup.addTo(group);
      rendered.set(key, { entry, spreadSig, layer: subGroup, haloLayer: subHaloGroup });
    }
  }, [flights, flightEdgeOccupants, spreadRoutes, mapZoom, useWebGLFlights, flightHaloGroup, flightGroup, flightClickHandler]);

  useEffect(() => {
    const group = routeGroup.current;
    const haloGroup = routeHaloGroup.current;
    if (!group || !haloGroup) return;
    const rendered = routeLayersRef.current;

    if (useWebGLRoutes) {
      if (rendered.size > 0) {
        group.clearLayers();
        haloGroup.clearLayers();
        rendered.clear();
      }
      return;
    }

    for (const [routeId, record] of rendered.entries()) {
      if (!routes.has(routeId)) {
        group.removeLayer(record.layer);
        haloGroup.removeLayer(record.haloLayer);
        rendered.delete(routeId);
      }
    }

    for (const [routeId, entry] of routes.entries()) {
      const spreadSig = entry.visible
        ? computeSpreadSignature(routeId, entry.geometry.path, routeEdgeOccupants, spreadRoutes, mapZoom)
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
      if (existing) {
        group.removeLayer(existing.layer);
        haloGroup.removeLayer(existing.haloLayer);
      }

      const subGroup = L.layerGroup();
      const subHaloGroup = L.layerGroup();
      if (entry.visible) {
        const color = routeColors[entry.slot % routeColors.length];
        const route = entry.geometry.route;
        const rejected = route.status === 'rejected';
        const verified = route.status === 'verified' || route.status === 'manual';
        const dense = spreadRoutes && computeMaxEdgeOccupancy(entry.geometry.path, routeEdgeOccupants) >= 5;
        const displayPath = applySpreadOffset(entry.geometry.path, routeId, routeEdgeOccupants, spreadRoutes, mapZoom);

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
              weight: dense ? (rejected ? 2.6 : 3.2) : verified ? 5.2 : rejected ? 3.5 : 4.4,
              opacity: rejected ? 0.65 : 0.95,
              dashArray: rejected ? '8 6' : undefined,
              haloWeight: dense ? 5.6 : verified ? 8.5 : 7.2,
              haloOpacity: rejected ? 0.5 : 0.88,
              haloGroup: subHaloGroup,
              tooltip,
              onClick: handleRouteClick,
            },
            subGroup,
          ),
        );
      }
      subHaloGroup.addTo(haloGroup);
      subGroup.addTo(group);
      rendered.set(routeId, { entry, spreadSig, layer: subGroup, haloLayer: subHaloGroup });
    }
  }, [routes, routeEdgeOccupants, spreadRoutes, mapZoom, useWebGLRoutes, routeHaloGroup, routeGroup, routeClickHandler]);

  useEffect(() => {
    const group = comparisonGroup.current;
    if (!group) return;
    const rendered = comparisonLayersRef.current;

    for (const [key, record] of rendered.entries()) {
      if (!comparisonTrajectories.has(key)) {
        group.removeLayer(record.layer);
        rendered.delete(key);
      }
    }

    for (const [key, entry] of comparisonTrajectories.entries()) {
      const existing = rendered.get(key);
      if (
        existing &&
        existing.entry.geometry === entry.geometry &&
        existing.entry.slot === entry.slot &&
        existing.entry.label === entry.label
      ) {
        continue;
      }
      if (existing) group.removeLayer(existing.layer);

      const subGroup = L.layerGroup();
      const color = colors[entry.slot % colors.length];
      const trajLayer = L.geoJSON(entry.geometry.flight as never, {
        style: { color, weight: 2.5, dashArray: '6 5', opacity: 0.78 },
        pointToLayer: (_f, ll) =>
          L.circleMarker(ll, { radius: 3.5, color, fillColor: '#fff', weight: 1.5, fillOpacity: 0.95 }),
      });
      trajLayer.bindTooltip(`比对轨迹 · ${escapeHtml(entry.label)}`, { sticky: true, direction: 'top', offset: [0, -8] });
      trajLayer.addTo(subGroup);

      const point = entry.geometry.flight.features.find(feature => feature.geometry.type === 'Point');
      if (point?.geometry.type === 'Point') {
        const marker = L.marker([point.geometry.coordinates[1], point.geometry.coordinates[0]], {
          interactive: false,
          icon: L.divIcon({
            className: 'flight-map-label',
            html: `<b style="background:${color};opacity:0.9">${entry.slot + 1}</b>`,
            iconSize: [18, 18],
            iconAnchor: [9, 9],
          }),
        });
        marker.addTo(subGroup);
      }

      subGroup.addTo(group);
      rendered.set(key, { entry, layer: subGroup });
    }
  }, [comparisonTrajectories, comparisonGroup]);
}
