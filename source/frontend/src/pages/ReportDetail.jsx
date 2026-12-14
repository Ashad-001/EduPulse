import { useEffect, useState, useMemo, useCallback } from 'react'
import { useParams, Link, useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import DownloadIcon from '@mui/icons-material/Download'
import ContentCopyIcon from '@mui/icons-material/ContentCopy'

import api from '../services/api'
import { downloadGradeReport } from '../services/reportFiles'
import { reportSpreadsheetCsv } from '../services/spreadsheetCsv.mjs'
import LoadingOverlay from '../components/ui/LoadingOverlay'

const ReportDetail = () => {
  const { id } = useParams()
  const [report, setReport] = useState(null)
  const [loading, setLoading] = useState(true)
  const [filterText, setFilterText] = useState('')
  const [showAll, setShowAll] = useState(false)
  const navigate = useNavigate()



  const reportUrl = useMemo(() => {
    return `${window.location.origin}${window.location.pathname}`
  }, [])

  const handleCopyLink = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(reportUrl)
      toast.success('Report link copied to clipboard')
    } catch (e) {
      toast.error('Unable to copy link')
    }
  }, [reportUrl])

  const fetchReport = async () => {
    setLoading(true)
    try {
      const { data } = await api.get(`/grade-reports/${id}/`)
      setReport(data)
    } catch (error) {
      // If unauthenticated redirect to login with a helpful message
      if (error?.response?.status === 401) {
        toast.error('Please sign in to view this report')
        navigate('/login')
        return
      }
      toast.error('Unable to load report')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchReport()
  }, [id])

  // When predictions are made elsewhere in the app, refresh this report so
  // grade distribution and mark insights reflect the new predictions.
  useEffect(() => {
    const handler = (e) => {
      // optionally we could inspect e.detail to be selective
      fetchReport()
    }
    window.addEventListener('sgp:predictionsUpdated', handler)
    return () => window.removeEventListener('sgp:predictionsUpdated', handler)
  }, [id])

  // Prepare derived data and hooks unconditionally to avoid changing hook order between renders
  const results = Array.isArray(report?.results) ? report.results : []
  const totalRows = Number.isFinite(report?.total_rows) ? report.total_rows : results.length

  const filteredResults = useMemo(() => {
    if (!filterText) return results
    const q = String(filterText).toLowerCase()
    return results.filter((row) => {
      if (!row || typeof row !== 'object') return String(row).toLowerCase().includes(q)
      return Object.values(row).some((v) => String(v ?? '').toLowerCase().includes(q))
    })
  }, [results, filterText])

  

  

  // Table features: sorting, column visibility, pagination, copy
  const [sortBy, setSortBy] = useState(null)
  const [sortDir, setSortDir] = useState('asc')
  // initialize empty here to avoid referencing `columns` before it's defined
  const [visibleColumns, setVisibleColumns] = useState(() => new Set())
  const [columnsOpen, setColumnsOpen] = useState(false)
  const [page, setPage] = useState(0)
  const [pageSize, setPageSize] = useState(50)
  const [density, setDensity] = useState('comfortable') // 'comfortable' | 'compact'

  // derive column names from the first result row
  const columns = useMemo(() => {
    return (results[0] && typeof results[0] === 'object' && !Array.isArray(results[0]))
      ? Object.keys(results[0])
      : []
  }, [results])

  useEffect(() => {
    // when columns change, ensure visibleColumns includes new ones
    setVisibleColumns((prev) => {
      const next = new Set(prev)
      columns.forEach((c) => next.add(c))
      return next
    })
  }, [columns])

  const toggleColumn = (col) => {
    setVisibleColumns((prev) => {
      const next = new Set(prev)
      if (next.has(col)) next.delete(col)
      else next.add(col)
      return next
    })
  }

  const handleSort = (col) => {
    if (sortBy === col) setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'))
    else {
      setSortBy(col)
      setSortDir('asc')
    }
    setPage(0)
  }

  const sortedResults = useMemo(() => {
    if (!sortBy) return filteredResults
    return [...filteredResults].sort((a, b) => {
      const va = a?.[sortBy]
      const vb = b?.[sortBy]
      if (va == null && vb == null) return 0
      if (va == null) return sortDir === 'asc' ? -1 : 1
      if (vb == null) return sortDir === 'asc' ? 1 : -1
      // numeric compare when possible
      const na = Number(va)
      const nb = Number(vb)
      if (!Number.isNaN(na) && !Number.isNaN(nb)) return sortDir === 'asc' ? na - nb : nb - na
      const sa = String(va).toLowerCase()
      const sb = String(vb).toLowerCase()
      if (sa < sb) return sortDir === 'asc' ? -1 : 1
      if (sa > sb) return sortDir === 'asc' ? 1 : -1
      return 0
    })
  }, [filteredResults, sortBy, sortDir])

  const visibleCols = useMemo(() => columns.filter((c) => visibleColumns.has(c)), [columns, visibleColumns])

  const pagedResults = useMemo(() => {
    if (showAll) return sortedResults
    const start = page * pageSize
    return sortedResults.slice(start, start + pageSize)
  }, [sortedResults, page, pageSize, showAll])

  const pageCount = useMemo(() => (showAll ? 1 : Math.max(1, Math.ceil(sortedResults.length / pageSize))), [sortedResults, pageSize, showAll])

  const copyCell = async (value) => {
    try {
      await navigator.clipboard.writeText(String(value ?? ''))
      toast.success('Copied')
    } catch (e) {
      toast.error('Unable to copy')
    }
  }

  // compute top/low predicted scores for highlighting
  const scoreExtremes = useMemo(() => {
    let max = -Infinity, min = Infinity
    results.forEach((r) => {
      const v = Number(r.predicted_score ?? r.predicted_score_value ?? NaN)
      if (!Number.isNaN(v)) {
        if (v > max) max = v
        if (v < min) min = v
      }
    })
    if (max === -Infinity) max = null
    if (min === Infinity) min = null
    return { max, min }
  }, [results])

  const highlightMatch = (text) => {
    if (!filterText) return String(text ?? '')
    const s = String(text ?? '')
    const q = String(filterText).toLowerCase()
    const idx = s.toLowerCase().indexOf(q)
    if (idx === -1) return s
    return (
      <>{s.substring(0, idx)}<mark className="search-highlight">{s.substring(idx, idx + q.length)}</mark>{s.substring(idx + q.length)}</>
    )
  }

  const stats = useMemo(() => {
    const s = { avgPredictedScore: 0, grades: {} }
    if (!results.length) return s
    let scoreSum = 0
    results.forEach((r) => {
      const score = Number(r.predicted_score ?? r.predicted_score_value ?? 0) || 0
      scoreSum += score
      const grade = String(r.predicted_grade ?? r.grade ?? '—')
      s.grades[grade] = (s.grades[grade] || 0) + 1
    })
    s.avgPredictedScore = results.length ? scoreSum / results.length : 0
    return s
  }, [results])

  const gradeKeys = Object.keys(stats.grades).sort()

  const exportJson = () => {
    const filename = `${(report?.name || 'report').replace(/\s+/g, '_')}.json`
    const blob = new Blob([JSON.stringify({ meta: report, results }, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  }

  const downloadCsv = () => {
    if (!results || !results.length) return
    const cols = columns.length ? columns : Object.keys(results[0] || {})
    const csv = reportSpreadsheetCsv(cols, results)
    const filename = `${(report?.name || 'report').replace(/\s+/g, '_')}.csv`
    const blob = new Blob([csv], { type: 'text/csv' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  }

  if (loading) return <LoadingOverlay message="Loading report..." />
  if (!report) return <div className="glass-card rounded-3xl p-6">Report not found.</div>

  return (
    <div className="space-y-6 report-detail-page">
      <div className="flex items-start justify-between report-header">
        <div>
          <h2 className="text-2xl font-semibold report-title" title={report.name}>{report.name}</h2>
          <p className="text-sm text-slate-400">Generated: {new Date(report.generated_at).toLocaleString()}</p>
        </div>

        <div className="report-actions flex items-center gap-3">
          <Link to="/reports" className="glass-button action-uniform">
            ← Back to reports
          </Link>
          {report.has_csv && (
            <button
              type="button"
              onClick={() => downloadGradeReport(report.id).catch(() => toast.error('Report download unavailable'))}
              title="Download CSV"
              className="glass-button glass-button--primary action-uniform"
            >
              <DownloadIcon fontSize="small" />
              <span className="hidden md:inline">Download</span>
            </button>
          )}
          <button onClick={downloadCsv} title="Export CSV" className="glass-button action-uniform">
            <DownloadIcon fontSize="small" />
            <span className="hidden md:inline">Export CSV</span>
          </button>
          <button onClick={exportJson} title="Export JSON" className="glass-button action-uniform">
            JSON
          </button>
          <button aria-label="Copy report link" onClick={handleCopyLink} className="glass-button action-uniform">
            <ContentCopyIcon fontSize="small" />
            <span className="hidden md:inline">Copy link</span>
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="glass-card rounded-3xl p-6">
          <h3 className="text-lg font-semibold mb-2">Report Summary</h3>
          <p className="text-2xl font-bold">{totalRows}</p>
          <p className="text-sm text-slate-400">Total rows processed</p>
        </div>

        <div className="glass-card rounded-3xl p-6">
          <h3 className="text-lg font-semibold mb-2">Model Reliability</h3>
          <p className="text-2xl font-bold">Unavailable</p>
          <p className="text-sm text-slate-400">No validated uncertainty estimate</p>
        </div>

        <div className="glass-card rounded-3xl p-6">
          <h3 className="text-lg font-semibold mb-2">Average Predicted Score</h3>
          <p className="text-2xl font-bold">{stats.avgPredictedScore ? stats.avgPredictedScore.toFixed(1) : '—'}</p>
          <p className="text-sm text-slate-400">Mean predicted numeric score</p>
        </div>
      </div>

      <div className="glass-card rounded-3xl p-6">
        <h3 className="text-lg font-semibold mb-4">Grade distribution</h3>
        {gradeKeys.length ? (
          <div className="space-y-3">
            {gradeKeys.map((g) => {
              const count = stats.grades[g]
              const pct = totalRows ? Math.round((count / totalRows) * 100) : 0
              return (
                <div key={g} className="grade-distribution-row">
                  <div className="grade-label">{g}</div>
                  <div className="grade-bar-wrap">
                    <div className="grade-bar" style={{ width: `${pct}%` }} />
                  </div>
                  <div className="grade-count">{count} ({pct}%)</div>
                </div>
              )
            })}
          </div>
        ) : (
          <p className="text-slate-400">No grade distribution available.</p>
        )}
      </div>

      <div className="glass-card rounded-3xl p-6 report-history">
        <h3 className="text-lg font-semibold mb-4">Prediction History</h3>
        <div className="mb-4 flex items-center gap-3">
          {report.owner_username && <div className="text-sm text-slate-400">Owner: <span className="font-medium text-slate-200">{report.owner_username}</span></div>}
          <div className="text-sm text-slate-400">Rows: <span className="font-medium text-slate-200">{totalRows}</span></div>
        </div>
        <div className="mb-4 flex flex-col md:flex-row items-start md:items-center gap-3">
          <div className="flex-1 md:max-w-md w-full">
            <input
              placeholder="Search results..."
              value={filterText}
              onChange={(e) => setFilterText(e.target.value)}
              className="rounded-xl bg-white/6 px-3 py-2 w-full"
            />
          </div>
          <div className="flex items-center gap-2">
            <div className="relative">
              <button onClick={() => setColumnsOpen((s) => !s)} className="glass-button">Columns</button>
              {columnsOpen && (
                <div className="absolute right-0 mt-2 w-48 p-3 glass-card rounded-xl z-50">
                  {columns.map((c) => (
                    <label key={c} className="flex items-center gap-2 text-sm py-1">
                      <input type="checkbox" checked={visibleColumns.has(c)} onChange={() => toggleColumn(c)} />
                      <span className="truncate">{c.replace(/_/g, ' ')}</span>
                    </label>
                  ))}
                </div>
              )}
            </div>
            <button onClick={() => setShowAll((s) => !s)} className="glass-button">{showAll ? 'Show limited' : 'Show all'}</button>
            {!showAll && (
              <select value={pageSize} onChange={(e) => { setPageSize(Number(e.target.value)); setPage(0) }} className="rounded-xl bg-white/6 px-3 py-2">
                <option value={10}>10</option>
                <option value={25}>25</option>
                <option value={50}>50</option>
              </select>
            )}
          </div>
        </div>
        {/* Replaced placeholder with a structured Prediction History table matching the sample */}
        <div className="overflow-x-auto report-table-container">
          <table className="report-table prediction-table min-w-full text-sm sticky-table">
            <thead className="text-xs uppercase tracking-wider text-slate-400">
              <tr>
                <th className="text-left">Date</th>
                <th className="text-center">Attendance</th>
                <th className="text-center">Quiz</th>
                <th className="text-center">Assignments</th>
                <th className="text-center">Midterm</th>
                <th className="text-center">Final</th>
                <th className="text-left">Predicted</th>
                <th className="text-center">Notes</th>
              </tr>
            </thead>
            <tbody>
              {results.map((row, i) => {
                const dateVal = row?.date || row?.created_at || report?.generated_at || null
                const dateStr = dateVal ? (isNaN(Date.parse(dateVal)) ? String(dateVal) : new Date(dateVal).toLocaleDateString()) : '—'
                const attendance = row?.attendance ?? row?.attendance_pct ?? row?.attendance_percent ?? '—'
                const quiz = row?.quiz ?? row?.quiz_score ?? row?.quiz_pct ?? '—'
                const assignments = row?.assignments ?? row?.assignment_score ?? row?.assignments_pct ?? '—'
                const midterm = row?.midterm ?? row?.midterm_score ?? '—'
                const finalv = row?.final_exam_score ?? row?.final ?? row?.final_score ?? '—'
                const predictedGrade = row?.predicted_grade ?? row?.grade ?? '—'
                const predictedScore = Number(row?.predicted_score ?? row?.predicted_score_value ?? NaN)
                const notes = row?.notes ?? row?.note ?? '—'
                return (
                  <tr key={i} className="hover:shadow-neon">
                    <td className="left">{dateStr}</td>
                    <td className="center">{attendance !== undefined ? String(attendance) : '—'}</td>
                    <td className="center">{quiz !== undefined ? String(quiz) : '—'}</td>
                    <td className="center">{assignments !== undefined ? String(assignments) : '—'}</td>
                    <td className="center">{midterm !== undefined ? String(midterm) : '—'}</td>
                    <td className="center">{finalv !== undefined ? String(finalv) : '—'}</td>
                    <td className="left">
                      <div className="font-semibold">{String(predictedGrade)}</div>
                      <div className="cell-subtle">{Number.isFinite(predictedScore) ? `(${predictedScore.toFixed(2)} %)` : ''}</div>
                    </td>
                    <td className="center">{notes || '—'}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}

export default ReportDetail
