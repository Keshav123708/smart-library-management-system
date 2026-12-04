import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const backend = env.VITE_BACKEND_URL || 'http://127.0.0.1:8000';
  return {
    plugins: [react()],
    server: {
      host: true,
      port: 5173,
      // In development the React app calls /api/* and Vite forwards it to Django.
      proxy: {
        '/api': { target: backend, changeOrigin: true },
        '/ws': { target: backend.replace(/^http/, 'ws'), ws: true, changeOrigin: true },
        '/admin': { target: backend, changeOrigin: true },
        '/static': { target: backend, changeOrigin: true },
      },
    },
    preview: { port: 4173, proxy: { '/api': { target: backend, changeOrigin: true } } },
  };
});
