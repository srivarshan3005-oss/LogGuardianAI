import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.js'],
    // Live integration tests need a running backend; run them with `npm run test:live` (see MARKETPLACE_GUIDE.md).
    exclude: ['**/node_modules/**', '**/dist/**', '**/*.live.test.js'],
  },
})
