import config from './source/frontend/vite.config.js'

export default (args) => {
  const current = config({ ...args, mode: 'award' })
  return {
    ...current,
    server: {
      ...current.server,
      port: 15274,
      host: '127.0.0.1',
      strictPort: true,
      proxy: { '/api': { target: 'http://127.0.0.1:18074', changeOrigin: false } },
    },
  }
}

