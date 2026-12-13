import type { MatchStatus } from '@/api/types';

export interface FlightPanelProps {
  progress: MatchStatus['progress'] | null;
  active?: boolean;
}
