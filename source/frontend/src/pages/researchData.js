export function evaluationRows(methods, evaluation, metric) {
  return methods.map(method => ({ ...method, value: evaluation === 'cv' ? method.cv[metric].mean : method.test[metric], sd: evaluation === 'cv' ? method.cv[metric].std : null }))
}
export function primaryLeaders(methods) {
  const ranked = [...methods].sort((a, b) => a.cv.mae.mean - b.cv.mae.mean)
  return { overall: ranked[0], learned: ranked.find(row => row.kind === 'learned') }
}
export function metricDomain(values) {
  if (!values.length || !values.every(Number.isFinite)) throw new Error('Invalid chart data')
  const min = Math.min(0, ...values), max = Math.max(0, ...values)
  return { min, max: max === min ? min + 1 : max }
}
