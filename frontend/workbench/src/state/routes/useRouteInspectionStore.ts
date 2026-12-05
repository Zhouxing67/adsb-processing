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

export type SingleComparisonRequestResult =
  | { action: 'load'; epoch: number; slot: number }
  | { action: 'removed'; epoch: number };

interface RouteInspectionState {
  coverageOpen: boolean;
  anomaliesOpen: boolean;
  inspectedRouteId: string | null;
  routeAnomalyResult: RouteAnomalyResult | null;
  comparisonRouteId: string | null;
  comparisonEpoch: number;
  comparisonDesiredSlots: Map<string, number>;
  comparisonTrajectories: Map<string, RouteComparisonTrajectory>;
  autoOverlayOnStep: boolean;
}

function nextAvailableSlot(usedSlots: Iterable<number>): number {
  const taken = new Set(usedSlots);
  let slot = 0;
  while (taken.has(slot)) slot += 1;
  return slot;
}

export const useRouteInspectionStore = create<RouteInspectionState>(() => ({
  coverageOpen: false,
  anomaliesOpen: false,
  inspectedRouteId: null,
  routeAnomalyResult: null,
  comparisonRouteId: null,
  comparisonEpoch: 0,
  comparisonDesiredSlots: new Map(),
  comparisonTrajectories: new Map(),
  autoOverlayOnStep: readAutoOverlayPreference(),
}));

export const routeInspectionActions = {
  inspectFlights(routeId: string | null) {
    useRouteInspectionStore.setState(state => {
      const routeChanged = routeId !== state.inspectedRouteId;
      const shouldClearComparison =
        routeChanged &&
        state.comparisonRouteId !== null &&
        routeId !== null &&
        state.comparisonRouteId !== routeId;
      return {
        inspectedRouteId: routeId,
        coverageOpen: routeId ? false : state.coverageOpen,
        anomaliesOpen: routeId ? false : state.anomaliesOpen,
        ...(routeChanged ? { comparisonEpoch: state.comparisonEpoch + 1 } : {}),
        ...(shouldClearComparison
          ? {
              comparisonRouteId: null,
              comparisonDesiredSlots: new Map<string, number>(),
              comparisonTrajectories: new Map<string, RouteComparisonTrajectory>(),
            }
          : {}),
      };
    });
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
  beginComparisonBatch(): number {
    let nextEpoch = 0;
    useRouteInspectionStore.setState(state => {
      nextEpoch = state.comparisonEpoch + 1;
      return { comparisonEpoch: nextEpoch };
    });
    return nextEpoch;
  },
  commitComparisonBatch({
    epoch,
    routeId,
    entries,
  }: {
    epoch: number;
    routeId: string;
    entries: RouteComparisonInput[];
  }): boolean {
    let committed = false;
    useRouteInspectionStore.setState(state => {
      if (state.comparisonEpoch !== epoch) return state;
      committed = true;
      const nextTrajectories = new Map<string, RouteComparisonTrajectory>();
      const nextDesired = new Map<string, number>();
      entries.forEach((entry, index) => {
        nextTrajectories.set(entry.flightKey, { ...entry, slot: index });
        nextDesired.set(entry.flightKey, index);
      });
      return {
        comparisonRouteId: nextTrajectories.size > 0 ? routeId : null,
        comparisonDesiredSlots: nextDesired,
        comparisonTrajectories: nextTrajectories,
      };
    });
    return committed;
  },
  setComparisonTrajectories({ routeId, entries }: { routeId: string; entries: RouteComparisonInput[] }) {
    const epoch = routeInspectionActions.beginComparisonBatch();
    routeInspectionActions.commitComparisonBatch({ epoch, routeId, entries });
  },
  requestSingleComparison({
    routeId,
    flightKey,
  }: {
    routeId: string;
    flightKey: string;
  }): SingleComparisonRequestResult {
    let outcome: SingleComparisonRequestResult = { action: 'removed', epoch: 0 };
    useRouteInspectionStore.setState(state => {
      const sameRoute = state.comparisonRouteId === routeId;
      if (sameRoute && state.comparisonDesiredSlots.has(flightKey)) {
        const nextDesired = new Map(state.comparisonDesiredSlots);
        nextDesired.delete(flightKey);
        const nextTrajectories = new Map(state.comparisonTrajectories);
        nextTrajectories.delete(flightKey);
        outcome = { action: 'removed', epoch: state.comparisonEpoch };
        return {
          comparisonRouteId: nextDesired.size > 0 ? routeId : null,
          comparisonDesiredSlots: nextDesired,
          comparisonTrajectories: nextTrajectories,
        };
      }
      const nextEpoch = sameRoute ? state.comparisonEpoch : state.comparisonEpoch + 1;
      const nextDesired = sameRoute ? new Map(state.comparisonDesiredSlots) : new Map<string, number>();
      const nextTrajectories = sameRoute
        ? new Map(state.comparisonTrajectories)
        : new Map<string, RouteComparisonTrajectory>();
      const slot = nextAvailableSlot(nextDesired.values());
      nextDesired.set(flightKey, slot);
      outcome = { action: 'load', epoch: nextEpoch, slot };
      return {
        comparisonRouteId: routeId,
        comparisonEpoch: nextEpoch,
        comparisonDesiredSlots: nextDesired,
        comparisonTrajectories: nextTrajectories,
      };
    });
    return outcome;
  },
  commitSingleComparison({
    epoch,
    routeId,
    entry,
  }: {
    epoch: number;
    routeId: string;
    entry: RouteComparisonInput;
  }): boolean {
    let committed = false;
    useRouteInspectionStore.setState(state => {
      if (state.comparisonEpoch !== epoch || state.comparisonRouteId !== routeId) return state;
      const slot = state.comparisonDesiredSlots.get(entry.flightKey);
      if (slot === undefined) return state;
      committed = true;
      const nextTrajectories = new Map(state.comparisonTrajectories);
      nextTrajectories.set(entry.flightKey, { ...entry, slot });
      return { comparisonTrajectories: nextTrajectories };
    });
    return committed;
  },
  rollbackSingleComparison({
    epoch,
    routeId,
    flightKey,
  }: {
    epoch: number;
    routeId: string;
    flightKey: string;
  }) {
    useRouteInspectionStore.setState(state => {
      if (state.comparisonEpoch !== epoch || state.comparisonRouteId !== routeId) return state;
      if (!state.comparisonDesiredSlots.has(flightKey) || state.comparisonTrajectories.has(flightKey)) {
        return state;
      }
      const nextDesired = new Map(state.comparisonDesiredSlots);
      nextDesired.delete(flightKey);
      return {
        comparisonRouteId: nextDesired.size > 0 ? routeId : null,
        comparisonDesiredSlots: nextDesired,
      };
    });
  },
  toggleComparisonTrajectory({ routeId, entry }: { routeId: string; entry: RouteComparisonInput }) {
    const request = routeInspectionActions.requestSingleComparison({ routeId, flightKey: entry.flightKey });
    if (request.action === 'load') {
      routeInspectionActions.commitSingleComparison({ epoch: request.epoch, routeId, entry });
    }
  },
  clearComparisonTrajectories() {
    useRouteInspectionStore.setState(state => ({
      comparisonEpoch: state.comparisonEpoch + 1,
      comparisonRouteId: null,
      comparisonDesiredSlots: new Map<string, number>(),
      comparisonTrajectories: new Map<string, RouteComparisonTrajectory>(),
    }));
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
