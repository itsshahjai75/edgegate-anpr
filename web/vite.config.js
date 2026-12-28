import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
let centralVersion = { version: '2.1.8', build_date: '2026-12-28' };
try {
  const versionPath = path.resolve(__dirname, '..', 'VERSION.json');
  centralVersion = JSON.parse(fs.readFileSync(versionPath, 'utf-8'));
} catch {
  // fallback to local defaults if root VERSION.json absent
}

export default defineConfig({
  plugins: [react()],
  define: {
    __APP_VERSION__: JSON.stringify(String(centralVersion.version || '2.1.8')),
    __BUILD_DATE__: JSON.stringify(String(centralVersion.build_date || '2026-12-28')),
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/auth': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/health': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/ws': {
        target: 'ws://127.0.0.1:8000',
        ws: true,
      },
    },
  },
});
