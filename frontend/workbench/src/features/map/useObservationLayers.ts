import type { MapObservationData } from './types';
import { getMapLabelStyle, OBSERVATION_POINT_STYLE } from './mapLabelStyle';
import { flightDetailOptions } from '@/api/flightQueries';
import type { MapFlightEntry } from '@/api/types';
import { FLIGHT_COLORS, hexToRgba } from '@/domain/palette';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { useObservationStore } from '@/state/map/useObservationStore';
import { ScatterplotLayer } from '@deck.gl/layers';
import { useQuery } from '@tanstack/react-query';
import { useMemo } from 'react';
import { escapeHtml } from './mapFormatting';
import { observationGroupKey, previewObservationOrder } from '@/domain/observations';

import type { ObservationPick, NumberedObservationPick } from './deckViewport';

/** Keep the effective trajectory independent of the raw history selection. */
export function useObservationLayers(flights: Map<string, MapFlightEntry>): MapObservationData {
  const currentKey = useFlightInspectionStore(store => store.currentKey);
  const supportKey = useObservationStore(store => store.supportKey);
  const flightKey = supportKey ?? currentKey;
  const raw = useObservationStore(store => store.raw);
  const selectedId = useObservationStore(store => store.selectedId);
  const busy = useObservationStore(store => store.busy);
  const targetIndex = useObservationStore(store => store.targetIndex);
  const showNumbers = useObservationStore(store => store.showNumbers);
  const detail = useQuery({ ...flightDetailOptions(flightKey ?? ''), enabled: Boolean(flightKey) });
  const history = useQuery({
    ...flightDetailOptions(flightKey ?? '', true),
    enabled: Boolean(flightKey && raw),
  });
  const selectedRaw = raw && selectedId
    ? history.data?.observations.find(row => row.observation_id === selectedId)
    : undefined;
  const rows = useMemo(() => previewObservationOrder(detail.data?.observations ?? [], selectedId, targetIndex), [detail.data, selectedId, targetIndex]);
  const previewFlights = useMemo(() => {
    const entry = flights.get(flightKey ?? '');
    if (!entry || raw || targetIndex === null || rows.length < 2) return flights;
    const flight = { type: 'FeatureCollection' as const, features: [{ type: 'Feature' as const, properties: {},
      geometry: { type: 'LineString' as const, coordinates: rows.map((row): [number, number] => [Number(row.longitude), Number(row.latitude)]) } }] };
    return new Map(flights).set(flightKey!, { ...entry, geometry: { ...entry.geometry, flight } });
  }, [flights, flightKey, rows, targetIndex, raw]);
  const color = FLIGHT_COLORS[(flights.get(flightKey ?? '')?.slot ?? 0) % FLIGHT_COLORS.length];
  const points = useMemo<NumberedObservationPick[]>(() => {
    if (!flightKey || !detail.data || (!supportKey && !flights.has(flightKey))) return [];
    const pick = (row: typeof rows[number], sequence: number): NumberedObservationPick => ({
      sequence, deleted: row.deleted === true,
      kind: 'observation', observationId: String(row.observation_id),
      hoverId: `observation:${flightKey}:${row.observation_id}`,
      position: [Number(row.longitude), Number(row.latitude)],
      tooltip: `${sequence}<br>${escapeHtml(row.timestamp)}${row.deleted ? '<br>已删除' : ''}`,
    });
    // A duplicate raw observation shares its representative's marker and sequence.
    const selectedKey = selectedRaw && !selectedRaw.deleted ? observationGroupKey(selectedRaw) : null;
    const markers = rows.map((row, index) => pick(
      selectedRaw && selectedKey === observationGroupKey(row) ? selectedRaw : row, index + 1,
    ));
    if (selectedRaw?.deleted) markers.push(pick(selectedRaw, Number(selectedRaw.record_index)));
    return markers;
  }, [flightKey, supportKey, detail.data, flights, rows, selectedRaw]);
  const fetching = detail.isFetching || (raw && history.isFetching);
  const selectionColor = getMapLabelStyle().selectionColor;
  const layers = useMemo(() => {
    if (!points.length) return [];
    return [new ScatterplotLayer<ObservationPick>({
      id: 'observation-edit-points', data: points,
      getPosition: point => point.position,
      getRadius: point => point.observationId === selectedId ? OBSERVATION_POINT_STYLE.current.radius : OBSERVATION_POINT_STYLE.normal.radius,
      getFillColor: [255, 255, 255, 255],
      getLineColor: point => point.observationId === selectedId ? selectionColor : hexToRgba(color, 255),
      getLineWidth: point => point.observationId === selectedId ? OBSERVATION_POINT_STYLE.current.strokeWidth : OBSERVATION_POINT_STYLE.normal.strokeWidth,
      radiusUnits: 'pixels', lineWidthUnits: 'pixels', stroked: true,
      pickable: !busy && !fetching,
      updateTriggers: { getRadius: selectedId, getLineColor: [selectedId, color, selectionColor], getLineWidth: selectedId },
    })];
  }, [points, fetching, selectedId, busy, color, selectionColor]);
  return { layers, points, selectedId, flights: previewFlights, showNumbers,
    numberCount: showNumbers ? points.length : Number(points.some(point => point.observationId === selectedId)) };
}
