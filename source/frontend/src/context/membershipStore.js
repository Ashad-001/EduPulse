import { membershipPayload, NO_ELIGIBLE_ACCOUNT, usernameError } from '../services/membershipData.js'

const empty = () => ({ scope: null, page: null, status: 'idle', error: null, dialog: null, notice: null })
const addDialog = () => ({ kind: 'add', username: '', account: null, role: '', identifier: '', pending: null, error: null, fields: {}, reconcile: false })
const fieldErrors = error => Object.fromEntries(['user', 'institutional_role', 'student_identifier', 'non_field_errors'].flatMap(key => {
  const value = error.response?.data?.[key]
  const message = Array.isArray(value) ? value.filter(item => typeof item === 'string').join(' ') : typeof value === 'string' ? value : ''
  return message ? [[key, message.slice(0, 400)]] : []
}))

// Scoped, in-memory state only. Axios retains sole responsibility for authentication.
export function createMembershipStore(api, onAccessLost = () => {}) {
  let state = empty(), institutionId, generation = 0, listVersion = 0, lookupVersion = 0, requestedPage = 1
  let listController, lookupController
  const listeners = new Set()
  const set = patch => { state = { ...state, ...patch }; listeners.forEach(fn => fn()) }
  const dialog = patch => set({ dialog: { ...state.dialog, ...patch } })
  const cancelLookup = () => { lookupVersion++; lookupController?.abort() }
  const accessError = (error, isLookup = false) => [401, 403, ...(isLookup ? [] : [404])].includes(error.response?.status)
  const loseAccess = () => { store.reset(); onAccessLost() }
  const store = {
    subscribe: fn => { listeners.add(fn); return () => listeners.delete(fn) },
    getSnapshot: () => state,
    reset() {
      generation++; listVersion++; cancelLookup(); listController?.abort(); institutionId = null; requestedPage = 1
      state = empty(); listeners.forEach(fn => fn())
    },
    async start(scope, id) {
      if (state.scope === scope) return
      store.reset(); institutionId = id; set({ scope }); await store.loadPage(1)
    },
    async loadPage(number = requestedPage) {
      if (!state.scope) return false
      requestedPage = number; listController?.abort(); listController = new AbortController()
      const version = ++listVersion, epoch = generation, signal = listController.signal
      set({ page: null, status: 'loading', error: null })
      try {
        const page = await api.list(institutionId, number, { signal })
        if (epoch !== generation || version !== listVersion || signal.aborted) return false
        set({ page, status: 'ready' }); return true
      } catch (error) {
        if (epoch !== generation || version !== listVersion || signal.aborted) return false
        if (accessError(error)) { loseAccess(); return false }
        set({ status: 'error', error: 'Members could not be loaded. Retry to check the current list.' }); return false
      }
    },
    openAdd() { if (state.scope && !state.dialog) set({ dialog: addDialog(), notice: null }) },
    openDeactivate(member) { if (state.scope && !state.dialog && member.status === 'active' && state.page?.results.some(row => row.id === member.id)) set({ dialog: { kind: 'deactivate', member, pending: null, error: null, fields: {}, reconcile: false }, notice: null }) },
    closeDialog() {
      if (state.dialog?.pending === 'write' || state.dialog?.pending === 'reconcile' || state.dialog?.reconcile) return false
      cancelLookup(); set({ dialog: null }); return true
    },
    editUsername(username) {
      if (state.dialog?.kind !== 'add' || state.dialog.pending === 'write' || state.dialog.reconcile) return
      cancelLookup(); dialog({ username, account: null, role: '', identifier: '', error: null, fields: {}, pending: null })
    },
    chooseRole(role) { if (state.dialog?.account && !state.dialog.pending && !state.dialog.reconcile && ['teacher', 'student'].includes(role)) dialog({ role, identifier: '', error: null, fields: {} }) },
    editIdentifier(identifier) { if (state.dialog?.role === 'student' && !state.dialog.pending && !state.dialog.reconcile) dialog({ identifier, error: null, fields: {} }) },
    async lookup() {
      const d = state.dialog
      if (d?.kind !== 'add' || d.pending || d.reconcile) return
      const error = usernameError(d.username)
      if (error) { dialog({ error, fields: { username: error } }); return }
      cancelLookup(); lookupController = new AbortController()
      const version = lookupVersion, epoch = generation, signal = lookupController.signal
      dialog({ pending: 'lookup', error: null, fields: {}, account: null })
      try {
        const account = await api.lookup(institutionId, d.username.trim(), { signal })
        if (epoch !== generation || version !== lookupVersion || signal.aborted) return
        dialog({ account, pending: null })
      } catch (error) {
        if (epoch !== generation || version !== lookupVersion || signal.aborted) return
        if (accessError(error, true)) { loseAccess(); return }
        dialog({ pending: null, error: error.response?.status === 404 ? NO_ELIGIBLE_ACCOUNT : 'Account lookup failed. Check your connection and try again.' })
      }
    },
    async create() {
      const d = state.dialog
      if (d?.kind !== 'add' || d.pending || d.reconcile) return
      let payload
      try { payload = membershipPayload(d.account, d.role, d.identifier) }
      catch (error) { dialog({ error: error.message, fields: { [d.account && d.role === 'student' ? 'student_identifier' : 'institutional_role']: error.message } }); return }
      await write(() => api.create(institutionId, payload), 'Member added. The current list has been requested.')
    },
    async deactivate() {
      const d = state.dialog
      if (d?.kind !== 'deactivate' || d.pending || d.reconcile) return
      await write(() => api.deactivate(institutionId, d.member.id), 'Membership deactivated. Historical information is retained.')
    },
    async reconcile() {
      if (!state.dialog?.reconcile || state.dialog.pending) return
      const epoch = generation, kind = state.dialog.kind
      dialog({ pending: 'reconcile' })
      const refreshed = await store.loadPage()
      if (epoch !== generation || !state.dialog) return
      if (!refreshed) { dialog({ pending: null, error: 'The result is still unverified. Refresh the current list before another submission.' }); return }
      if (kind === 'add') {
        set({ dialog: { ...addDialog(), username: state.dialog.username, error: 'List refreshed. Find the account again to check current eligibility before submitting.' } })
      } else set({ dialog: null, notice: 'List refreshed. Check the current membership status before any further action.' })
    }
  }
  async function write(request, notice) {
    const epoch = generation, kind = state.dialog.kind
    dialog({ pending: 'write', error: null, fields: {} })
    try {
      await request()
      if (epoch !== generation) return
      set({ dialog: null, notice })
      await store.loadPage()
    } catch (error) {
      if (epoch !== generation) return
      if (accessError(error)) { loseAccess(); return }
      const status = error.response?.status
      if (status === 400) {
        const fields = fieldErrors(error)
        if (kind === 'add' && fields.user) {
          dialog({ pending: null, account: null, reconcile: true, fields: {}, error: 'Account eligibility changed. Refresh the list and find the account again before retrying.' })
          return
        }
        dialog({ pending: null, fields, error: fields.non_field_errors || fields.user || (kind === 'deactivate' ? 'Membership could not be deactivated. The last usable administrator must remain active.' : 'Membership could not be added. Check the highlighted fields.') })
      } else if (status === 409 && kind === 'deactivate') {
        dialog({ pending: null, error: 'Membership could not be deactivated. Its state may have changed, or the last usable administrator is protected.' })
      } else {
        dialog({ pending: null, reconcile: true, account: null, error: status === 409 ? 'Membership state changed. Refresh the list and eligibility before retrying.' : 'The server result is unverified. Refresh the list before another submission; the operation may already have completed.' })
      }
    }
  }
  return store
}
