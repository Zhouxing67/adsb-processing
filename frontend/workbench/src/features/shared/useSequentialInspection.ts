import { shortcut } from './inspectionShortcuts';
import { useLayoutEffect } from 'react';
import { getHotkeyManager, useHotkeys } from '@tanstack/react-hotkeys';

interface UseSequentialInspectionOptions {
  count: number;
  cursor: number;
  active: boolean;
  category: string;
  onSelect(index: number): void;
  onExit(): void;
}

/** Shared sequential cursor + inspection-scope keyboard navigation for topology & diagnostic reviews. */
export function useSequentialInspection({
  count,
  cursor,
  active,
  category,
  onSelect,
  onExit,
}: UseSequentialInspectionOptions) {
  const safeCursor = Math.max(0, Math.min(cursor, count - 1));
  const canPrev = safeCursor > 0;
  const canNext = safeCursor + 1 < count;
  const stepPrev = () => { if (canPrev) onSelect(safeCursor - 1); };
  const stepNext = () => { if (canNext) onSelect(safeCursor + 1); };

  useLayoutEffect(() => {
    if (active) return getHotkeyManager().activateScope(category, { exclusive: { allow: ['global'] } });
  }, [active, category]);
  useHotkeys(active ? [
    shortcut('previous', stepPrev, canPrev),
    shortcut('next', stepNext, canNext),
    shortcut('back', onExit),
  ] : [], { scope: category });

  return { safeCursor, canPrev, canNext, stepPrev, stepNext };
}
