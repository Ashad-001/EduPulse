import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import api from '../services/api'
import AppIcon from '../components/layout/AppIcon'
import { dashboardData, isScore } from './dashboardData'

function DataState({ title, children }) { return <div className="ed-data-state"><h3>{title}</h3><p>{children}</p></div> }
function Metric({ label, value, note, loading }) {
  return <section className="ed-card ed-metric" aria-label={label}><h2>{label}</h2>{loading ? <div className="ed-skeleton" aria-label="Loading metric" /> : <p className="ed-metric-value">{value ?? '—'}</p>}<p>{note}</p></section>
}
export default function Dashboard() {
  const [reload, setReload] = useState(0)
  const [state, setState] = useState({ data: null, loading: true, error: false })
  useEffect(() => {
    const timer = setInterval(() => setReload(value => value + 1), 30000)
    return () => clearInterval(timer)
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    setState({ data: null, loading: true, error: false })
    api.get('/dashboard/stats/', { signal: controller.signal }).then(({ data }) => {
      if (!controller.signal.aborted) setState({ data, loading: false, error: false })
    }).catch(() => {
      if (!controller.signal.aborted) setState({ data: null, loading: false, error: true })
    })
    return () => controller.abort()
  }, [reload])
  const { total, mean, scored, recent, distribution } = dashboardData(state.data)
  const grades = distribution
  const max = Math.max(1, ...(grades ?? []).map(row => row.total))
  const timestamp = typeof state.data?.timestamp === 'string' && Number.isFinite(Date.parse(state.data.timestamp)) ? new Date(state.data.timestamp).toLocaleTimeString() : null
  const unavailable = state.error ? 'The server could not be reached. Retry to load your authorized records.' : 'This response does not provide the required data.'
  return <div className="ed-dashboard" aria-busy={state.loading}>
    <header className="ed-page-heading"><div><p className="ed-eyebrow">OVERVIEW</p><h1>Progress, with perspective.</h1><p>A clear view of the predictions you are authorized to see.</p></div><div className="ed-actions"><Link className="ed-button ed-primary" to="/predictions">View predictions</Link><Link className="ed-button" to="/reports">Open reports</Link></div></header>
    <div className="ed-disclosure"><AppIcon name="pulse" /><p>Authorized prediction records only. A prediction is not a unique student, and unavailable is not zero.</p><button className="ed-text-button" disabled={state.loading} onClick={() => setReload(value => value + 1)}>{state.loading ? 'Refreshing…' : 'Refresh dashboard'}</button></div>
    {state.error && <div className="ed-error" role="alert"><strong>Dashboard unavailable.</strong> Your records could not be loaded. <button className="ed-text-button" onClick={() => setReload(value => value + 1)}>Retry</button></div>}
    <p className="ed-sr-only" role="status">{state.loading ? 'Loading dashboard data' : state.error ? 'Dashboard loading failed' : 'Dashboard updated'}</p>
    <div className="ed-metrics">
      <Metric label="Total predictions" value={total} note="All records in your authorized view" loading={state.loading} />
      <Metric label="Recent mean score" value={mean === null ? null : mean.toFixed(2) + '/100'} note={state.loading ? 'Loading the latest scored predictions.' : state.error || recent === null ? 'Recent scores unavailable until a successful API response.' : scored ? 'Across ' + scored + ' scored records in the latest five predictions; not a period average.' : 'No scored records available in the latest five predictions.'} loading={state.loading} />
      <Metric label="Model reliability" value="—" note="Unavailable: no validated accuracy or uncertainty estimate." />
    </div>
    <div className="ed-dashboard-grid">
      <section className="ed-card ed-distribution"><h2>Predicted grade distribution</h2><p className="ed-caption">Authorized prediction records · count per recorded grade</p>
        {state.loading ? <div className="ed-skeleton ed-skeleton-large" aria-label="Loading grade distribution" /> : grades?.length ? <ul className="ed-grade-bars">{grades.map(row => <li key={row.predicted_grade}><div><span>Grade {row.predicted_grade}</span><span>{row.total} predictions</span></div><div className="ed-bar-track" aria-hidden="true"><div style={{ width: row.total / max * 100 + '%' }} /></div></li>)}</ul> : <DataState title={distribution === null ? 'Grade distribution unavailable' : 'No recorded grades yet'}>{distribution === null ? unavailable : 'Grade counts appear here when authorized prediction records exist.'}</DataState>}
      </section>
      <section className="ed-card ed-evidence"><span className="ed-status">Evidence & limits</span><h2>A forecast is a starting point.</h2><p>Model reliability is unavailable. A predicted score is not a probability or confidence estimate.</p><p>No comparable numeric actual outcomes are supplied by this dashboard API. Recorded actual grades remain letter grades.</p><p className="ed-caption">Research benchmarks do not validate institutional performance.</p></section>
      <section className="ed-card ed-recent"><h2>Recent predictions</h2><p className="ed-caption">Latest five records in your authorized view</p>
        {state.loading ? <div className="ed-skeleton ed-skeleton-large" aria-label="Loading recent predictions" /> : recent?.length ? <table className="ed-records"><thead><tr><th>Record</th><th>Predicted score</th><th>Recorded actual grade</th></tr></thead><tbody>{recent.map((row, i) => <tr key={row.id ?? i}><td><span className="ed-mobile-label">Record</span>{row.id == null ? 'Prediction' : 'Prediction #' + row.id}<small>Predicted grade: {row.predicted_grade || 'Unavailable'}</small></td><td><span className="ed-mobile-label">Predicted score</span>{isScore(row.predicted_score) ? row.predicted_score.toFixed(2) + '/100' : 'Unavailable'}</td><td><span className="ed-mobile-label">Recorded actual grade</span>{row.actual_grade || 'Not recorded'}</td></tr>)}</tbody></table> : <DataState title={recent === null ? 'Recent predictions unavailable' : 'No predictions yet'}>{recent === null ? unavailable : 'Use Predictions to record an estimate when a compatible model is available. No demo records are shown.'}</DataState>}
      </section>
      <section className="ed-card ed-reports"><h2>Reports</h2><p>Your exports, in one place.</p><DataState title="View your saved exports">Reports are loaded on their own authorized page, rather than inferred from prediction totals.</DataState><Link className="ed-button" to="/reports">Browse reports</Link></section>
    </div>
    <footer className="ed-dashboard-footer"><span>EDUPULSE / STUDENT SUCCESS INTELLIGENCE</span><span>{timestamp ? 'API snapshot: ' + timestamp + ' · ' : ''}Research prototype · Human judgment stays central</span></footer>
  </div>
}
