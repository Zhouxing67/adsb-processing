import type { RouteAnomalyResult } from '@/api/types';
import { create } from 'zustand';

interface RouteInspectionState {
  coverageOpen: boolean;
  anomaliesOpen: boolean;
  inspectedRouteId: string | null;
  routeAnomalyResult: RouteAnomalyResult | null;
}
export const useRouteInspectionStore = create<RouteInspectionState>(() => ({
  coverageOpen: false, anomaliesOpen: false, inspectedRouteId: null, routeAnomalyResult: null,
}));

export const routeInspectionActions = {
  inspectFlights(routeId: string | null) {
    useRouteInspectionStore.setState(state => ({
      inspectedRouteId: routeId,
      coverageOpen: routeId ? false : state.coverageOpen,
      anomaliesOpen: routeId ? false : state.anomaliesOpen,
    }));
  },
  setAnomalies({ result, open }: { result: RouteAnomalyResult | null; open?: boolean }) {
    useRouteInspectionStore.setState(state => ({
      routeAnomalyResult: result,
      anomaliesOpen: result === null ? false : (open ?? state.anomaliesOpen),
      coverageOpen: open ? false : state.coverageOpen,
      inspectedRouteId: open ? null : state.inspectedRouteId,
    }));
  },
  setPanel({ panel, value }: { panel: 'coverageOpen' | 'anomaliesOpen'; value: boolean }) {
    useRouteInspectionStore.setState(state => ({
      [panel]: value,
      coverageOpen: panel === 'anomaliesOpen' && value ? false : panel === 'coverageOpen' ? value : state.coverageOpen,
      anomaliesOpen: panel === 'coverageOpen' && value ? false : panel === 'anomaliesOpen' ? value : state.anomaliesOpen,
      inspectedRouteId: value ? null : state.inspectedRouteId,
    }));
  },
};
