import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import toast from 'react-hot-toast'
import DownloadIcon from '@mui/icons-material/Download'

import api from '../services/api'
import { downloadGradeReport } from '../services/reportFiles'
import useAuth from '../hooks/useAuth'
import LoadingOverlay from '../components/ui/LoadingOverlay'

const Reports = () => {
  const { user } = useAuth()
  const [uploads, setUploads] = useState([])
  const [isUploadLoading, setIsUploadLoading] = useState(true)
  const [file, setFile] = useState(null)

  const [reportFile, setReportFile] = useState(null)
  const [reportName, setReportName] = useState('')
  const [reports, setReports] = useState([])
  const [reportsLoading, setReportsLoading] = useState(true)
  const [generatedReport, setGeneratedReport] = useState(null)



    const fetchUploads = async () => {
      if (user?.role !== 'admin') {
        setIsUploadLoading(false)
        return
      }
      setIsUploadLoading(true)
      try {
        const { data } = await api.get('/datasets/')
        setUploads(data.results || data)
      } catch (error) {
        toast.error('Unable to fetch training history')
      } finally {
        setIsUploadLoading(false)
      }
    }

    const fetchGradeReports = async () => {
      if (!user) {
        setReportsLoading(false)
        return
      }
      setReportsLoading(true)
      try {
        const { data } = await api.get('/grade-reports/')
        setReports(data.results || data)
      } catch (error) {
        toast.error('Unable to fetch generated reports')
      } finally {
        setReportsLoading(false)
      }
    }

    useEffect(() => {
      fetchUploads()
    }, [user])

    useEffect(() => {
      fetchGradeReports()
    }, [user])

    const handleUpload = async (event) => {
      event.preventDefault()
      if (!file) {
        toast.error('Please select a CSV file')
        return
      }
      const formData = new FormData()
      formData.append('dataset', file)
      try {
        toast.loading('Training model...', { id: 'train' })
        // Let axios set the proper multipart boundary header
        await api.post('/datasets/', formData)
        toast.success('Dataset uploaded. Model training has completed.', { id: 'train' })
        setFile(null)
        fetchUploads()
      } catch (error) {
        const serverMsg = error.response?.data?.message || error.response?.data || null
        toast.error(serverMsg || 'Training failed', { id: 'train' })
      }
    }

    const handleGenerateReport = async (event) => {
      event.preventDefault()
      if (!reportFile) {
        toast.error('Please select a CSV file')
        return
      }

      const formData = new FormData()
      formData.append('data_file', reportFile)
      // Backend requires `name`; use provided name or a timestamped default
      const defaultReportName = reportName.trim() || `grade-report-${new Date().toISOString().slice(0,19).replace(/[:T]/g, '-')}`
      formData.append('name', defaultReportName)

      try {
        toast.loading('Generating report...', { id: 'batch' })
        // Let the browser/axios set the correct multipart boundary header
        const { data } = await api.post('/grade-reports/', formData)
        toast.success('Batch report ready!', { id: 'batch' })
        setGeneratedReport(data)
        setReportFile(null)
        setReportName('')
        fetchGradeReports()
      } catch (error) {
        const serverMsg =
          error.response?.data?.data_file || error.response?.data?.detail ||
          (error.response?.data ? JSON.stringify(error.response.data) : null)
        toast.error(serverMsg || 'Failed to generate report', { id: 'batch' })
      }
    }

    return (
      <div className="space-y-6 reports-page">
        <form onSubmit={handleGenerateReport} className="glass-card rounded-3xl p-6 space-y-4">
          <div>
            <h3 className="text-lg font-semibold">Batch Grade Prediction</h3>
            <p className="text-sm text-slate-300">
              Upload a CSV with student performance columns to receive predicted grades and numeric scores, and download a
              consolidated report.
            </p>
          </div>
          <div className="grid gap-4 md:grid-cols-[1fr_auto]">
            <div className="space-y-3">
              <input
                type="text"
                placeholder="Optional report name"
                value={reportName}
                onChange={(event) => setReportName(event.target.value)}
                className="w-full rounded-xl bg-white/10 px-4 py-3"
              />
              <input
                type="file"
                accept=".csv"
                onChange={(event) => setReportFile(event.target.files?.[0] || null)}
                className="w-full rounded-xl bg-white/10 px-4 py-3"
              />
            </div>
            <button type="submit" className="h-full px-5 py-3 rounded-xl bg-primary-600 hover:bg-primary-500 font-semibold">
              Generate Report
            </button>
          </div>
        </form>

        {generatedReport?.results?.length ? (
          <div className="glass-card rounded-3xl p-6 space-y-4">
            <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-3">
              <div>
                <h3 className="text-lg font-semibold">Latest Batch Results</h3>
                <p className="text-sm text-slate-400">
                  {generatedReport.total_rows || generatedReport.results.length} rows processed. Download or review below.
                </p>
              </div>
              {generatedReport.has_csv && (
                <button
                  type="button"
                  onClick={() => downloadGradeReport(generatedReport.id).catch(() => toast.error('Report download unavailable'))}
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-white/10 hover:bg-white/20"
                >
                  <DownloadIcon fontSize="small" /> Download CSV
                </button>
              )}
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-xs uppercase tracking-wider text-slate-400">
                  <tr>
                    {Object.keys(generatedReport.results[0]).map((column) => (
                      <th key={column} className="text-left py-3 px-2">
                        {column.replace(/_/g, ' ')}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/10">
                  {generatedReport.results.map((row, index) => (
                    <tr key={index} className="hover:bg-white/5">
                      {Object.keys(row).map((column) => (
                        <td key={column} className="py-2 px-2">
                          {row[column] ?? 'â€”'}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : null}

        {user?.role === 'admin' ? (
          <form onSubmit={handleUpload} className="glass-card rounded-3xl p-6 space-y-4">
            <div>
              <h3 className="text-lg font-semibold">Retrain Model</h3>
              <p className="text-sm text-slate-300">
                Upload a CSV dataset containing attendance, quizzes, assignments, midterm, final exam scores, and final
                grade to retrain the predictor.
              </p>
            </div>
            <div className="flex flex-col md:flex-row gap-4 items-center">
              <input
                type="file"
                accept=".csv"
                onChange={(event) => setFile(event.target.files?.[0] || null)}
                className="flex-1 rounded-xl bg-white/10 px-4 py-3"
              />
              <button type="submit" className="px-5 py-3 rounded-xl bg-primary-600 hover:bg-primary-500 font-semibold">
                Upload & Retrain
              </button>
            </div>
          </form>
        ) : (
          <div className="glass-card rounded-3xl p-6 text-sm text-slate-300">
            <h3 className="text-lg font-semibold text-white">Reports & Training</h3>
            <p>
              Administrators can upload new datasets to refresh the machine learning model. Download grade reports from the
              Predictions page to review detailed analytics.
            </p>
          </div>
        )}

        {user?.role === 'admin' && (
          <div className="glass-card rounded-3xl p-6">
            <h3 className="text-lg font-semibold mb-4">Training History</h3>
            {isUploadLoading ? (
              <LoadingOverlay message="Loading training records..." />
            ) : uploads.length ? (
              <div className="space-y-3">
                {uploads.map((upload) => (
                  <div key={upload.id} className="bg-white/5 rounded-2xl px-4 py-3 flex justify-between text-sm">
                    <div>
                      <p className="font-semibold">Dataset upload</p>
                      <p className="text-slate-400">{new Date(upload.created_at).toLocaleString()}</p>
                    </div>
                    <div className="text-right">
                      <p
                        className={
                          upload.status === 'success'
                            ? 'text-emerald-400'
                            : upload.status === 'failed'
                            ? 'text-rose-400'
                            : 'text-amber-300'
                        }
                      >
                        {upload.status.toUpperCase()}
                      </p>
                      <p className="text-xs text-slate-400 max-w-xs">{upload.message}</p>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-slate-400">No training runs recorded yet.</p>
            )}
          </div>
        )}

        <div className="glass-card rounded-3xl p-6">
          <div className="flex items-center justify-between mb-4">
            <h3 className="text-lg font-semibold">Generated Reports</h3>
            <button type="button" onClick={fetchGradeReports} className="text-sm text-slate-300 hover:text-white">
              Refresh
            </button>
          </div>
          {reportsLoading ? (
            <LoadingOverlay message="Fetching grade reports..." />
          ) : reports.length ? (
            <div className="space-y-3">
              {reports.map((report) => (
                <Link
                  key={report.id}
                  to={`/reports/${report.id}`}
                  className="block no-underline text-inherit"
                >
              <div className="bg-white/5 rounded-2xl px-4 py-3 flex flex-col md:flex-row md:items-center md:justify-between gap-3 text-sm hover:bg-white/5 report-list-item">
                    <div>
                      <p className="font-semibold">{report.name}</p>
                      <p className="text-slate-400">{new Date(report.generated_at).toLocaleString()}</p>
                    </div>
                    <div className="flex items-center gap-3">
                      <span className="text-slate-400 text-xs">{report.total_rows ?? 'â€”'} rows</span>

                    </div>
                  </div>
                </Link>
              ))}
            </div>
          ) : (
            <p className="text-slate-400 text-sm">No grade reports generated yet.</p>
          )}
        </div>
      </div>
    )
  }

  export default Reports
