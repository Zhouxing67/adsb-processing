import type { PageStepHandler, PageStepperKind } from './types';

const pageSteppers: Record<PageStepperKind, PageStepHandler | null> = { flights: null, routes: null };

export function registerPageStepper(kind: PageStepperKind, handler: PageStepHandler) {
  pageSteppers[kind] = handler;
  return () => {
    // A hidden duplicate panel must not unregister the active panel's handler.
    if (pageSteppers[kind] === handler) pageSteppers[kind] = null;
  };
}
export async function stepPage(kind: PageStepperKind, delta: -1 | 1) {
  await pageSteppers[kind]?.(delta);
}
