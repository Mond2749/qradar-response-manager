import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '..', ['FRONTEND_PORT', 'BACKEND_PORT'])
  const target = process.env.API_PROXY_TARGET ?? `http://127.0.0.1:${env.BACKEND_PORT || 8000}`
  return {
    plugins: [react(), tailwindcss()],
    server: {
      host: '127.0.0.1',
      port: Number(env.FRONTEND_PORT || 5173),
      strictPort: true,
      proxy: { '/api': { target, changeOrigin: false } },
    },
  }
})
