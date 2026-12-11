import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { standRecommendationOptions } from '@/api/flightQueries';
import { standPreviewActions } from '@/state/flights/useStandPreviewStore';

interface StandPickerOptions {
  open: boolean;
  value: string | null;
  standOptions: string[];
  flightKey?: string;
}

export function useStandPicker({ open, value, standOptions, flightKey }: StandPickerOptions) {
  const [search, setSearch] = useState('');
  const [recommendationView, setRecommendationView] = useState(false);
  const showRecommendations = flightKey !== undefined && recommendationView;
  const recommendation = useQuery({
    ...standRecommendationOptions(flightKey ?? ''),
    enabled: flightKey !== undefined && open && showRecommendations,
  });
  useEffect(() => {
    if (!open) return;
    standPreviewActions.setPreviewStand(value || null);
    return () => standPreviewActions.setPreviewStand(null);
  }, [open, value]);
  const stands = useMemo(() => {
    const query = search.trim().toLowerCase();
    return ['', ...standOptions].filter(stand => (stand || '空机位').toLowerCase().includes(query));
  }, [search, standOptions]);
  const reset = () => { setSearch(''); setRecommendationView(false); };
  const toggleRecommendations = () => {
    if (flightKey !== undefined) setRecommendationView(previous => !previous);
  };
  return { search, setSearch, stands, showRecommendations, toggleRecommendations, recommendation, reset };
}
