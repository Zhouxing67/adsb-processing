import type { SelectedFeature } from '@/api/types';
import type { FocusRequest } from '@/state/map/mapLayerCollection';

export type EditorTool = 'inspect' | 'split' | 'draw' | 'derive' | 'collapse' | 'cluster' | 'delete';
export type MainView = 'map' | 'route-map' | 'flights' | 'observations' | 'routes';
export type FocusFlightRequest = FocusRequest;
export interface FocusFeatureRequest { feature: SelectedFeature; seq: number }
export type PageStepperKind = 'flights' | 'routes';
export type PageStepHandler = (delta: -1 | 1) => Promise<void>;
