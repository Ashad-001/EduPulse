import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ command, mode, isPreview }) => {
  const award = mode === 'award' && !isPreview
  const demo = command === 'serve' && mode === 'demo' && !isPreview
  return {
    plugins: [react()],
    define: { 'import.meta.env.EDUPULSE_DEMO': JSON.stringify(demo), ...(award ? { 'import.meta.env.EDUPULSE_AWARD': 'true', 'import.meta.env.EDUPULSE_STUDENT_SHOWCASE': 'true', 'import.meta.env.VITE_API_URL': JSON.stringify('/api') } : {}) },
    server: {
      port: award ? 5254 : demo ? 5194 : 5173,
      ...(award ? { host: '127.0.0.1', strictPort: true } : {}),
      open: false,
      proxy: { '/api': { target: award ? 'http://127.0.0.1:8054' : demo ? 'http://127.0.0.1:8014' : 'http://127.0.0.1:8000', changeOrigin: false } }
    }
  }
})
