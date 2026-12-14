export function academicDate(value, dateOnly = false) {
  if (!value) return 'Date unavailable'
  const date = new Date(value)
  if (Number.isNaN(date.valueOf())) return 'Date unavailable'
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    ...(dateOnly ? { timeZone: 'UTC' } : { timeStyle: 'short' }),
  }).format(date)
}

export function releasedScore(row) {
  if (row.result_status !== 'released' || row.score == null || row.maximum == null) return null
  return `${row.score} / ${row.maximum}`
}

export function releasedPercentage(row) {
  if (!releasedScore(row)) return null
  if (![row.score, row.maximum].every(value =>
    (typeof value === 'number' || typeof value === 'string' && value.trim() !== '')
    && Number.isFinite(Number(value)))) return null
  const score = Number(row.score)
  const maximum = Number(row.maximum)
  return maximum > 0 && score >= 0 && score <= maximum ? score / maximum * 100 : null
}

export function resultStatusLabel(status) {
  switch (status) {
    case 'released': return 'Released'
    case 'unpublished': return 'Unpublished'
    case 'missing': return 'Missing result'
    default: return 'No released result'
  }
}

export function matchingAssessments(history, query) {
  const search = query.trim().toLowerCase()
  return history.filter(row => [row.title, row.category].some(field => field.toLowerCase().includes(search)))
}
