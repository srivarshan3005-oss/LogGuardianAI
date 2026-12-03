import { defineConfig } from 'vite'

// Opt-in live integration run: real marketplaceService + axios against a running backend (see MARKETPLACE_GUIDE.md, "Live verification").
export default defineConfig({
  test: {
    environment: 'jsdom',
    environmentOptions: { jsdom: { url: 'http://localhost:5173' } },   // an origin the backend CORS policy allows
    globals: true,
    include: ['src/**/*.live.test.js'],
    testTimeout: 120000,
    fileParallelism: false,
  },
})
