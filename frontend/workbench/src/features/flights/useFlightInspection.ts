import { formatFlightLabel } from '@/domain/features';
import { inspectionMetadata, useInspectionNavigation } from '@/features/shared/useInspectionNavigation';
import { useInspectionGeometry } from '@/features/shared/useInspectionGeometry';
import { useFlightInspectionShortcuts } from './useFlightInspectionShortcuts';
import { useEffect, useMemo } from 'react';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { flightGeometryOptions, flightQueryKeys } from '@/api/flightQueries';
import { useMapLayerStore, useResolvedMapFlights, type MapFlightMeta } from '@/state/map/useMapLayerStore';
import { useStandAssignStore } from '@/state/flights/useStandAssignStore';
import { useMapEntries } from '@/features/map/useMapEntries';
import type { useFlightPanelController } from './useFlightPanelController';

function focusLocked() {
  const state = useStandAssignStore.getState();
  return state.active && state.viewLockedOnStand;
}

export function useFlightInspection(controller: ReturnType<typeof useFlightPanelController>, openLayout: () => void) {
  const tableSource = useFlightInspectionStore(store => store.active);
  const visibility = useFlightInspectionStore(store => store.visibility);
  const manual = useMapLayerStore(store => store.flightsLayer.entries);
  const { loadFlightsBatch } = useMapEntries();
  const rows = controller.displayRows;
  const metadata = useMemo(() => {
    const table = tableSource ? new Map<string, MapFlightMeta>(rows.map(({ item }, slot) => [item.flight_key, {
      label: formatFlightLabel(item), slot, trajectoryVisible: true, pathVisible: true,
    }])) : null;
    return inspectionMetadata(table, manual, visibility);
  }, [tableSource, rows, manual, visibility]);
  const scopedKeys = useStandAssignStore(store => (store.active ? store.scopedKeys : null));
  const entries = useResolvedMapFlights(metadata);
  const navigation = useInspectionNavigation({
    useStore: useFlightInspectionStore, category: 'flights', metadata, entries, openLayout, focusLocked, scopedKeys,
    loading: controller.loading, page: controller.page,
    totalPages: controller.catalogue?.total_pages ?? 0, setPage: controller.setPage,
  });
  const geometry = useInspectionGeometry(navigation, flightQueryKeys, flightGeometryOptions,
    (missing, signal) => loadFlightsBatch(missing.map(flight_key => ({ flight_key })), signal));
  const boxSelectActive = useStandAssignStore(store => store.boxSelectActive);
  useEffect(() => {
    if (boxSelectActive) useFlightInspectionStore.getState().showAll();
  }, [boxSelectActive]);
  const editor = useFlightInspectionShortcuts(navigation, controller);
  return { ...navigation, ...geometry, ...editor, rows, match: controller.handleRetryMatchRow,
    odBlocked: controller.tracking || Boolean(controller.confirmDialog) };
}
export type FlightInspection = ReturnType<typeof useFlightInspection>;
