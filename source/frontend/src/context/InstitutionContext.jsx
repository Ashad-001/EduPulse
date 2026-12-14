import { createContext, useContext, useEffect, useMemo, useSyncExternalStore } from 'react'
import useAuth from '../hooks/useAuth'
import institutionService from '../services/institutions'
import { createInstitutionStore, emptyInstitutionState } from './institutionStore'

const InstitutionContext = createContext(null)
const EMPTY = emptyInstitutionState()

export function InstitutionProvider({ children }) {
  const { user, isAuthenticated, isLoading } = useAuth()
  const store = useMemo(() => createInstitutionStore(institutionService), [])
  const snapshot = useSyncExternalStore(store.subscribe, store.getSnapshot)
  const owner = user?.id
  useEffect(() => {
    if (!isLoading && isAuthenticated) store.start(owner)
    else store.reset()
    return () => store.reset()
  }, [store, owner, isLoading, isAuthenticated])
  useEffect(() => {
    const clear = () => store.reset()
    window.addEventListener('sgp:session-expired', clear)
    return () => window.removeEventListener('sgp:session-expired', clear)
  }, [store])
  // Mask old-owner data during render, before effect cleanup runs on logout.
  const state = !isLoading && isAuthenticated && snapshot.owner === owner ? snapshot : EMPTY
  const value = useMemo(() => ({ ...state, loadPage: store.loadPage, select: store.select, clearSelection: store.clearSelection, invalidateAccess: store.invalidateAccess }), [state, store])
  return <InstitutionContext.Provider value={value}>{children}</InstitutionContext.Provider>
}

export default function useInstitutions() {
  const context = useContext(InstitutionContext)
  if (!context) throw new Error('Institution context is unavailable')
  return context
}
