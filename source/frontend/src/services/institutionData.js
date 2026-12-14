// API-only identities. No browser storage, global roles or client identity filters.
const roles = {
  institution_admin: { label: 'Institution administrator', description: 'Your institution administration workspace.' },
  teacher: { label: 'Teacher', description: 'Your current institutional teaching membership.' },
  student: { label: 'Student', description: 'Your current institutional student membership.' }
}
const positiveId = value => Number.isSafeInteger(value) && value > 0
const text = (value, max) => typeof value === 'string' && value.trim().length > 0 && value.length <= max
const invalid = () => { throw new Error('Institution data is unavailable: invalid API response.') }

export function rolePresentation(role) {
  return Object.hasOwn(roles, role) ? { ...roles[role], navigation: [{ label: 'Dashboard', path: '' }, ...(role === 'institution_admin'
      ? [{ label: 'Members', path: '/members' }, { label: 'Academic terms', path: '/terms' }, { label: 'Course offerings', path: '/offerings' }, { label: 'Moodle integration', path: '/integrations/moodle' }]
    : [{ label: role === 'teacher' ? 'My assigned courses' : 'My courses', path: '/offerings' }])] } : null
}

export function parsePage(data, path, parseRow, { page = 1, baseURL = 'http://localhost:8000/api', filters = {} } = {}) {
  if (!data || !Number.isSafeInteger(data.count) || data.count < 0 || !Array.isArray(data.results) || data.results.length > 100 || data.count < data.results.length) invalid()
  const ids = new Set()
  const results = data.results.map(row => {
    const parsed = parseRow(row)
    if (ids.has(parsed.id)) invalid()
    ids.add(parsed.id)
    return parsed
  })
  const endpoint = new URL(baseURL.replace(/\/+$/, '') + path, globalThis.location?.origin ?? 'http://localhost:8000')
  const link = (value, direction) => {
    if (value === null) return null
    if (typeof value !== 'string') invalid()
    let url
    try { url = new URL(value, endpoint) } catch { invalid() }
    if (url.origin !== endpoint.origin || url.pathname !== endpoint.pathname || url.username || url.password || url.hash || [...url.searchParams.keys()].some(key => !['page', 'page_size', ...Object.keys(filters)].includes(key))) invalid()
    if (Object.entries(filters).some(([key, value]) => url.searchParams.getAll(key).length !== 1 || url.searchParams.get(key) !== String(value))) invalid()
    const raw = url.searchParams.get('page') ?? '1'
    const number = Number(raw)
    if (!/^[1-9]\d*$/.test(raw) || !positiveId(number) || (direction === 'next' ? number <= page : number >= page)) invalid()
    if (url.searchParams.has('page_size') && !/^(?:[1-9]\d?|100)$/.test(url.searchParams.get('page_size'))) invalid()
    return number
  }
  const next = link(data.next, 'next'), previous = link(data.previous, 'previous')
  if (data.count === 0 && (results.length || next !== null || previous !== null)) invalid()
  return { count: data.count, next, previous, results, page }
}

export function parseDiscoveryPage(data, options) {
  const memberships = new Set()
  return parsePage(data, '/me/institutions/', row => {
    if (!row || !positiveId(row.id) || !positiveId(row.membership_id) || !text(row.code, 32) || !text(row.name, 200) || !rolePresentation(row.institutional_role) || memberships.has(row.membership_id)) invalid()
    memberships.add(row.membership_id)
    return { id: row.id, code: row.code, name: row.name, membership_id: row.membership_id, institutional_role: row.institutional_role }
  }, options)
}

export function parseInstitution(data, expectedId) {
  if (!data || data.id !== expectedId || !positiveId(data.id) || !text(data.code, 32) || !text(data.name, 200) || data.status !== 'active') invalid()
  return { id: data.id, code: data.code, name: data.name, status: data.status,
    ...(data.onboarding === true ? { onboarding: true } : {}) }
}

export function createInstitutionService(client) {
  const service = {
    async page(number = 1, { signal } = {}) {
      if (!positiveId(number)) invalid()
      const { data } = await client.get('/me/institutions/', { params: { page: number, page_size: 20 }, signal })
      return parseDiscoveryPage(data, { page: number, baseURL: client.defaults.baseURL })
    },
    async find(id, { signal } = {}) {
      if (!positiveId(id)) return null
      let number = 1
      while (number !== null) {
        if (signal?.aborted) return null
        const result = await service.page(number, { signal })
        const membership = result.results.find(row => row.id === id)
        if (membership) return membership
        number = result.next
      }
      return null
    },
    async overview(id, { signal } = {}) {
      if (!positiveId(id)) invalid()
      const { data } = await client.get(`/institutions/${id}/`, { signal })
      return parseInstitution(data, id)
    }
  }
  return service
}
