import { createContext, useCallback, useContext, useEffect, useMemo, useReducer, useRef } from 'react';
import type { Dispatch, ReactNode } from 'react';
import { ApiError, api } from '../api/client';
import type { GraphPostInput, GraphPostPath, GraphPostRequest, GraphPostResponse } from '../api/client';
import type { SelectedFeature, WorkbenchState } from '../api/types';
import { readStoredFlightState } from '../features/flights/storage';
import type { FocusRequest } from './mapLayerCollection';
import { isMapLayerAction, useMapLayerStore } from './useMapLayerStore';
import type { MapLayerAction } from './useMapLayerStore';

export type EditorTool = 'inspect' | 'split' | 'draw' | 'restore' | 'merge' | 'snap' | 'cluster' | 'delete';
export type MainView = 'map' | 'route-map' | 'flights' | 'observations' | 'routes';
export type FocusFlightRequest = FocusRequest;
export interface FocusFeatureRequest { feature: SelectedFeature; seq: number }
export type { MapFlightInput, MapRouteInput } from './useMapLayerStore';

interface UiState {
  state: WorkbenchState | null; loading: boolean; busy: boolean; error: string;
  status: string; tool: EditorTool; view: MainView; selected: SelectedFeature | null;
  focusFeatureRequest: FocusFeatureRequest | null;
  hasUnsavedChanges: boolean;
  matchSelection: Set<string>;
  observationLocation: [number, number] | null;
  issueKeys: Set<string>;
  topologyOpen: boolean; searchOpen: boolean; detailsOpen: boolean; coverageOpen: boolean;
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
  | { type: 'toggle-match'; key: string; checked: boolean }
  | { type: 'set-match-selection'; keys: string[] }
  | { type: 'merge-match-selection'; keys: string[] }
  | { type: 'remove-match-selection'; keys: string[] }
  | { type: 'prune-match-selection'; keys: string[] }
  | { type: 'set-issue-keys'; keys: string[] }
  | { type: 'observation-location'; value: [number, number] | null; preserveView?: boolean }
  | { type: 'panel'; panel: 'topologyOpen' | 'searchOpen' | 'detailsOpen' | 'coverageOpen'; value: boolean };

type Action = UiAction | MapLayerAction;

const initial: UiState = {
  state: null, loading: true, busy: false, error: '', status: '正在载入工作台…', tool: 'inspect',
  view: 'map', selected: null, focusFeatureRequest: null, hasUnsavedChanges: false,
  matchSelection: new Set(readStoredFlightState().matchSelection ?? []),
  observationLocation: null,
  issueKeys: new Set(),
  topologyOpen: false, searchOpen: false, detailsOpen: false, coverageOpen: false,
};
function reducer(state: UiState, action: UiAction): UiState {
  switch (action.type) {
    case 'loaded': return { ...state, state: action.value, loading: false, error: '' };
    case 'loading': return { ...state, loading: action.value };
    case 'busy': return { ...state, busy: action.value };
    case 'error': return { ...state, error: action.value, loading: false, busy: false };
    case 'clear-error': return { ...state, error: '' };
    case 'status': return { ...state, status: action.value, error: '' };
    case 'unsaved': return { ...state, hasUnsavedChanges: action.value };
    case 'tool': return { ...state, tool: action.value, selected: null, error: '' };
    case 'view': return { ...state, view: action.value };
    case 'selected': return {
      ...state,
      selected: action.value,
      detailsOpen: Boolean(action.value),
      error: '',
      focusFeatureRequest: action.value && action.focus
        ? { feature: action.value, seq: (state.focusFeatureRequest?.seq ?? 0) + 1 }
        : state.focusFeatureRequest,
    };
    case 'toggle-match': {
      const next = new Set(state.matchSelection);
      if (action.checked) next.add(action.key);
      else next.delete(action.key);
      return { ...state, matchSelection: next };
    }
    case 'set-match-selection': return { ...state, matchSelection: new Set(action.keys) };
    case 'merge-match-selection': {
      const next = new Set(state.matchSelection);
      action.keys.forEach(key => next.add(key));
      return { ...state, matchSelection: next };
    }
    case 'remove-match-selection': {
      const removed = new Set(action.keys);
      return { ...state, matchSelection: new Set([...state.matchSelection].filter(key => !removed.has(key))) };
    }
    case 'prune-match-selection': {
      const valid = new Set(action.keys);
      return { ...state, matchSelection: new Set([...state.matchSelection].filter(key => valid.has(key))) };
    }
    case 'set-issue-keys': return {
      ...state,
      issueKeys: new Set(action.keys),
    };
    case 'observation-location': return {
      ...state,
      observationLocation: action.value,
      view: action.value && !action.preserveView ? 'map' : state.view,
      status: action.value ? '已在地图中定位观测点' : '已清除地图定位点',
      error: '',
    };
    case 'panel': return { ...state, [action.panel]: action.value };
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
    if (!isMapLayerAction(action)) {
      dispatchUi(action);
      return;
    }

    const before = useMapLayerStore.getState();
    before.dispatchMapLayer(action);
    const after = useMapLayerStore.getState();
    const routeMapView = after.flightsLayer.entries.size > 0 && after.routesLayer.entries.size > 0
      ? 'route-map'
      : 'map';

    switch (action.type) {
      case 'replace-map-flights-batch':
        if (!action.preserveView) dispatchUi({ type: 'view', value: 'map' });
        break;
      case 'isolate-flight':
        dispatchUi({ type: 'status', value: action.key ? '仅显示所选航班' : '已恢复全部地图航班' });
        break;
      case 'focus-flight':
        if (!action.preserveView) dispatchUi({ type: 'view', value: 'map' });
        dispatchUi({ type: 'status', value: '已定位航班' });
        break;
      case 'fit-map-flights':
        if (!action.preserveView) dispatchUi({ type: 'view', value: 'map' });
        dispatchUi({ type: 'status', value: '已适配全部地图航班' });
        break;
      case 'toggle-map-flights-group':
        dispatchUi({ type: 'status', value: before.flightsLayer.visible ? '已隐藏地图航班图层' : '已显示地图航班图层' });
        break;
      case 'replace-map-routes-batch':
        if (!action.preserveView) dispatchUi({ type: 'view', value: routeMapView });
        break;
      case 'isolate-route':
        dispatchUi({ type: 'status', value: action.routeId ? '仅显示所选路径' : '已恢复全部地图路径' });
        break;
      case 'focus-route':
        if (!action.preserveView) dispatchUi({ type: 'view', value: routeMapView });
        dispatchUi({ type: 'status', value: '已定位路径' });
        break;
      case 'fit-map-routes':
        if (!action.preserveView) dispatchUi({ type: 'view', value: routeMapView });
        dispatchUi({ type: 'status', value: '已适配全部地图路径' });
        break;
      case 'toggle-map-routes-group':
        dispatchUi({ type: 'status', value: before.routesLayer.visible ? '已隐藏地图路径图层' : '已显示地图路径图层' });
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
