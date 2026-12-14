import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { DateValue } from '../components/institutions/InstitutionUI'
import api from '../services/api'
import { decisionLabels, evidenceLimitations, packetDecisionOptions, reviewQueue, workflowError } from './teacherWorkflowData'
import '../components/institutions/teacher-workflow.css'

const actions = { reject: 'Reject packet', reconcile: 'Request reconciliation' }

export function EvidenceReviewQueue({ evidence, coursePath }) {
  const [filter, setFilter] = useState('unapproved')
  if (evidence.availability !== 'available') return <div className="tc-empty">
    <strong>Review queue unavailable</strong>
    <p>{evidence.availability === 'restricted' ? 'An active reviewer grant for this offering is required.' : 'Source evidence could not be verified.'}</p>
  </div>
  const rows = reviewQueue(evidence.rows, filter)
  return <div className="tw-workflow">
    <div className="tw-toolbar">
      <label>Decision state<select value={filter} onChange={event => setFilter(event.target.value)}>
        <option value="">All packets</option>
        {Object.entries(decisionLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
      <p role="status">{rows.length} {rows.length === 1 ? 'packet' : 'packets'}</p>
    </div>
    {rows.length === 0 && <p className="tc-empty">No packets match this view.</p>}
    <ul className="tw-list">{rows.map(row => <li key={row.packet_id}>
      <div>
        <p className="iw-eyebrow">Moodle · Packet {row.packet_id} · Attempt {row.attempt_id}</p>
        <h3>{row.title}</h3>
        <p><strong>{row.score}/{row.maximum_score}</strong> · {row.release_state === 'published' ? 'Published at observation' : 'Publication unknown'}</p>
      </div>
      <div>
        <span className="tw-pill">{decisionLabels[row.review_status]}</span>
        <Link className="ed-text-button" to={`${coursePath}/roster/${row.enrollment_id}/evidence/${row.packet_id}`}>Review packet</Link>
      </div>
    </li>)}</ul>
  </div>
}

export function PacketReview({ packet, base, reload }) {
  const [decision, setDecision] = useState('')
  const [confirmation, setConfirmation] = useState(null)
  const [state, setState] = useState('')
  const pending = useRef(false)
  const options = packetDecisionOptions(packet)
  const version = packet.review
  const confirmed = Boolean(confirmation && confirmation.digest === version?.digest
    && confirmation.family === version?.family && confirmation.head === version?.head
    && confirmation.decision === decision)

  async function submit(event) {
    event.preventDefault()
    if (!confirmed || !options.includes(decision) || pending.current) return
    pending.current = true
    setState('saving')
    try {
      await api.post(`${base}source-evidence/${packet.packet_id}/decisions/`, {
        confirmed: true, decision: confirmation.decision, digest: confirmation.digest,
        family: confirmation.family, expected_head: confirmation.head,
      })
      setConfirmation(null)
      setDecision('')
      setState('recorded')
      reload()
    } catch (error) {
      setState(workflowError(error))
      if ([403, 404, 409].includes(error.response?.status)) {
        setConfirmation(null)
        setDecision('')
        reload()
      }
    } finally {
      pending.current = false
    }
  }

  return <section className="tw-workflow tw-review" aria-labelledby="tw-review-heading">
    <h3 id="tw-review-heading">Review decision</h3>
    <span className="tw-pill">{decisionLabels[packet.review_status] ?? 'Review state unavailable'}</span>
    {packet.requires_reconciliation && <p className="tw-notice">Conflicting observations exist. Reconciliation is required before further review.</p>}
    {packet.blocking_reasons?.length > 0 && <ul className="tw-limits">{packet.blocking_reasons.map(reason =>
      <li key={reason}>{evidenceLimitations[reason] ?? 'An evidence prerequisite is unavailable.'}</li>)}</ul>}
    {packet.review?.digest && <details className="te-disclosure">
      <summary>Confirmed packet version</summary>
      <p>Packet {packet.packet_id} · Content digest</p><code>{packet.review.digest}</code>
    </details>}
    {!packet.review?.available && <p className="tw-notice">Read-only showcase. Decisions are available in the isolated workflow test environment.</p>}
    {options.length > 0 && <form className="tw-form" onSubmit={submit}>
      <fieldset disabled={state === 'saving'}>
        <legend>Choose an action</legend>
        {options.map(key => <label className="tw-choice" key={key}>
          <input type="radio" name="review-decision" checked={decision === key} onChange={() => { setDecision(key); setConfirmation(null) }} />
          {actions[key]}
        </label>)}
        {decision && <label className="tw-choice">
          <input type="checkbox" checked={confirmed}
            onChange={event => setConfirmation(event.target.checked ? { ...version, decision } : null)} />
          Confirm {actions[decision].toLowerCase()} for packet {packet.packet_id} at this content version.
        </label>}
        <button className="ed-button" type="submit" disabled={!confirmed}>Record decision</button>
      </fieldset>
    </form>}
    {state === 'recorded' ? <p role="status">Decision recorded in review history.</p>
      : state && state !== 'saving' && <p role="alert">{state} <button className="ed-text-button" onClick={reload}>Reload packet</button></p>}
    <details className="te-disclosure">
      <summary>Review history · {packet.decisions.length}</summary>
      {packet.decisions.length ? <ol className="tw-history">{packet.decisions.map(row =>
        <li key={row.id}><strong>{decisionLabels[row.decision]}</strong><small>{row.reviewer} · <DateValue value={row.created_at} /></small></li>)}</ol>
        : <p>No decisions recorded.</p>}
    </details>
  </section>
}
