import type { MatchStatus } from '@/api/types';

export interface FlightPanelProps {
  tracking: boolean;
  progress: MatchStatus['progress'] | null;
  submitMatches(keys: string[], force: boolean): Promise<void>;
  onOpenDetail(flightKey: string, onError?: (message: string) => void): Promise<void>;
  active?: boolean;
  splitView?: boolean;
  activeDetailKey?: string | null;
}

