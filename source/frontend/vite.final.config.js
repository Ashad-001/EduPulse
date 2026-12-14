import awardConfig from './vite.config.js'

export default function finalConfig(environment) {
  const config = awardConfig({ ...environment, mode: 'award' })
  const flags = Object.fromEntries(
    ['SYNC', 'ADMIN_V2', 'PAPER', 'MANAGEMENT', 'SCHEDULE', 'HISTORY_POLICY'].map(
      name => ['import.meta.env.VITE_EDUPULSE_AWARD_' + name, JSON.stringify('1')]
    )
  )
  return {
    ...config,
    cacheDir: 'node_modules/.vite-award-final',
    plugins: [...config.plugins, {
      name: 'award-final-label',
      transformIndexHtml() {
        return [
          { tag: 'style', children: '.demo-indicator:not(#award-final-banner){visibility:hidden}' },
          { tag: 'div', attrs: { id: 'award-final-banner', class: 'demo-indicator', role: 'note' },
            children: 'AWARD FINAL · FICTIONAL DATA', injectTo: 'body-prepend' },
        ]
      },
    }],
    define: {
      ...config.define,
      ...flags,
      'import.meta.env.VITE_EDUPULSE_AWARD_LOCAL_PAPER':
        JSON.stringify(environment.mode === 'award-final-live' ? '1' : '0'),
      'import.meta.env.VITE_EDUPULSE_AWARD_MOBILE_POLISH':
        JSON.stringify(environment.mode === 'award-final-live' ? '1' : '0'),
      'import.meta.env.VITE_EDUPULSE_AWARD_VISUAL_FREEZE':
        JSON.stringify(environment.mode === 'award-final-live' ? '1' : '0'),
    },
    server: {
      ...config.server, port: 5274,
      proxy: { '/api': { target: 'http://127.0.0.1:8074', changeOrigin: false } },
    },
  }
}
