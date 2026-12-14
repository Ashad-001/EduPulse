// One scoped state machine shared by React and Node regression tests.
export const emptyInstitutionState = () => ({ owner: null, page: null, discoveryStatus: 'idle', discoveryError: null,
  requestedId: null, selected: null, overview: null, workspaceStatus: 'idle', workspaceError: null, notice: null })

export function createInstitutionStore(api) {
  let state = emptyInstitutionState()
  let discoveryVersion = 0, workspaceVersion = 0
  let discoveryController, workspaceController
  const listeners = new Set()
  const set = update => { state = { ...state, ...update }; listeners.forEach(listener => listener()) }
  const cancelWorkspace = () => { workspaceVersion++; workspaceController?.abort() }
  const store = {
    getSnapshot: () => state,
    subscribe: listener => { listeners.add(listener); return () => listeners.delete(listener) },
    reset() {
      discoveryVersion++; cancelWorkspace(); discoveryController?.abort()
      state = emptyInstitutionState(); listeners.forEach(listener => listener())
    },
    async start(owner) {
      if (state.owner === owner) return
      store.reset()
      if (!Number.isSafeInteger(owner) || owner < 1) return
      set({ owner }); await store.loadPage(1)
    },
    async loadPage(number = 1) {
      if (state.owner === null) return false
      discoveryController?.abort(); discoveryController = new AbortController()
      const version = ++discoveryVersion, signal = discoveryController.signal
      set({ page: null, discoveryStatus: 'loading', discoveryError: null })
      try {
        const page = await api.page(number, { signal })
        if (version !== discoveryVersion || signal.aborted) return false
        set({ page, discoveryStatus: 'ready' }); return true
      } catch {
        if (version !== discoveryVersion || signal.aborted) return false
        set({ page: null, discoveryStatus: 'error', discoveryError: 'Institutions could not be loaded. Please retry.' }); return false
      }
    },
    clearSelection() {
      cancelWorkspace()
      const notice = state.workspaceStatus === 'access-lost' ? state.notice : null
      set({ requestedId: null, selected: null, overview: null, workspaceStatus: 'idle', workspaceError: null, notice })
    },
    invalidateAccess() {
      if (state.owner === null) return
      cancelWorkspace()
      set({ selected: null, overview: null, workspaceStatus: 'access-lost', workspaceError: null,
        notice: 'Your institutional access changed. Choose from your current memberships.', page: null })
      store.loadPage(1)
    },
    async select(id, { background = false, expectedMembership } = {}) {
      if (state.owner === null) return false
      if (expectedMembership !== undefined &&
          (state.requestedId !== id || state.selected?.membership_id !== expectedMembership)) return false
      cancelWorkspace(); workspaceController = new AbortController()
      const version = workspaceVersion, signal = workspaceController.signal
      // Keep an open workspace usable during periodic revalidation. A failure or
      // changed membership still clears/replaces it before any further rendering.
      const retain = background && state.requestedId === id && state.workspaceStatus === 'ready'
      if (!retain) set({ requestedId: id, selected: null, overview: null, workspaceStatus: 'loading', workspaceError: null, notice: null })
      const current = () => version === workspaceVersion && !signal.aborted
      const loseAccess = async () => {
        if (!current()) return false
        set({ selected: null, overview: null, workspaceStatus: 'access-lost',
          notice: 'Your institutional access changed. Choose from your current memberships.', page: null })
        await store.loadPage(1)
        return false
      }
      try {
        const selected = await api.find(id, { signal })
        if (!current()) return false
        if (!selected) return await loseAccess()
        const overview = await api.overview(id, { signal })
        if (!current()) return false
        set({ selected, overview, workspaceStatus: 'ready' }); return true
      } catch (error) {
        if (!current()) return false
        if ([401, 403, 404].includes(error.response?.status)) return await loseAccess()
        set({ selected: null, overview: null, workspaceStatus: 'error', workspaceError: 'This workspace could not be loaded. Retry or choose another institution.' })
        return false
      }
    }
  }
  return store
}
