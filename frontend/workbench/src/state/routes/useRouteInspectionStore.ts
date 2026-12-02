import type { FlightGeometry, RouteAnomalyResult } from '@/api/types';
import { create } from 'zustand';

const AUTO_OVERLAY_STORAGE_KEY = 'airport-workbench.route-auto-overlay';

function readAutoOverlayPreference(): boolean {
  try {
    return typeof localStorage !== 'undefined' && localStorage.getItem(AUTO_OVERLAY_STORAGE_KEY) === '1';
  } catch {
    return false;
  }
}

export interface RouteComparisonTrajectory {
  flightKey: string;
  label: string;
  slot: number;
  geometry: FlightGeometry;
}

export interface RouteComparisonInput {
  flightKey: string;
  label: string;
  geometry: FlightGeometry;
}

interface RouteInspectionState {
  coverageOpen: boolean;
  anomaliesOpen: boolean;
  inspectedRouteId: string | null;
  routeAnomalyResult: RouteAnomalyResult | null;
  comparisonRouteId: string | null;
  comparisonTrajectories: Map<string, RouteComparisonTrajectory>;
  autoOverlayOnStep: boolean;
}

export const useRouteInspectionStore = create<RouteInspectionState>(() => ({
  coverageOpen: false,
  anomaliesOpen: false,
  inspectedRouteId: null,
  routeAnomalyResult: null,
  comparisonRouteId: null,
  comparisonTrajectories: new Map(),
  autoOverlayOnStep: readAutoOverlayPreference(),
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
  setComparisonTrajectories({ routeId, entries }: { routeId: string; entries: RouteComparisonInput[] }) {
    const next = new Map<string, RouteComparisonTrajectory>();
    entries.forEach((entry, index) => {
      next.set(entry.flightKey, { ...entry, slot: index });
    });
    useRouteInspectionStore.setState({
      comparisonRouteId: next.size > 0 ? routeId : null,
      comparisonTrajectories: next,
    });
  },
  toggleComparisonTrajectory({ routeId, entry }: { routeId: string; entry: RouteComparisonInput }) {
    useRouteInspectionStore.setState(state => {
      const sameRoute = state.comparisonRouteId === routeId;
      const next = sameRoute ? new Map(state.comparisonTrajectories) : new Map<string, RouteComparisonTrajectory>();
      if (sameRoute && next.has(entry.flightKey)) {
        next.delete(entry.flightKey);
      } else {
        const usedSlots = new Set([...next.values()].map(item => item.slot));
        let slot = 0;
        while (usedSlots.has(slot)) slot += 1;
        next.set(entry.flightKey, { ...entry, slot });
      }
      return {
        comparisonRouteId: next.size > 0 ? routeId : null,
        comparisonTrajectories: next,
      };
    });
  },
  clearComparisonTrajectories() {
    useRouteInspectionStore.setState(state =>
      state.comparisonRouteId === null && state.comparisonTrajectories.size === 0
        ? state
        : { comparisonRouteId: null, comparisonTrajectories: new Map() },
    );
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
