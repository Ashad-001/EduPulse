export function performanceFilters(params) {
  const sort = params.get('sort')
  const page = Number(params.get('page'))
  return {
    ...(params.get('assessment') ? { assessment: params.get('assessment').slice(0, 100) } : {}),
    q: (params.get('q') ?? '').slice(0, 100),
    sort: ['highest', 'lowest'].includes(sort) ? sort : 'name',
    page: Number.isSafeInteger(page) && page > 0 ? page : 1,
  }
}

const states = { released: 'Released', unreleased: 'Unreleased', missing: 'Missing result', not_recorded: 'No recorded result' }

export function resultLabel(row) {
  if (row.status === 'released' && row.score !== null) return { state: states.released, value: row.score }
  return { state: states[row.status] ?? 'Unavailable', value: null }
}
