import { StrictMode } from 'react';
import { IconContext } from '@phosphor-icons/react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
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

queryClient.setQueryDefaults(flightQueryKeys.geometries(), { gcTime: Infinity });
queryClient.setQueryDefaults(routeQueryKeys.geometries(), { gcTime: Infinity });

createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <IconContext.Provider value={{ weight: 'regular' }}>
        <App />
      </IconContext.Provider>
    </QueryClientProvider>
  </StrictMode>,
);
