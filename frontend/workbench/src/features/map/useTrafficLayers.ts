import type { MapFlightEntry, MapRouteEntry } from '@/api/types';
import { FLIGHT_COLORS as colors, ROUTE_COLORS as routeColors, ROUTE_STATUS_LABELS as routeStatusLabels } from '@/domain/palette';
import type { LeafletMouseEvent } from 'leaflet';
import L from 'leaflet';
import type { RefObject } from 'react';
import { useEffect, useRef } from 'react';
import { escapeHtml } from './mapFormatting';
import { addStyledPathOverlay, applySpreadOffset, buildEdgeOccupants, computeSpreadSignature } from './pathOverlay';

type LayerCache<T> = Map<string, { entry: T; spreadSig: string; layer: L.LayerGroup }>;
interface TrafficLayerOptions {
  flights: Map<string, MapFlightEntry>;
  routes: Map<string, MapRouteEntry>;
  spreadRoutes: boolean;
  flightGroup: RefObject<L.LayerGroup | null>;
  routeGroup: RefObject<L.LayerGroup | null>;
  flightClickHandler: RefObject<((key: string) => void) | undefined>;
  routeClickHandler: RefObject<((key: string) => void) | undefined>;
}

/** Incrementally update only changed flight/route layers; keep Leaflet caches local. */
export function useTrafficLayers({ flights, routes, spreadRoutes, flightGroup, routeGroup, flightClickHandler, routeClickHandler }: TrafficLayerOptions) {
  const flightLayersRef = useRef<LayerCache<MapFlightEntry>>(new Map());
  const routeLayersRef = useRef<LayerCache<MapRouteEntry>>(new Map());
  useEffect(() => {
    const flights = flightLayersRef.current;
    const routes = routeLayersRef.current;
    return () => { flights.clear(); routes.clear(); };
  }, []);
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
  }, [flights, spreadRoutes, flightGroup, flightClickHandler]);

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
  }, [routes, spreadRoutes, routeGroup, routeClickHandler]);

}
