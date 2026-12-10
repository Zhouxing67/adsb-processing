import { flightDetailOptions } from '@/api/flightQueries';
import type { MapFlightEntry } from '@/api/types';
import { FLIGHT_COLORS, MAP_SELECTION_COLOR, hexToRgba } from '@/domain/palette';
import { useObservationStore } from '@/state/map/useObservationStore';
import { ScatterplotLayer, TextLayer } from '@deck.gl/layers';
import { useQuery } from '@tanstack/react-query';
import { useMemo } from 'react';
import { escapeHtml } from './mapFormatting';
import { previewObservationOrder } from '@/domain/observations';

import type { ObservationPick } from './deckViewport';

/** Editing points come from the same detail query as the table, including stable identities. */
export function useObservationLayers(flights: Map<string, MapFlightEntry>) {
  const flightKey = useObservationStore(store => store.flightKey);
  const selectedId = useObservationStore(store => store.selectedId);
  const busy = useObservationStore(store => store.busy);
  const targetIndex = useObservationStore(store => store.targetIndex);
  const showNumbers = useObservationStore(store => store.showNumbers);
  const detail = useQuery({ ...flightDetailOptions(flightKey ?? ''), enabled: Boolean(flightKey) });
  const rows = useMemo(() => previewObservationOrder(detail.data?.observations ?? [], selectedId, targetIndex), [detail.data, selectedId, targetIndex]);
  const previewFlights = useMemo(() => {
    const entry = flights.get(flightKey ?? '');
    if (!entry || targetIndex === null) return flights;
    const flight = { type: 'FeatureCollection' as const, features: [{ type: 'Feature' as const, properties: {},
      geometry: { type: 'LineString' as const, coordinates: rows.map((row): [number, number] => [Number(row.longitude), Number(row.latitude)]) } }] };
    return new Map(flights).set(flightKey!, { ...entry, geometry: { ...entry.geometry, flight } });
  }, [flights, flightKey, rows, targetIndex]);
  const color = FLIGHT_COLORS[(flights.get(flightKey ?? '')?.slot ?? 0) % FLIGHT_COLORS.length];
  const layers = useMemo(() => {
    if (!flightKey || !detail.data || !flights.has(flightKey)) return [];
    const points = rows.map((row, index): ObservationPick & { sequence: number } => ({
      sequence: index + 1,
      kind: 'observation', observationId: String(row.observation_id),
      hoverId: `observation:${flightKey}:${row.observation_id}`,
      position: [Number(row.longitude), Number(row.latitude)],
      tooltip: `${index + 1}<br>${escapeHtml(row.timestamp)}`,
    }));
    return [new ScatterplotLayer<ObservationPick>({
      id: 'observation-edit-points', data: points,
      getPosition: point => point.position,
      getRadius: point => point.observationId === selectedId ? 8 : 4,
      getFillColor: [255, 255, 255, 255],
      getLineColor: point => hexToRgba(point.observationId === selectedId ? MAP_SELECTION_COLOR : color, 255),
      getLineWidth: point => point.observationId === selectedId ? 3 : 2,
      radiusUnits: 'pixels', lineWidthUnits: 'pixels', stroked: true,
      pickable: !busy && !detail.isFetching,
      updateTriggers: { getRadius: selectedId, getLineColor: [selectedId, color], getLineWidth: selectedId },
    }), new TextLayer<ObservationPick & { sequence: number }>({
      id: 'observation-edit-numbers', data: showNumbers ? points : points.filter(point => point.observationId === selectedId),
      getPosition: point => point.position, getText: point => String(point.sequence),
      getColor: point => hexToRgba(point.observationId === selectedId ? MAP_SELECTION_COLOR : color, 255),
      getSize: 12, getPixelOffset: [9, -9], getTextAnchor: 'start', getAlignmentBaseline: 'bottom',
      fontFamily: 'monospace', fontWeight: 600, characterSet: 'auto',
      background: true, getBackgroundColor: [255, 255, 255, 230], backgroundPadding: [3, 1],
      pickable: false, updateTriggers: { getColor: [selectedId, color] },
    })];
  }, [flightKey, flights, detail.data, rows, detail.isFetching, selectedId, busy, color, showNumbers]);
  return { layers, selectedId, flights: previewFlights, showNumbers,
    numberCount: showNumbers ? rows.length : Number(rows.some(row => String(row.observation_id) === selectedId)) };
}
