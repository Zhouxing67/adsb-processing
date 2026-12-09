import { stepInspectionCursor } from '@/features/shared/useSequentialInspection';
import type { FocusRequest } from '@/state/map/mapLayerCollection';
import { stepPage } from '@/state/workbench/pageNavigation';
import type { PageStepperKind } from '@/state/workbench/types';
import { useEffect, useRef, useState } from 'react';

import type { KeyboardShortcutBinding } from '@/components/ui/keyboard-shortcuts';

interface UseRailInspectionOptions<TEntry> {
  kind: PageStepperKind;
  sortedEntries: Array<[string, TEntry]>;
  isolatedKey: string | null;
  highlighted: FocusRequest | null;
  onIsolate(key: string | null): void;
  onFocus(key: string): void;
  onFitAll(): void;
  onHighlightMatch?(): void;
  extraBindings?: KeyboardShortcutBinding[];
}

export function useRailInspection<TEntry>({
  kind,
  sortedEntries,
  isolatedKey,
  highlighted,
  onIsolate,
  onFocus,
  onFitAll,
  onHighlightMatch,
  extraBindings = [],
}: UseRailInspectionOptions<TEntry>) {
  const [flashingKey, setFlashingKey] = useState<string | null>(null);
  const itemRefs = useRef<Map<string, HTMLDivElement>>(new Map());
  const onHighlightMatchRef = useRef(onHighlightMatch);
  onHighlightMatchRef.current = onHighlightMatch;

  useEffect(() => {
    if (!highlighted) return;
    onHighlightMatchRef.current?.();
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

  const currentIndex = isolatedKey
    ? sortedEntries.findIndex(([key]) => key === isolatedKey)
    : -1;

  const step = (delta: -1 | 1) => {
    if (sortedEntries.length === 0) return;
    const nextIndex =
      currentIndex < 0
        ? delta > 0
          ? 0
          : sortedEntries.length - 1
        : stepInspectionCursor(currentIndex, sortedEntries.length, delta);
    if (nextIndex === null) return;
    const [nextKey] = sortedEntries[nextIndex];
    onIsolate(nextKey);
    onFocus(nextKey);
    window.requestAnimationFrame(() => {
      itemRefs.current.get(nextKey)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    });
  };

  const showAll = () => {
    onIsolate(null);
    onFitAll();
  };

  const setItemRef = (key: string, element: HTMLDivElement | null) => {
    if (element) itemRefs.current.set(key, element);
    else itemRefs.current.delete(key);
  };

  const bindings: KeyboardShortcutBinding[] = [
    { key: 'ArrowUp', label: '上一条', category: '地图巡检', onTrigger: () => step(-1) },
    { key: 'ArrowLeft', label: '上一条', category: '地图巡检', onTrigger: () => step(-1) },
    { key: 'ArrowDown', label: '下一条', category: '地图巡检', onTrigger: () => step(1) },
    { key: 'ArrowRight', label: '下一条', category: '地图巡检', onTrigger: () => step(1) },
    ...(isolatedKey !== null
      ? [{ key: 'Escape', label: '恢复显示全部', category: '地图巡检', onTrigger: showAll }]
      : []),
    { key: 'PageUp', label: '上一页', category: '地图巡检', onTrigger: () => void stepPage(kind, -1) },
    { key: 'PageDown', label: '下一页', category: '地图巡检', onTrigger: () => void stepPage(kind, 1) },
    ...extraBindings,
  ];

  return {
    currentIndex,
    flashingKey,
    setItemRef,
    step,
    showAll,
    bindings,
  };
}
