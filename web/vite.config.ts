import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [vue()],
  server: {
    proxy: {
      '/plans': 'http://localhost:8000',
      '/health': 'http://localhost:8000',
    },
  },
})
