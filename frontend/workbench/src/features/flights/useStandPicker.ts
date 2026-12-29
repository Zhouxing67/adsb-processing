import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { standRecommendationOptions } from '@/api/flightQueries';
import { standAssignActions } from '@/state/flights/useStandAssignStore';

interface StandPickerOptions {
  open: boolean;
  value: string | null;
  standOptions: string[];
  flightKey?: string;
}

export interface StandRecommendationOption {
  stand: string;
  kind: 'turnaround' | 'spatial';
  detail: string;
}

function formatTurnaroundDetail(
  pairedFlight: string | null | undefined,
  dwellMin: number | null | undefined,
  eventGapMin: number | null | undefined,
) {
  const parts: string[] = [];
  if (pairedFlight) parts.push(`配对 ${pairedFlight}`);
  const minutes = dwellMin ?? eventGapMin;
  if (minutes != null) parts.push(`间隔 ${Math.round(minutes)} 分`);
  return parts.join('，') || '过站配对';
}

export function useStandPicker({ open, value, standOptions, flightKey }: StandPickerOptions) {
  const [search, setSearch] = useState('');
  const recommendation = useQuery({
    ...standRecommendationOptions(flightKey ?? ''),
    enabled: flightKey !== undefined && open,
  });
  useEffect(() => {
    if (!open) return;
    standAssignActions.setPreviewStand(value || null);
    return () => standAssignActions.setPreviewStand(null);
  }, [open, value]);

  const query = search.trim().toLowerCase();
  const recommendations = useMemo<StandRecommendationOption[]>(() => {
    const data = recommendation.isError ? undefined : recommendation.data;
    if (!data) return [];
    const items: StandRecommendationOption[] = [];
    const seen = new Set<string>();
    if (data.turnaround) {
      const { stand, paired_flight, dwell_min, event_gap_min } = data.turnaround;
      if (!query || stand.toLowerCase().includes(query)) {
        seen.add(stand);
        items.push({
          stand,
          kind: 'turnaround',
          detail: formatTurnaroundDetail(paired_flight, dwell_min, event_gap_min),
        });
      }
    }
    for (const candidate of data.high) {
      if (seen.has(candidate.stand)) continue;
      if (!query || candidate.stand.toLowerCase().includes(query)) {
        seen.add(candidate.stand);
        items.push({
          stand: candidate.stand,
          kind: 'spatial',
          detail: `停靠端 ${candidate.consecutive_points} 个点，最近 ${candidate.nearest_m.toFixed(1)} 米`,
        });
      }
    }
    return items;
  }, [recommendation.data, recommendation.isError, query]);

  const stands = useMemo(() => {
    const recommended = new Set(recommendations.map(item => item.stand));
    return ['', ...standOptions].filter(
      stand => !recommended.has(stand) && (stand || '空机位').toLowerCase().includes(query),
    );
  }, [standOptions, recommendations, query]);

  const reset = () => {
    setSearch('');
  };
  return { search, setSearch, stands, recommendations, recommendation, reset };
}
