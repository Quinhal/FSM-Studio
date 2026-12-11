import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [react()],
  cacheDir: '../.cache/vite',
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': process.env.FSM_API_TARGET ?? 'http://127.0.0.1:8000',
      '^/fsm2026(?:\\?|$)': process.env.FSM_API_TARGET ?? 'http://127.0.0.1:8000',
    },
  },
  build: { outDir: '../.artifacts/frontend', emptyOutDir: true },
  test: {
    environment: 'jsdom',
    pool: 'threads',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    maxWorkers: 1,
    fileParallelism: false,
    clearMocks: true,
    restoreMocks: true,
  },
})
