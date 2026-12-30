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
  inspectedRouteId: string | null;
  comparisonRouteId: string | null;
  // null selects the latest five from an independent catalogue query.
  comparisonFlightKeys: string[] | null;
  autoOverlayOnStep: boolean;
}

export const useRouteInspectionStore = create<RouteInspectionState>(() => ({
  selectedComparisonKey: null,
  coverageOpen: false,
  inspectedRouteId: null,
  comparisonRouteId: null,
  comparisonFlightKeys: [],
  autoOverlayOnStep: readAutoOverlayPreference(),
}));

export const routeInspectionActions = {
  inspectFlights(routeId: string | null) {
    useRouteInspectionStore.setState(state => ({
      inspectedRouteId: routeId,
      ...(!routeId || state.comparisonRouteId !== routeId
        ? { comparisonRouteId: null, comparisonFlightKeys: [], selectedComparisonKey: null } : {}),
    }));
  },
  setCoverageOpen(coverageOpen: boolean) {
    useRouteInspectionStore.setState({ coverageOpen });
  },
  toggleTopComparison(routeId: string) {
    useRouteInspectionStore.setState(state => state.comparisonRouteId === routeId
      ? { comparisonRouteId: null, comparisonFlightKeys: [], selectedComparisonKey: null }
      : { comparisonRouteId: routeId, comparisonFlightKeys: null, selectedComparisonKey: null });
  },
  selectComparison(routeId: string, flightKeys: string[] | null = null) {
    useRouteInspectionStore.setState({ comparisonRouteId: routeId, comparisonFlightKeys: flightKeys, selectedComparisonKey: null });
  },
  updateFixed(routeId: string, keys: string[]) {
    useRouteInspectionStore.setState(state => ({
      comparisonRouteId: keys.length || state.selectedComparisonKey ? routeId : null,
      comparisonFlightKeys: keys,
    }));
  },
  toggleComparisonFlight(routeId: string, flightKey: string, resolvedKeys: readonly string[]) {
    const state = useRouteInspectionStore.getState();
    const current = state.comparisonRouteId === routeId ? state.comparisonFlightKeys ?? resolvedKeys : [];
    this.updateFixed(routeId, toggleFixed(current, flightKey));
  },
  preview(routeId: string, key: string) {
    useRouteInspectionStore.setState(state => ({
      comparisonRouteId: routeId, selectedComparisonKey: key,
      comparisonFlightKeys: state.comparisonRouteId === routeId ? state.comparisonFlightKeys : [],
    }));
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

export function toggleFixed(keys: readonly string[], key: string) {
  return keys.includes(key) ? keys.filter(id => id !== key) : [...keys, key];
}

export function comparisonKeys(fixed: string[], current: string | null) {
  return current && !fixed.includes(current) ? [...fixed, current] : fixed;
}
