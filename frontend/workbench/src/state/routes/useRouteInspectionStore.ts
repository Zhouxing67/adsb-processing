import { create } from 'zustand';

const AUTO_OVERLAY_STORAGE_KEY = 'airport-workbench.route-auto-overlay';

function readAutoOverlayPreference(): boolean {
  try {
    return typeof localStorage !== 'undefined' && localStorage.getItem(AUTO_OVERLAY_STORAGE_KEY) === '1';
  } catch {
    return false;
  }
}

interface RouteInspectionState {
  selectedComparisonKey: string | null;
  coverageOpen: boolean;
  anomaliesOpen: boolean;
  inspectedRouteId: string | null;
  anomalyRouteIds: string[] | null;
  comparisonRouteId: string | null;
  // null selects the leading supporting flights from the route's Query result.
  comparisonFlightKeys: string[] | null;
  autoOverlayOnStep: boolean;
}

export const useRouteInspectionStore = create<RouteInspectionState>(() => ({
  selectedComparisonKey: null,
  coverageOpen: false,
  anomaliesOpen: false,
  inspectedRouteId: null,
  anomalyRouteIds: null,
  comparisonRouteId: null,
  comparisonFlightKeys: [],
  autoOverlayOnStep: readAutoOverlayPreference(),
}));

export const routeInspectionActions = {
  inspectFlights(routeId: string | null) {
    useRouteInspectionStore.setState(state => ({
      inspectedRouteId: routeId,
      coverageOpen: routeId ? false : state.coverageOpen,
      anomaliesOpen: routeId ? false : state.anomaliesOpen,
      ...(routeId && state.comparisonRouteId !== routeId
        ? { comparisonRouteId: null, comparisonFlightKeys: [], selectedComparisonKey: null } : {}),
    }));
  },
  selectAnomalies(routeIds: string[]) {
    useRouteInspectionStore.setState({ anomalyRouteIds: [...new Set(routeIds)].sort() });
  },
  setPanel({ panel, value }: { panel: 'coverageOpen' | 'anomaliesOpen'; value: boolean }) {
    useRouteInspectionStore.setState(state => ({
      [panel]: value,
      coverageOpen: panel === 'anomaliesOpen' && value ? false : panel === 'coverageOpen' ? value : state.coverageOpen,
      anomaliesOpen: panel === 'coverageOpen' && value ? false : panel === 'anomaliesOpen' ? value : state.anomaliesOpen,
      inspectedRouteId: value ? null : state.inspectedRouteId,
    }));
  },
  toggleTopComparison(routeId: string) {
    useRouteInspectionStore.setState(state => state.comparisonRouteId === routeId
      ? { comparisonRouteId: null, comparisonFlightKeys: [], selectedComparisonKey: null }
      : { comparisonRouteId: routeId, comparisonFlightKeys: null });
  },
  selectComparison(routeId: string, flightKeys: string[] | null = null) {
    useRouteInspectionStore.setState({ comparisonRouteId: routeId, comparisonFlightKeys: flightKeys, selectedComparisonKey: null });
  },
  toggleComparisonFlight(routeId: string, flightKey: string, resolvedKeys: readonly string[]) {
    useRouteInspectionStore.setState(state => {
      const current = state.comparisonRouteId === routeId
        ? (state.comparisonFlightKeys ?? resolvedKeys) : [];
      const next = current.includes(flightKey)
        ? current.filter(key => key !== flightKey) : [...current, flightKey];
      return { comparisonRouteId: next.length ? routeId : null, comparisonFlightKeys: next,
        selectedComparisonKey: state.selectedComparisonKey && next.includes(state.selectedComparisonKey) ? state.selectedComparisonKey : null };
    });
  },
  selectComparisonFlight(key: string | null) {
    useRouteInspectionStore.setState({ selectedComparisonKey: key });
  },
  clearComparison() {
    useRouteInspectionStore.setState({ comparisonRouteId: null, comparisonFlightKeys: [], selectedComparisonKey: null });
  },
  setAutoOverlayOnStep(value: boolean) {
    try {
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem(AUTO_OVERLAY_STORAGE_KEY, value ? '1' : '0');
      }
    } catch {
      /* storage is optional */
    }
    useRouteInspectionStore.setState({ autoOverlayOnStep: value });
  },
};
