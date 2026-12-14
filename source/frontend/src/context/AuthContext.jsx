import { createContext, useContext, useEffect, useMemo, useSyncExternalStore } from 'react'
import { useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import api, { session } from '../services/api'
import { createAuthStore } from '../services/authSession'

const AuthContext = createContext(null)
export function AuthProvider({ children }) {
  const navigate = useNavigate()
  const store = useMemo(() => createAuthStore({ client: api, session }), [])
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot)
  useEffect(() => { store.bootstrap() }, [store])
  useEffect(() => {
    const expire = () => { store.clear('expired'); navigate('/login', { replace: true, state: { expired: true } }) }
    const synchronize = event => {
      store.clear(); if (event.detail === 'login') store.bootstrap()
    }
    window.addEventListener('sgp:session-expired', expire)
    window.addEventListener('sgp:session-changed', synchronize)
    return () => { window.removeEventListener('sgp:session-expired', expire); window.removeEventListener('sgp:session-changed', synchronize) }
  }, [store, navigate])
  const value = useMemo(() => ({ ...state, isAuthenticated: Boolean(state.user), login: store.login, register: store.register,
    refreshProfile: store.refreshProfile, logout: async () => { try { await store.logout(); toast('Signed out') } catch { toast.error('Local session cleared. Server sign-out could not be confirmed; reconnect and sign out again.') } finally { navigate('/', { replace: true }) } } }), [state, store, navigate])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
export default function useAuthContext() {
  const context = useContext(AuthContext)
  if (!context) throw new Error('useAuth must be used within AuthProvider')
  return context
}
