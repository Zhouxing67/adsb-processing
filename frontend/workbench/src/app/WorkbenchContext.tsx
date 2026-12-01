import { createContext, useCallback, useContext, useEffect, useMemo, useReducer, useRef } from 'react';
import type { Dispatch, ReactNode } from 'react';
import { ApiError, api } from '../api/client';
import type { GraphPostInput, GraphPostPath, GraphPostRequest, GraphPostResponse } from '../api/client';
import type { RouteAnomalyResult, SelectedFeature, WorkbenchState } from '../api/types';
import type { FocusRequest } from './mapLayerCollection';
import { isMapLayerAction, useMapLayerStore } from './useMapLayerStore';
import type { MapLayerAction } from './useMapLayerStore';
import { isMatchSelectionAction, useMatchSelectionStore } from './useMatchSelectionStore';
import type { MatchSelectionAction } from './useMatchSelectionStore';
import { useStatusStore } from './useStatusStore';

export type EditorTool = 'inspect' | 'split' | 'draw' | 'derive' | 'collapse' | 'cluster' | 'delete';
export type MainView = 'map' | 'route-map' | 'flights' | 'observations' | 'routes';
export type FocusFlightRequest = FocusRequest;
export interface FocusFeatureRequest { feature: SelectedFeature; seq: number }
export type { MapFlightInput, MapRouteInput } from './useMapLayerStore';

interface UiState {
  state: WorkbenchState | null; loading: boolean; busy: boolean;
  tool: EditorTool; view: MainView; selected: SelectedFeature | null;
  focusFeatureRequest: FocusFeatureRequest | null;
  hasUnsavedChanges: boolean;
  observationLocation: [number, number] | null;
  issueKeys: Set<string>;
  issuesLoaded: boolean;
  topologyOpen: boolean; searchOpen: boolean; detailsOpen: boolean; coverageOpen: boolean;
  anomaliesOpen: boolean;
  routeAnomalyResult: RouteAnomalyResult | null;
  inspectedRouteId: string | null;
}
type UiAction =
  | { type: 'loaded'; value: WorkbenchState }
  | { type: 'loading'; value: boolean }
  | { type: 'busy'; value: boolean }
  | { type: 'error'; value: string }
  | { type: 'clear-error' }
  | { type: 'status'; value: string }
  | { type: 'unsaved'; value: boolean }
  | { type: 'tool'; value: EditorTool }
  | { type: 'view'; value: MainView }
  | { type: 'selected'; value: SelectedFeature | null; focus?: boolean }
  | { type: 'focus-feature'; value: SelectedFeature }
  | { type: 'set-issue-keys'; keys: string[] }
  | { type: 'observation-location'; value: [number, number] | null; preserveView?: boolean }
  | { type: 'inspect-route-flights'; routeId: string | null }
  | { type: 'set-route-anomalies'; result: RouteAnomalyResult | null; open?: boolean }
  | { type: 'panel'; panel: 'topologyOpen' | 'searchOpen' | 'detailsOpen' | 'coverageOpen' | 'anomaliesOpen'; value: boolean };

type Action = UiAction | MapLayerAction | MatchSelectionAction;

const initial: UiState = {
  state: null, loading: true, busy: false, tool: 'inspect',
  view: 'map', selected: null, focusFeatureRequest: null, hasUnsavedChanges: false,
  observationLocation: null,
  issueKeys: new Set(),
  issuesLoaded: false,
  topologyOpen: false, searchOpen: false, detailsOpen: false, coverageOpen: false,
  anomaliesOpen: false,
  routeAnomalyResult: null,
  inspectedRouteId: null,
};
function reducer(state: UiState, action: UiAction): UiState {
  switch (action.type) {
    case 'loaded': return { ...state, state: action.value, loading: false };
    case 'loading': return { ...state, loading: action.value };
    case 'busy': return { ...state, busy: action.value };
    case 'error': return state.loading || state.busy ? { ...state, loading: false, busy: false } : state;
    case 'clear-error':
    case 'status':
      return state;
    case 'unsaved': return { ...state, hasUnsavedChanges: action.value };
    case 'tool': return { ...state, tool: action.value, selected: null };
    case 'view': return { ...state, view: action.value };
    case 'selected': return {
      ...state,
      selected: action.value,
      detailsOpen: Boolean(action.value),
      focusFeatureRequest: action.value && action.focus
        ? { feature: action.value, seq: (state.focusFeatureRequest?.seq ?? 0) + 1 }
        : state.focusFeatureRequest,
    };
    case 'focus-feature': return {
      ...state,
      focusFeatureRequest: { feature: action.value, seq: (state.focusFeatureRequest?.seq ?? 0) + 1 },
    };
    case 'set-issue-keys': return {
      ...state,
      issueKeys: new Set(action.keys),
      issuesLoaded: true,
    };
    case 'observation-location': return {
      ...state,
      observationLocation: action.value,
      view: action.value && !action.preserveView ? 'map' : state.view,
    };
    case 'inspect-route-flights': return {
      ...state,
      inspectedRouteId: action.routeId,
      coverageOpen: action.routeId ? false : state.coverageOpen,
      anomaliesOpen: action.routeId ? false : state.anomaliesOpen,
    };
    case 'set-route-anomalies': return {
      ...state,
      routeAnomalyResult: action.result,
      anomaliesOpen: action.result === null ? false : (action.open ?? state.anomaliesOpen),
      coverageOpen: action.open ? false : state.coverageOpen,
      inspectedRouteId: action.open ? null : state.inspectedRouteId,
    };
    case 'panel': return {
      ...state,
      [action.panel]: action.value,
      coverageOpen: action.panel === 'anomaliesOpen' && action.value ? false : action.panel === 'coverageOpen' ? action.value : state.coverageOpen,
      anomaliesOpen: action.panel === 'coverageOpen' && action.value ? false : action.panel === 'anomaliesOpen' ? action.value : state.anomaliesOpen,
      inspectedRouteId: (action.panel === 'coverageOpen' || action.panel === 'anomaliesOpen') && action.value ? null : state.inspectedRouteId,
    };
  }
}
export type PageStepperKind = 'flights' | 'routes';
export type PageStepHandler = (delta: -1 | 1) => Promise<void>;

interface ContextValue extends UiState {
  dispatch: Dispatch<Action>;
  refresh(options?: { preserveStatus?: boolean; signal?: AbortSignal }): Promise<WorkbenchState | null>;
  runGraphCommand<P extends GraphPostPath>(path: P, body?: GraphPostInput<P>): Promise<GraphPostResponse<P> | null>;
  previewGraphCommand<P extends GraphPostPath>(path: P, body?: GraphPostInput<P>): Promise<GraphPostResponse<P> | null>;
  registerPageStepper(kind: PageStepperKind, handler: PageStepHandler | null): void;
  stepPage(kind: PageStepperKind, delta: -1 | 1): Promise<void>;
}
const WorkbenchContext = createContext<ContextValue | null>(null);

export function WorkbenchProvider({ children }: { children: ReactNode }) {
  const [model, dispatchUi] = useReducer(reducer, initial);
  const dispatch = useCallback<Dispatch<Action>>(action => {
    if (isMatchSelectionAction(action)) {
      useMatchSelectionStore.getState().dispatchMatchSelection(action);
      return;
    }
    if (!isMapLayerAction(action)) {
      const statusStore = useStatusStore.getState();
      if (action.type === 'status') {
        statusStore.setStatus(action.value);
        return;
      }
      if (action.type === 'clear-error') {
        statusStore.clearError();
        return;
      }
      if (action.type === 'error') {
        statusStore.setError(action.value);
      } else if (action.type === 'loaded' || action.type === 'tool' || action.type === 'selected') {
        statusStore.clearError();
      } else if (action.type === 'observation-location') {
        statusStore.setStatus(action.value ? '已在地图中定位观测点' : '已清除地图定位点');
      }
      dispatchUi(action);
      return;
    }

    const before = useMapLayerStore.getState();
    before.dispatchMapLayer(action);
    const after = useMapLayerStore.getState();
    const statusStore = useStatusStore.getState();
    const routeMapView = after.flightsLayer.entries.size > 0 && after.routesLayer.entries.size > 0
      ? 'route-map'
      : 'map';

    switch (action.type) {
      case 'replace-map-flights-batch':
        if (!action.preserveView) dispatchUi({ type: 'view', value: 'map' });
        break;
      case 'isolate-flight':
        statusStore.setStatus(action.key ? '仅显示所选航班' : '已恢复全部地图航班');
        break;
      case 'focus-flight':
        if (!action.preserveView) dispatchUi({ type: 'view', value: 'map' });
        statusStore.setStatus('已定位航班');
        break;
      case 'fit-map-flights':
        if (!action.preserveView) dispatchUi({ type: 'view', value: 'map' });
        statusStore.setStatus('已适配全部地图航班');
        break;
      case 'toggle-map-flights-group':
        statusStore.setStatus(before.flightsLayer.visible ? '已隐藏地图航班图层' : '已显示地图航班图层');
        break;
      case 'replace-map-routes-batch':
        if (!action.preserveView) dispatchUi({ type: 'view', value: routeMapView });
        break;
      case 'isolate-route':
        statusStore.setStatus(action.routeId ? '仅显示所选路径' : '已恢复全部地图路径');
        break;
      case 'focus-route':
        if (!action.preserveView) dispatchUi({ type: 'view', value: routeMapView });
        statusStore.setStatus('已定位路径');
        break;
      case 'fit-map-routes':
        if (!action.preserveView) dispatchUi({ type: 'view', value: routeMapView });
        statusStore.setStatus('已适配全部地图路径');
        break;
      case 'toggle-map-routes-group':
        statusStore.setStatus(before.routesLayer.visible ? '已隐藏地图路径图层' : '已显示地图路径图层');
        break;
      default:
        break;
    }
  }, []);
  const pageSteppersRef = useRef<Record<PageStepperKind, PageStepHandler | null>>({
    flights: null,
    routes: null,
  });
  const registerPageStepper = useCallback((kind: PageStepperKind, handler: PageStepHandler | null) => {
    pageSteppersRef.current[kind] = handler;
  }, []);
  const stepPage = useCallback(async (kind: PageStepperKind, delta: -1 | 1) => {
    const handler = pageSteppersRef.current[kind];
    if (handler) await handler(delta);
  }, []);
  const refresh = useCallback(async (options?: { preserveStatus?: boolean; signal?: AbortSignal }) => {
    try {
      const value = await api.state(options?.signal);
      dispatch({ type: 'loaded', value });
      if (value.flight_mode) {
        api.matchIssues(options?.signal).then(res => {
          dispatch({ type: 'set-issue-keys', keys: res.flight_keys });
        }).catch(() => {
          /* ignore non-fatal issue preload error */
        });
      }
      if (!options?.preserveStatus) {
        dispatch({ type: 'status', value: value.flight_mode ? '航班工作台' : '查看模式 · 点击图层要素查看详情' });
      }
      return value;
    } catch (error) {
      if ((error as Error).name !== 'AbortError') dispatch({ type: 'error', value: error instanceof Error ? error.message : '工作台加载失败' });
      return null;
    }
  }, [dispatch]);
  useEffect(() => {
    const controller = new AbortController();
    void refresh({ signal: controller.signal });
    return () => controller.abort();
  }, [refresh]);

  const graphRequest = useCallback(async <P extends GraphPostPath,>(path: P, body: GraphPostInput<P>, refreshAfter: boolean) => {
    if (!model.state) return null;
    dispatch({ type: 'busy', value: true });
    try {
      const request = { expected_revision: model.state.revision, ...body } as GraphPostRequest<P>;
      const result = await api.graphCommand(path, request);
      const message = result && typeof result === 'object' && 'message' in result && typeof (result as { message?: unknown }).message === 'string'
        ? (result as { message: string }).message
        : null;
      if (message) dispatch({ type: 'status', value: message });
      if (refreshAfter) {
        if (path === '/api/save' || path === '/api/finish') dispatch({ type: 'unsaved', value: false });
        else dispatch({ type: 'unsaved', value: true });
      }
      if (refreshAfter && path !== '/api/finish') {
        await refresh({ preserveStatus: Boolean(message) });
      }
      return result;
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        dispatch({ type: 'status', value: '图已变更，操作已取消并刷新' });
        dispatch({ type: 'selected', value: null });
        await refresh({ preserveStatus: true });
      } else dispatch({ type: 'error', value: error instanceof Error ? error.message : '操作失败' });
      return null;
    } finally { dispatch({ type: 'busy', value: false }); }
  }, [dispatch, model.state, refresh]);
  const runGraphCommand = useCallback(<P extends GraphPostPath,>(path: P, body: GraphPostInput<P> = {} as GraphPostInput<P>) => graphRequest(path, body, true), [graphRequest]);
  const previewGraphCommand = useCallback(<P extends GraphPostPath,>(path: P, body: GraphPostInput<P> = {} as GraphPostInput<P>) => graphRequest(path, body, false), [graphRequest]);

  useEffect(() => {
    if (!model.hasUnsavedChanges) return;
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [model.hasUnsavedChanges]);

  const value = useMemo(
    () => ({
      ...model,
      dispatch,
      refresh,
      runGraphCommand,
      previewGraphCommand,
      registerPageStepper,
      stepPage,
    }),
    [dispatch, model, refresh, runGraphCommand, previewGraphCommand, registerPageStepper, stepPage],
  );
  return <WorkbenchContext.Provider value={value}>{children}</WorkbenchContext.Provider>;
}
export function useWorkbench() {
  const context = useContext(WorkbenchContext);
  if (!context) throw new Error('WorkbenchProvider is missing');
  return context;
}
