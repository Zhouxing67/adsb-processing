import { resolve } from 'node:path';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [tailwindcss()],
  resolve: {
    alias: {
      '@': resolve(__dirname, 'src'),
    },
  },
  server: {
    proxy: { '/api': 'http://127.0.0.1:8765' },
  },
  build: {
    target: 'es2022',
    outDir: '../../src/airport_workbench/web_dist',
    emptyOutDir: true,
    rollupOptions: {
      output: {
        manualChunks(id) {
          // Keep the shared dynamic-import helper out of the on-demand WebGL chunk.
          if (id.includes('vite/preload-helper')) return 'ui-runtime';
          if (/\/node_modules\/(?:react|react-dom|scheduler|@radix-ui\/[^/]+)\//.test(id)) {
            return 'ui-runtime';
          }
          if (/\/node_modules\/@(?:deck|luma|loaders)\.gl\//.test(id)) return 'webgl-runtime';
        },
      },
    },
  },
});
