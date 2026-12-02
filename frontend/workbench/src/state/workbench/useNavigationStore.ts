import { create } from 'zustand';
import type { MainView } from './types';

export const useNavigationStore = create<{ view: MainView }>(() => ({ view: 'map' }));
export function navigateTo(view: MainView) { useNavigationStore.setState({ view }); }
