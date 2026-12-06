export interface FlightPanelProps {
  tracking: boolean;
  submitMatches(keys: string[], force: boolean): Promise<void>;
  onOpenDetail(flightKey: string, onError?: (message: string) => void): Promise<void>;
  active?: boolean;
  splitView?: boolean;
  activeDetailKey?: string | null;
}
