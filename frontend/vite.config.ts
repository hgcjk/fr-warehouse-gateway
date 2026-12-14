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
    rolldownOptions: {
      output: {
        // Split vendor code so app chunks cache independently and no chunk
        // exceeds the default 500 kB warning. Higher-priority groups claim
        // their modules first; otherwise the Element Plus group would pull its
        // whole dependency tree (Vue included) into a single chunk.
        codeSplitting: {
          groups: [
            {
              name: 'vue-vendor',
              test: /[\\/]node_modules[\\/](vue|@vue|vue-router|pinia)[\\/]/,
              priority: 30,
            },
            {
              name: 'openapi-fetch',
              test: /[\\/]node_modules[\\/]openapi-fetch[\\/]/,
              priority: 30,
            },
            {
              name: 'element-plus-deps',
              test: /[\\/]node_modules[\\/](lodash-es|lodash|lodash-unified|dayjs|@popperjs|@floating-ui|@ctrl|async-validator|@vueuse|memoize-one|normalize-wheel-es|@element-plus)[\\/]/,
              priority: 20,
            },
            {
              name: 'element-plus',
              test: /[\\/]node_modules[\\/]element-plus[\\/]/,
              priority: 10,
            },
          ],
        },
      },
    },
  },
})
