import type { MatchStatus } from '@/api/types';

export interface FlightPanelProps {
  tracking: boolean;
  progress: MatchStatus['progress'] | null;
  active?: boolean;
}
