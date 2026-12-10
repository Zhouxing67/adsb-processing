import type { FocusRequest } from '@/state/map/mapLayerCollection';
import { useEffect, useRef, useState } from 'react';

interface UseRailInspectionOptions<TEntry> {
  sortedEntries: Array<[string, TEntry]>;
  isolatedKey: string | null;
  highlighted: FocusRequest | null;
}

export function useRailInspection<TEntry>({
  sortedEntries,
  isolatedKey,
  highlighted,
}: UseRailInspectionOptions<TEntry>) {
  const [flashingKey, setFlashingKey] = useState<string | null>(null);
  const itemRefs = useRef<Map<string, HTMLDivElement>>(new Map());
  useEffect(() => {
    if (!highlighted) return;
    setFlashingKey(highlighted.key);
    const frame = window.requestAnimationFrame(() => {
      itemRefs.current.get(highlighted.key)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    });
    const timer = window.setTimeout(() => {
      setFlashingKey(current => (current === highlighted.key ? null : current));
    }, 1800);
    return () => {
      window.cancelAnimationFrame(frame);
      window.clearTimeout(timer);
    };
  }, [highlighted]);

  useEffect(() => {
    if (isolatedKey) itemRefs.current.get(isolatedKey)?.scrollIntoView({ block: 'nearest' });
  }, [isolatedKey]);

  const currentIndex = isolatedKey
    ? sortedEntries.findIndex(([key]) => key === isolatedKey)
    : -1;

  const setItemRef = (key: string, element: HTMLDivElement | null) => {
    if (element) itemRefs.current.set(key, element);
    else itemRefs.current.delete(key);
  };

  return {
    currentIndex,
    flashingKey,
    setItemRef,
  };
}
