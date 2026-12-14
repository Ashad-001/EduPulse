import { join } from 'node:path'
import { pathToFileURL } from 'node:url'
const [root, mode] = process.argv.slice(2)
const frontend = join(root, 'frontend')
const { build, createServer, preview } = await import(pathToFileURL(join(frontend,'node_modules/vite/dist/node/index.js')).href)
for (const flag of ['AWARD_ADMIN_V2','AWARD_VISUAL_FREEZE','V3_TEACHER','V3_STUDENT','V3_ASSISTANT','AWARD_SCHEDULE'])
  process.env['VITE_EDUPULSE_' + flag] = '1'
process.env.VITE_EDUPULSE_ADMIN_REVIEW = '1'
const config = {
  root: frontend,
  mode: 'award',
  configFile: join(frontend, 'vite.config.js'),
}
const proxy = { '/api': { target: 'http://127.0.0.1:18061', changeOrigin: false } }
const listener = { host: '127.0.0.1', port: mode === 'profile-development' ? 15362 : 15361, strictPort: true, proxy }
if (mode === 'production') {
  const outDir = join(root, '.rehearsal', 'ep030d-synthetic-build')
  if (process.env.EP030D_REUSE_BUILD !== '1') {
    await build({ ...config, build: { outDir, emptyOutDir: true } })
  }
  await preview({ ...config, build: { outDir }, preview: listener })
} else {
  const server = await createServer({ ...config, cacheDir: join(root, '.rehearsal', 'vite-cache-ep030c'), server: listener })
  await server.listen()
}
console.log('Synthetic frontend listening on 127.0.0.1:' + listener.port + ' (' + (mode || 'development') + ')')
