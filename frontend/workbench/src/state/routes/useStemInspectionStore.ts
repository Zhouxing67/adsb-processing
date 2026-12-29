import { createInspectionStore } from '@/state/map/createInspectionStore';

export const useStemInspectionStore = createInspectionStore<{ visible?: boolean }>();
