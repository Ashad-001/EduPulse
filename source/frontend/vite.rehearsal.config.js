import awardConfig from './vite.config.js'

// This separate launch configuration is never watched by the preserved Award process.
export default function rehearsalConfig(environment) {
  const config = awardConfig({ ...environment, mode: 'award' })
  return {
    ...config,
    cacheDir: 'node_modules/.vite-award-rehearsal',
    plugins: [...config.plugins, {
      name: 'award-rehearsal-label',
      transformIndexHtml() {
        return [
          { tag: 'style', children: '.demo-indicator:not(#award-rehearsal-banner){visibility:hidden}' },
          { tag: 'div', attrs: { id: 'award-rehearsal-banner', class: 'demo-indicator', role: 'note' },
            children: 'AWARD REHEARSAL · FICTIONAL DATA', injectTo: 'body-prepend' },
        ]
      },
    }],
    define: { ...config.define, 'import.meta.env.VITE_EDUPULSE_AWARD_SYNC': JSON.stringify('1') },
    server: {
      ...config.server,
      port: 5264,
      proxy: { '/api': { target: 'http://127.0.0.1:8064', changeOrigin: false } },
    },
  }
}
