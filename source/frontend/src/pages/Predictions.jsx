import { useEffect, useState } from 'react'
import toast from 'react-hot-toast'
import DownloadIcon from '@mui/icons-material/Download'
import PictureAsPdfIcon from '@mui/icons-material/PictureAsPdf'

import api from '../services/api'
import PredictionForm from '../components/forms/PredictionForm'
import LoadingOverlay from '../components/ui/LoadingOverlay'

const downloadFile = (blob, filename) => {
  const link = document.createElement('a')
  const url = window.URL.createObjectURL(blob)
  link.href = url
  link.setAttribute('download', filename)
  document.body.appendChild(link)
  link.click()
  link.parentNode.removeChild(link)
  window.URL.revokeObjectURL(url)
}

const Predictions = () => {
  const [predictions, setPredictions] = useState([])
  const [isLoading, setIsLoading] = useState(true)

  const fetchPredictions = async () => {
    setIsLoading(true)
    try {
      const { data } = await api.get('/predictions/')
      setPredictions(data.results || data)
    } catch (error) {
      toast.error('Unable to fetch predictions')
    } finally {
      setIsLoading(false)
    }
  }

  useEffect(() => {
    fetchPredictions()
  }, [])

  const handlePredict = async (payload) => {
    const { data } = await api.post('/predictions/', payload)
    toast.success(`Predicted grade: ${data.predicted_grade}`)
    setPredictions((prev) => [data, ...prev])
    // notify interested pages (e.g., report detail) that new predictions exist
    try {
      window.dispatchEvent(new CustomEvent('sgp:predictionsUpdated', { detail: data }))
    } catch (e) {
      // ignore in non-browser environments
    }
  }

  const handleExport = async (format) => {
    try {
      const endpoint = format === 'pdf' ? '/predictions/export/pdf/' : '/predictions/export/csv/'
      const { data } = await api.get(endpoint, { responseType: 'blob' })
      const filename = format === 'pdf' ? 'grade-report.pdf' : 'predictions.csv'
      downloadFile(data, filename)
      toast.success('Export ready!')
    } catch (error) {
      toast.error('Failed to export results')
    }
  }

  return (
    <div className="predictions-page-container space-y-8">
      <div className="predictions-row-flex">
        <div className="predictions-form-wrapper">
          <PredictionForm onPredict={handlePredict} />
        </div>
        <div className="predictions-export-card glass-card rounded-3xl p-6 space-y-4">
          <h3 className="text-lg font-semibold">Export Reports</h3>
          <p className="text-sm text-slate-300">Download the latest predictions as PDF or CSV with branding and timestamps.</p>
          <div className="space-y-3">
            <button
              type="button"
              onClick={() => handleExport('pdf')}
              className="w-full flex items-center justify-center gap-2 bg-white/10 rounded-xl py-3 hover:bg-white/20"
            >
              <PictureAsPdfIcon fontSize="small" /> PDF Report
            </button>
            <button
              type="button"
              onClick={() => handleExport('csv')}
              className="w-full flex items-center justify-center gap-2 bg-white/10 rounded-xl py-3 hover:bg-white/20"
            >
              <DownloadIcon fontSize="small" /> CSV Export
            </button>
          </div>
        </div>
      </div>

      <div className="predictions-history-card glass-card rounded-3xl p-6">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold">Prediction History</h3>
          <button type="button" onClick={fetchPredictions} className="text-sm text-slate-300 hover:text-white">
            Refresh
          </button>
        </div>
        {isLoading ? (
          <LoadingOverlay message="Fetching predictions..." />
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead className="text-xs uppercase tracking-wider text-slate-400">
                <tr>
                  <th className="text-left py-3">Date</th>
                  <th className="text-left py-3">Attendance</th>
                  <th className="text-left py-3">Quiz</th>
                  <th className="text-left py-3">Assignments</th>
                  <th className="text-left py-3">Midterm</th>
                  <th className="text-left py-3">Recorded Final Exam</th>
                  <th className="text-left py-3">Predicted</th>
                  <th className="text-left py-3">Notes</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/10">
                {predictions.map((prediction) => (
                  <tr key={prediction.id} className="hover:bg-white/5 transition">
                    <td className="py-3">{new Date(prediction.created_at).toLocaleDateString()}</td>
                    <td>{prediction.attendance}%</td>
                    <td>{prediction.quiz_score}%</td>
                    <td>{prediction.assignment_score}%</td>
                    <td>{prediction.midterm_score}%</td>
                    <td>{prediction.final_exam_score == null ? '—' : `${prediction.final_exam_score}%`}</td>
                    <td>
                      <span className="font-semibold text-primary-400">{prediction.predicted_grade}</span>{' '}
                      <span className="text-slate-400">({prediction.predicted_score} %)</span>
                    </td>
                    <td>{prediction.notes || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!predictions.length && (
              <p className="text-center text-slate-400 py-8">No predictions yet. Use the form above to generate one.</p>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

export default Predictions
