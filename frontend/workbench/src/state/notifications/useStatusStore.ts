import { create } from 'zustand';

interface StatusState {
  status: string;
  error: string;
  setStatus(value: string): void;
  setError(value: string): void;
  clearError(): void;
}

export const useStatusStore = create<StatusState>(set => ({
  status: '正在载入工作台…',
  error: '',
  setStatus: value => set(state => (state.status === value && state.error === '' ? state : { status: value, error: '' })),
  setError: value => set(state => (state.error === value ? state : { error: value })),
  clearError: () => set(state => (state.error === '' ? state : { error: '' })),
}));

export function showStatus(value: string) { useStatusStore.getState().setStatus(value); }
export function showError(value: string) { useStatusStore.getState().setError(value); }
export function clearError() { useStatusStore.getState().clearError(); }
