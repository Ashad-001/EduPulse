import api from './api'

export async function downloadGradeReport(id) {
  const { data } = await api.get(`/grade-reports/${encodeURIComponent(id)}/download/`, {
    responseType: 'blob',
  })
  const url = URL.createObjectURL(data)
  const link = document.createElement('a')
  link.href = url
  link.download = 'grade-report.csv'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
