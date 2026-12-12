import { StrictMode } from 'react';
import { IconContext } from '@phosphor-icons/react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { api } from './api/client';
import { flightQueryKeys } from './api/flightQueries';
import { routeQueryKeys } from './api/routeQueries';
import './styles/index.css';
import { App } from './app/App';

const root = document.getElementById('root');
if (!root) throw new Error('React root is missing');

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      retry: false,
      refetchOnWindowFocus: false,
    },
  },
});

queryClient.setQueryDefaults(flightQueryKeys.geometries(), {
  gcTime: 5 * 60_000,
  queryFn: ({ queryKey, signal }) => api.geometry(String(queryKey[2]), signal),
});
queryClient.setQueryDefaults(routeQueryKeys.geometries(), {
  gcTime: 5 * 60_000,
  queryFn: ({ queryKey, signal }) => api.routeGeometry(String(queryKey[2]), signal),
});

createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <IconContext.Provider value={{ weight: 'regular' }}>
        <App />
      </IconContext.Provider>
    </QueryClientProvider>
  </StrictMode>,
);
