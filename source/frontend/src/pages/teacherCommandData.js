const categories = {
  quiz: 'Quiz', assignment: 'Assignment', midterm: 'Midterm', final_exam: 'Final examination',
  project: 'Project', laboratory: 'Lab or practical', other: 'Institution-defined', unknown: 'Unclassified',
}

export const categoryLabel = category => categories[category] ?? 'Unclassified'
export const countLabel = count => Number.isInteger(count) && count >= 0 ? String(count) : 'Unavailable'

export function rosterParams(params) {
  const page = Number(params.get('page'))
  const sort = params.get('sort')
  const identifier = params.get('identifier')
  return {
    q: (params.get('q') ?? '').slice(0, 100),
    sort: ['name', 'identifier', 'recent'].includes(sort) ? sort : 'name',
    identifier: ['recorded', 'unavailable'].includes(identifier) ? identifier : 'all',
    page: Number.isSafeInteger(page) && page > 0 ? page : 1,
  }
}
