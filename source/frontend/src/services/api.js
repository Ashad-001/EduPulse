import axios from 'axios'
import { createSession } from './authSession'
import { DEMO_MODE } from '../demoMode'

const normalizeBaseUrl = url => {
  if (!url) return '/api'
  const trimmed = url.trim().replace(/\/+$/, '')
  return /\/api(\/|$)/.test(trimmed) ? trimmed : `${trimmed}/api`
}
const baseURL = DEMO_MODE ? '/api' : normalizeBaseUrl(import.meta.env.VITE_API_URL)
const api = axios.create({ baseURL, withCredentials: false })
// Removing legacy values is the only storage operation. Access stays in memory.
const storage = name => { try { return window[name] } catch { return null } }
export const session = createSession(storage('localStorage'), storage('sessionStorage'))
const channel = typeof BroadcastChannel === 'function' ? new BroadcastChannel('edupulse-session') : null
const notify = action => channel?.postMessage({ action }) // Never tokens or profiles.
channel?.addEventListener('message', ({data}) => {
  if (!['login','logout'].includes(data?.action)) return
  session.clear()
  window.dispatchEvent(new CustomEvent('sgp:session-changed', {detail:data.action}))
})
const aborted = () => Object.assign(new Error('Session changed.'), {name:'AbortError'})
const cookiePaths = new Set(['/auth/login/','/auth/token/refresh/','/auth/logout/'])
const transport = axios.create({ baseURL, withCredentials: true, timeout: 30000 })

// The lock includes CSRF acquisition and the entire Set-Cookie response. JS epoch
// checks alone cannot prevent a stale response from changing an HttpOnly cookie.
async function cookieOperation(config) {
  if (!navigator.locks) throw new Error('Secure sessions require a browser with Web Locks support.')
  if (config.url === '/auth/logout/') notify('logout')
  return navigator.locks.request('edupulse-cookie-session', async () => {
    if (config.sessionEpoch !== undefined && !session.current(config.sessionEpoch)) throw aborted()
    const {data} = await transport.get('/auth/csrf/')
    if (config.sessionEpoch !== undefined && !session.current(config.sessionEpoch)) throw aborted()
    const response = await transport.request({...config, adapter: undefined, withCredentials:true,
      headers:{...config.headers, 'X-CSRFToken':data.csrfToken}})
    if (config.url === '/auth/login/') notify('login')
    if (config.url === '/auth/logout/') notify('logout')
    return response
  })
}
api.interceptors.request.use(config => {
  if (cookiePaths.has(config.url)) {
    config.skipAuth = true
    config.adapter = cookieOperation
  } else if (!config.skipAuth) {
    if (config.sessionEpoch !== undefined && !session.current(config.sessionEpoch)) throw aborted()
    config.sessionEpoch = session.epoch()
    config.sentAccess = session.tokens().access
    if (config.sentAccess) config.headers.Authorization = `Bearer ${config.sentAccess}`
  }
  return config
})
api.interceptors.response.use(response => {
  if (!response.config.skipAuth && !session.current(response.config.sessionEpoch)) throw aborted()
  return response
}, async error => {
  const config=error.config
  if (config?.skipAuth || !session.current(config?.sessionEpoch)) throw error
  // Bounded previews must stop at the first failure, without refresh or replay.
  if (config?.suppressAuthRetry === true) throw error
  if (error.response?.status === 401 && !config._retry) {
    config._retry = true
    try {
      const access = config.sentAccess !== session.tokens().access && session.tokens().access ? session.tokens().access :
        await session.refresh(config.sessionEpoch, async () => {
          const {data}=await api.post('/auth/token/refresh/',{}, {skipAuth:true,sessionEpoch:config.sessionEpoch})
          return data.access
        })
      if (!session.current(config.sessionEpoch)) throw aborted()
      // Never automatically repeat writes: the caller must reconcile and retry.
      if (!['get','head','options'].includes(config.method?.toLowerCase())) throw error
      config.headers.Authorization = `Bearer ${access}`
      return api.request(config)
    } catch (refreshError) {
      if (refreshError !== error && session.current(config.sessionEpoch)) {
        session.clear()
        window.dispatchEvent(new Event('sgp:session-expired'))
      }
      throw refreshError
    }
  }
  if (error.response?.status === 401) {
    session.clear()
    window.dispatchEvent(new Event('sgp:session-expired'))
  }
  throw error
})
export default api
