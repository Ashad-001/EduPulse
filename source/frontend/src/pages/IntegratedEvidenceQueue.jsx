import { useEffect, useState } from 'react'
import api from '../services/api'

const unknown = 'UNKNOWN'
const time = value => value == null ? unknown : new Date(typeof value === 'number' ? value * 1000 : value).toLocaleString()
const actions = { approve: 'Approve source observation', reject: 'Reject', request_reconciliation: 'Request reconciliation' }

export default function IntegratedEvidenceQueue({ offeringId }) {
  const path = `/teacher/offerings/${offeringId}/integrated-evidence/`
  const [rows, setRows] = useState(null)
  const [page, setPage] = useState(1)
  const [hasNext, setHasNext] = useState(false)
  const [detail, setDetail] = useState(null)
  const [message, setMessage] = useState('')
  const [decision, setDecision] = useState('')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [requestId, setRequestId] = useState(null)
  const [reload, setReload] = useState(0)
  useEffect(() => {
    let current = true
    api.get(path, { params: { page } }).then(({ data }) => {
      if (current) { setRows(data.results); setHasNext(data.next != null) }
    })
      .catch(() => { if (current) setMessage('Incoming evidence could not be loaded.') })
    return () => { current = false }
  }, [path, page, reload])

  async function inspect(id) {
    setBusy(true)
    setDecision('')
    setReason('')
    setMessage('')
    setDetail(null)
    try { setDetail((await api.get(`${path}${id}/`)).data) }
    catch { setMessage('Evidence could not be verified. Refresh the queue.') }
    finally { setBusy(false) }
  }

  async function submit(event) {
    event.preventDefault()
    if (busy) return
    const { id, digest, scope_digest, mapping_version, expected_head } = detail
    setBusy(true)
    setMessage('')
    try {
      await api.post(`${path}${id}/decisions/`, {
        confirmed: true, decision, reason, digest, scope_digest, mapping_version, expected_head, request_id: requestId,
      })
      setReload(value => value + 1)
      await inspect(id)
    } catch (error) {
      setMessage(error.response?.status === 409 ? 'Evidence or review history changed. Reopen the observation.' : 'Decision could not be confirmed. Retry the same request or reopen the observation.')
    } finally { setBusy(false) }
  }

  return <section className="cw-records cw-evidence" aria-label="Incoming Moodle evidence">
    <h2>Incoming Moodle evidence</h2>
    {message && <p role="alert">{message}</p>}
    {!rows && !message && <p role="status">Loading incoming evidence…</p>}
    {rows?.length === 0 && <p>No Moodle evidence for this offering.</p>}
    <ul className="cw-evidence-list">{rows?.map(row => <li key={row.id}>
      <button type="button" aria-pressed={detail?.id === row.id} disabled={busy} onClick={() => inspect(row.id)}>
        {row.facts.name} · {row.learner} · {row.facts.score == null ? row.facts.result_state : `${row.facts.score}/${row.facts.maximum}`} · {row.status.replaceAll('_', ' ')}
      </button>
    </li>)}</ul>
    {(page > 1 || hasNext) && <nav className="iw-pagination" aria-label="Evidence queue pages">
      <button disabled={page === 1 || busy} onClick={() => { setRows(null); setPage(page - 1) }}>Previous</button>
      <button disabled={!hasNext || busy} onClick={() => { setRows(null); setPage(page + 1) }}>Next</button>
    </nav>}
    {detail && <article className="ed-card cw-evidence-detail">
      <h3>{detail.facts.name} · {detail.learner}</h3>
      <section className="cw-evidence-source">
      <h4>Moodle source facts</h4>
      <dl>
        <dt>Score</dt><dd>{detail.facts.score == null ? detail.facts.result_state : `${detail.facts.score}/${detail.facts.maximum}`}</dd>
        <dt>Course / context</dt><dd>{detail.course_id} / {detail.context_id}</dd>
        <dt>Attempt or submission</dt><dd>{detail.facts.attempt_or_submission_id ?? unknown} · {detail.facts.activity_state}</dd>
        <dt>Gradebook item / row</dt><dd>{detail.facts.grade_item_id} / {detail.facts.grade_row_id ?? unknown}</dd>
        <dt>Observed / retrieved</dt><dd>{time(detail.observed_at)} / {time(detail.retrieved_at)}</dd>
        <dt>Completed or submitted</dt><dd>{time(detail.facts.event_at ?? detail.facts.verified_submission?.occurred_at)}</dd>
        <dt>Gradebook modified</dt><dd>{time(detail.facts.grade_modified_at)}</dd>
        <dt>First publication / historical coverage / provider revision</dt>
        <dd>{time(detail.facts.publication_at)} / {detail.facts.historical_coverage?.toUpperCase() ?? unknown} / {detail.facts.provider_revision ?? unknown}</dd>
      </dl>
      </section>
      <section className="cw-evidence-history">
      <h4>EduPulse review history</h4>
      {detail.reconciliation_required && <p>Reconciliation is required before approval.</p>}
      {detail.decisions.length === 0 && <p>Pending review</p>}
      <ol>{detail.decisions.map(item => <li key={item.id}>{actions[item.decision]} · Reviewer {item.reviewer_id} · {time(item.created_at)}{item.reason && ` · ${item.reason}`}</li>)}</ol>
      <div className="cw-evidence-actions">{Object.entries(actions).map(([key, label]) => <button className="ed-button"
        key={key} type="button" disabled={busy || (key !== 'request_reconciliation' && detail.reconciliation_required) ||
          (key === 'approve' && !detail.can_approve)}
        onClick={() => { setDecision(key); setReason(''); setRequestId(crypto.randomUUID()) }}>{label}</button>)}</div>
      {decision && <form className="cw-evidence-confirm" onSubmit={submit}>
        <p>{decision === 'approve' ? 'Accept this Moodle observation at its recorded time. This review does not publish a grade.' : actions[decision]}</p>
        <label>Reason <textarea maxLength={1000} required={decision !== 'approve'} value={reason}
          onChange={event => { setReason(event.target.value); setRequestId(crypto.randomUUID()) }} /></label>
        <div className="cw-evidence-actions">
          <button className="ed-button" type="submit" disabled={busy}>Confirm decision</button>
          <button className="ed-button" type="button" disabled={busy} onClick={() => setDecision('')}>Cancel</button>
        </div>
      </form>}
      </section>
    </article>}
  </section>
}
