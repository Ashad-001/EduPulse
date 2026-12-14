const roles = {
  student: {
    title: 'Your learning dashboard', section: 'Your enrolled courses', directory: 'View my courses',
    empty: 'No active enrollments', guidance: 'Your courses will appear here when your institution records an active enrollment.',
  },
  teacher: {
    title: 'Your teaching dashboard', section: 'Your assigned courses', directory: 'View assigned courses',
    empty: 'No current teaching assignments', guidance: 'Assigned courses will appear here when your institution records a current teaching assignment.',
  },
  institution_admin: { title: 'Institution dashboard', section: 'Institution operations' },
}

export function dashboardPresentation(role) {
  return Object.hasOwn(roles, role) ? roles[role] : null
}

export function createInstitutionDashboardService({ academics, courses, memberships }) {
  return async function load(scope, signal) {
    const { institution, membership, role } = scope
    if (!dashboardPresentation(role) || ![institution, membership].every(id => Number.isSafeInteger(id) && id > 0)) {
      throw new Error('Invalid institutional dashboard scope.')
    }
    const deadline = AbortSignal.timeout(15000)
    const options = { signal: signal ? AbortSignal.any([signal, deadline]) : deadline }
    const errors = {}
    const capture = async (key, request) => {
      try {
        const value = await request()
        signal?.throwIfAborted()
        return value
      } catch (error) {
        signal?.throwIfAborted()
        if (error?.response?.status === 401) throw error
        errors[key] = deadline.aborted ? 'timeout' : dashboardFailure(error)
        return null
      }
    }
    const result = data => Object.keys(errors).length ? { ...data, errors } : data
    if (role === 'institution_admin') {
      const [members, terms, offerings, ownership] = await Promise.all([
        capture('members', () => memberships.list(institution, 1, options)),
        capture('terms', () => academics.list('terms', institution, 1, options)),
        capture('offerings', () => academics.list('offerings', institution, 1, options)),
        capture('ownership', () => academics.ownership(institution, options)),
      ])
      return result({ members: members?.count ?? null, terms: terms?.count ?? null, offerings: offerings?.count ?? null, ownership })
    }

    let page
    try {
      page = await academics.list('offerings', institution, 1, options)
    } catch (error) {
      signal?.throwIfAborted()
      if (deadline.aborted) throw deadline.reason
      throw error
    }
    if (signal?.aborted) throw signal.reason
    const previews = page.results.slice(0, 6)
    const terms = new Map()
    const cards = await Promise.all(previews.map(async offering => {
      if (!['planned', 'open'].includes(offering.status)) throw new Error('Course is outside the current dashboard scope.')
      const courseScope = { ...scope, offering: offering.id }
      if (!terms.has(offering.academic_term)) {
        terms.set(offering.academic_term, capture(`term:${offering.academic_term}`, () => courses.term(courseScope, offering.academic_term, options)))
      }
      const [term, roster] = await Promise.all([
        terms.get(offering.academic_term),
        role === 'teacher' ? capture(`roster:${offering.id}`, () => courses.list('enrollments', courseScope, 1, options)) : null,
      ])
      return { offering, term, rosterCount: roster?.count }
    }))
    return result({ count: page.count, cards })
  }
}

export function dashboardFailure(error) {
  const status = error?.response?.status
  if (status === 401) return 'session'
  if (status === 403) return 'denied'
  if (status === 404) return 'missing'
  if (error?.name === 'TimeoutError' || ['ECONNABORTED', 'ETIMEDOUT'].includes(error?.code)) return 'timeout'
  if (status >= 500) return 'server'
  if (error?.code === 'ERR_NETWORK') return 'network'
  return 'unavailable'
}

export function needsDashboardAccessCheck(failures) {
  return failures.some(failure => failure === 'denied' || failure === 'missing')
}
