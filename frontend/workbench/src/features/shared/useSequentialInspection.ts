import { useKeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';

export function clampInspectionCursor(cursor: number, count: number): number {
  if (count <= 0) return 0;
  return Math.max(0, Math.min(cursor, count - 1));
}

export function stepInspectionCursor(cursor: number, count: number, delta: -1 | 1, wrap = false): number | null {
  if (count <= 0) return null;
  const current = clampInspectionCursor(cursor, count);
  const next = current + delta;
  if (next >= 0 && next < count) return next;
  if (!wrap) return null;
  return (next + count) % count;
}

export interface UseSequentialInspectionOptions {
  count: number;
  cursor: number;
  active: boolean;
  wrap?: boolean;
  category?: string;
  onSelect(index: number): void;
  onExit(): void;
}

/** Shared sequential cursor + inspection-scope keyboard navigation for topology & diagnostic reviews. */
export function useSequentialInspection({
  count,
  cursor,
  active,
  wrap = false,
  category = '拓扑巡检',
  onSelect,
  onExit,
}: UseSequentialInspectionOptions) {
  const safeCursor = clampInspectionCursor(cursor, count);
  const prevTarget = stepInspectionCursor(safeCursor, count, -1, wrap);
  const nextTarget = stepInspectionCursor(safeCursor, count, 1, wrap);

  const stepPrev = () => {
    if (prevTarget !== null) onSelect(prevTarget);
  };
  const stepNext = () => {
    if (nextTarget !== null) onSelect(nextTarget);
  };

  useKeyboardShortcuts(
    [
      ...(prevTarget !== null
        ? [
            { key: 'ArrowUp', label: '上一项', category, onTrigger: stepPrev },
            { key: 'ArrowLeft', label: '上一项', category, onTrigger: stepPrev },
          ]
        : []),
      ...(nextTarget !== null
        ? [
            { key: 'ArrowDown', label: '下一项', category, onTrigger: stepNext },
            { key: 'ArrowRight', label: '下一项', category, onTrigger: stepNext },
          ]
        : []),
      { key: 'Escape', label: '退出巡检', category, onTrigger: onExit },
    ],
    { scope: 'inspection', enabled: active },
  );

  return {
    safeCursor,
    canPrev: prevTarget !== null,
    canNext: nextTarget !== null,
    stepPrev,
    stepNext,
  };
}
