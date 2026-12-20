import type { SelectedFeature } from '@/api/types';

export type EditorTool = 'routing' | 'inspect' | 'split' | 'draw' | 'derive' | 'collapse' | 'cluster' | 'delete';
export type MainView = 'map' | 'flights' | 'routes';
export interface FocusFeatureRequest { feature: Pick<SelectedFeature, 'geometry'>; seq: number }
