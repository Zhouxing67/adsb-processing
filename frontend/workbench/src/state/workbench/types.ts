import type { SelectedFeature } from '@/api/types';
import type { FocusRequest } from '@/state/map/mapLayerCollection';

export type EditorTool = 'inspect' | 'split' | 'draw' | 'derive' | 'collapse' | 'cluster' | 'delete';
export type MainView = 'map' | 'flights' | 'observations' | 'routes';
export type FocusFlightRequest = FocusRequest;
export interface FocusFeatureRequest { feature: Pick<SelectedFeature, 'geometry'>; seq: number }
