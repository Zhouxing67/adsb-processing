import { createInspectionStore } from '@/state/map/createInspectionStore';

export const useRouteTableInspectionStore = createInspectionStore<{ visible?: boolean }>();
