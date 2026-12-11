import { createContext, useContext } from 'react';
import type { GraphPostInput, GraphPostPath, GraphPostResponse } from '@/api/client';

export interface SurfaceEditing {
  busy: boolean;
  runGraphCommand<P extends GraphPostPath>(path: P, body?: GraphPostInput<P>): Promise<GraphPostResponse<P> | null>;
}
export const SurfaceEditingContext = createContext<SurfaceEditing | null>(null);
export const useSurfaceEditing = () => useContext(SurfaceEditingContext);
