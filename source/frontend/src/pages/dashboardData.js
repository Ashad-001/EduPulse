const count = value => Number.isSafeInteger(value) && value >= 0
export const isScore = value => typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 100
export function dashboardData(data) {
  const recent = Array.isArray(data?.recent_predictions) && data.recent_predictions.every(row => row && typeof row === 'object') ? data.recent_predictions.slice(0, 5) : null
  const scored = (recent ?? []).filter(row => isScore(row.predicted_score))
  const distribution = Array.isArray(data?.grade_distribution) && data.grade_distribution.every(row => row && typeof row.predicted_grade === 'string' && row.predicted_grade.trim() && count(row.total)) && new Set(data.grade_distribution.map(row => row.predicted_grade)).size === data.grade_distribution.length ? data.grade_distribution : null
  return { total: count(data?.total_predictions) ? data.total_predictions : null, recent, distribution, mean: scored.length ? scored.reduce((sum, row) => sum + row.predicted_score, 0) / scored.length : null, scored: scored.length }
}
