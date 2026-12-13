import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { loadEnv } from 'vite'
import { defineConfig } from 'vitest/config'

// The same `.env` at the repository root configures backend, Docker and this dev server.
const env = { ...loadEnv('', '..', ''), ...process.env }
const backend = env.BACKEND_URL ?? `http://127.0.0.1:${env.BACKEND_PORT ?? 8000}`
const server = {
  host: env.HOST ?? '127.0.0.1',
  port: Number(env.FRONTEND_PORT ?? 3000),
  strictPort: true,
  proxy: { '/api': backend },
}

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server,
  preview: server,
  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: './src/test/setup.ts',
    testTimeout: 40_000,
    css: false,
  },
})
