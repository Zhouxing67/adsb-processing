import { createInspectionStore } from '@/state/map/createInspectionStore';

type FlightVisibility = { trajectoryVisible?: boolean; pathVisible?: boolean };
export const useFlightInspectionStore = createInspectionStore<FlightVisibility>();
