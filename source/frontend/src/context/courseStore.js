const section = () => ({ page: null, status: 'idle', error: null })
const empty = () => ({ scope: null, role: null, offering: null, term: null, termError: null, status: 'idle', error: null, assignments: section(), enrollments: section() })
const scopeError = error => [401, 403, 404].includes(error.response?.status)

// Read-side course state only. This store neither provisions academic records nor
// assumes which SIS/LMS supplied them. All access is rechecked by existing APIs.
export function createCourseStore(api, onAccessLost = () => {}) {
  let state = empty(), config, epoch = 0, controller
  const controllers = {}, versions = { assignments: 0, enrollments: 0 }, requested = { assignments: 1, enrollments: 1 }
  const listeners = new Set()
  const set = patch => { state = { ...state, ...patch }; listeners.forEach(fn => fn()) }
  const cancel = () => {
    epoch++; controller?.abort()
    for (const kind of ['assignments', 'enrollments']) { controllers[kind]?.abort(); versions[kind]++ }
  }
  const loseAccess = () => { store.reset(); set({ status: 'access-lost' }); onAccessLost() }
  const store = {
    subscribe: fn => { listeners.add(fn); return () => listeners.delete(fn) },
    getSnapshot: () => state,
    reset() {
      cancel(); config = null; requested.assignments = 1; requested.enrollments = 1
      state = empty(); listeners.forEach(fn => fn())
    },
    async start(key, scope) {
      if (state.scope === key) return
      store.reset()
      if (!['institution_admin', 'teacher', 'student'].includes(scope?.role) || ['institution', 'offering', 'membership'].some(field => !Number.isSafeInteger(scope[field]) || scope[field] < 1)) return
      config = { institution: scope.institution, offering: scope.offering, membership: scope.membership, role: scope.role }
      set({ scope: key, role: scope.role }); await store.refresh()
    },
    suspend() {
      cancel()
      const { scope, role } = state
      state = { ...empty(), scope, role }; listeners.forEach(fn => fn())
    },
    async refresh() {
      if (!config || !state.scope) return false
      cancel(); controller = new AbortController()
      const version = epoch, signal = controller.signal, scope = config
      set({ offering: null, term: null, termError: null, status: 'loading', error: null, assignments: section(), enrollments: section() })
      const current = () => epoch === version && !signal.aborted
      try {
        const offering = await api.offering(scope, { signal })
        if (!current()) return false
        let term = null, termError = null
        try { term = await api.term(scope, offering.academic_term, { signal }) }
        catch (error) { if (scopeError(error)) throw error; termError = 'Academic term information is unavailable. Refresh to retry.' }
        if (!current()) return false
        let proof = null
        if (scope.role !== 'institution_admin') {
          const kind = scope.role === 'teacher' ? 'assignments' : 'enrollments'
          proof = await api.list(kind, scope, 1, { signal })
          if (!current()) return false
          if (proof.count === 0) { loseAccess(); return false }
          requested[kind] = 1
        }
        set({ offering, term, termError, status: 'ready', ...(proof ? { [scope.role === 'teacher' ? 'assignments' : 'enrollments']: { page: proof, status: 'ready', error: null } } : {}) })
        if (scope.role === 'institution_admin') await Promise.all([store.loadPage('assignments'), store.loadPage('enrollments')])
        else if (scope.role === 'teacher') await store.loadPage('enrollments')
        return current()
      } catch (error) {
        if (!current()) return false
        if (scopeError(error)) { loseAccess(); return false }
        set({ offering: null, term: null, status: 'error', error: 'This course workspace could not be verified. Retry to load current authorized records.', assignments: section(), enrollments: section() })
        return false
      }
    },
    async loadPage(kind, number = requested[kind]) {
      if (!config || state.status !== 'ready' || !['assignments', 'enrollments'].includes(kind) || kind === 'assignments' && config.role === 'student') return false
      requested[kind] = number; controllers[kind]?.abort(); controllers[kind] = new AbortController()
      const version = ++versions[kind], currentEpoch = epoch, signal = controllers[kind].signal, scope = config
      const current = () => currentEpoch === epoch && version === versions[kind] && !signal.aborted
      set({ [kind]: { page: null, status: 'loading', error: null } })
      try {
        // An empty filtered roster alone cannot distinguish no students from a
        // revoked assignment. Recheck the offering before every page request.
        await api.offering(scope, { signal })
        if (!current()) return false
        const page = await api.list(kind, scope, number, { signal })
        if (!current()) return false
        if ((scope.role === 'student' || scope.role === 'teacher' && kind === 'assignments') && page.count === 0) { loseAccess(); return false }
        set({ [kind]: { page, status: 'ready', error: null } }); return true
      } catch (error) {
        if (!current()) return false
        if (scopeError(error)) { loseAccess(); return false }
        set({ [kind]: { page: null, status: 'error', error: 'These records are unavailable. Retry this page to check current access.' } }); return false
      }
    }
  }
  return store
}
