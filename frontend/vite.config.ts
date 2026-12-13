import { fileURLToPath, URL } from 'node:url'

import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

// Backend runs on :8000 without the /api prefix; in production Caddy does the same rewrite.
const backend = process.env.VITE_BACKEND_URL ?? 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: backend,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
  build: {
    rollupOptions: {
      output: {
        // Keep the two big vendor trees in their own chunks so the app code can
        // be cached independently and no single chunk exceeds the warning limit.
        manualChunks(id) {
          if (!id.includes('node_modules')) {
            return undefined
          }
          if (id.includes('element-plus')) {
            return 'element-plus'
          }
          if (
            id.includes('vue-router') ||
            id.includes('pinia') ||
            id.includes('/vue/') ||
            id.includes('@vue/')
          ) {
            return 'vue-vendor'
          }
          if (id.includes('openapi-fetch')) {
            return 'openapi-fetch'
          }
          return undefined
        },
      },
    },
    // The full Element Plus bundle is a single ~1 MB vendor chunk (about 320 kB
    // gzipped); the default 500 kB warning is pure noise for this known vendor
    // chunk, while app chunks stay far below it.
    chunkSizeWarningLimit: 1024,
  },
})
