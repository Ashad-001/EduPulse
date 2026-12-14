import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { DateValue, InstitutionState } from '../components/institutions/InstitutionUI'
import api from '../services/api'
import { supportKinds, supportStatuses, workflowError } from './teacherWorkflowData'
import { ruleLabels, supportPath } from './academicAttentionData'
import '../components/institutions/teacher-workflow.css'

function ConfirmedForm({ path, children, payload, onSaved, reload, label }) {
  const [confirmed, setConfirmed] = useState(false)
  const [state, setState] = useState({ saving: false, error: null })
  const request = useRef(null)
  const busy = useRef(false)

  async function submit(event) {
    event.preventDefault()
    if (!confirmed || busy.current) return
    busy.current = true
    request.current ??= { ...payload(new FormData(event.currentTarget)), request_id: crypto.randomUUID(), confirmed: true }
    setState({ saving: true, error: null })
    try {
      const { data } = await api.post(path, request.current)
      request.current = null
      setConfirmed(false)
      setState({ saving: false, error: null })
      onSaved(data)
    } catch (error) {
      const status = error.response?.status
      if (status >= 400 && status < 500) request.current = null
      setState({ saving: false, error: workflowError(error), retry: Boolean(request.current),
        refresh: [403, 404, 409].includes(status) })
    } finally {
      busy.current = false
    }
  }

  return <form className="tw-form" onSubmit={submit}>
    <fieldset disabled={state.saving || state.refresh || state.retry}>{children}</fieldset>
    <label className="tw-choice"><input type="checkbox" checked={confirmed}
      disabled={state.saving || state.refresh} onChange={event => setConfirmed(event.target.checked)} />
      I reviewed the details and confirm this action.
    </label>
    <button className="ed-button" type="submit" disabled={!confirmed || state.saving || state.refresh}>{state.retry ? 'Retry same submission' : label}</button>
    {state.saving && <p role="status">Recording…</p>}
    {state.error && <p role="alert">{state.error} {(state.retry || state.refresh) &&
      <button className="ed-text-button" type="button" onClick={reload}>Refresh workflow</button>}</p>}
  </form>
}

const value = (fields, name) => String(fields.get(name) ?? '').trim()

function NewPlan({ base, signal, onSaved, reload }) {
  return <ConfirmedForm path={base} label="Create support plan" onSaved={onSaved} reload={reload}
    payload={form => ({
      kind: value(form, 'kind'), concern: value(form, 'concern'), evidence_note: value(form, 'evidence_note'),
      action_plan: value(form, 'action_plan'), follow_up_on: value(form, 'follow_up_on') || null,
      signal_selector: signal ? { category: signal.category, topic: signal.topic, digest: signal.digest } : null,
    })}>
    <legend>Plan details</legend>
    <label>Support action<select name="kind">{Object.entries(supportKinds).map(([key, label]) =>
      <option key={key} value={key}>{label}</option>)}</select></label>
    <label>Teacher concern<textarea required name="concern" maxLength={500} rows={2} /></label>
    <label>Supporting evidence or teacher observation<textarea required name="evidence_note" maxLength={500} rows={2} /></label>
    <label>Action plan<textarea required name="action_plan" maxLength={1000} rows={3} /></label>
    <label>Follow-up date<input type="date" name="follow_up_on" required /></label>
  </ConfirmedForm>
}

function SupportPlan({ plan, base, profilePath, onSaved, reload }) {
  const [editing, setEditing] = useState(false)
  const latest = plan.events.at(-1)
  return <article className="tw-plan">
    <header><h3>{supportKinds[plan.kind]}</h3><span className="tw-pill">{supportStatuses[plan.state]}</span></header>
    <p>{plan.action_plan}</p>
    <p className="tw-meta">{plan.responsible_teacher} · Created <DateValue value={plan.created_at} />
      {latest.follow_up_on && <> · Follow-up <DateValue value={latest.follow_up_on} dateOnly /></>}</p>
    <details className="te-disclosure">
      <summary>Concern and supporting evidence</summary>
      <p>{plan.concern}</p><p>{plan.evidence_note}</p>
      {plan.signal && <>
        <p>{ruleLabels[plan.signal.category]} · {plan.signal.policy_id} / {plan.signal.policy_version}</p>
        <ul>{plan.signal.evidence.map(row => <li key={row.reference}>
          <Link className="ed-text-button" to={supportPath(profilePath, row.assessment_id)}>{row.title}</Link>
        </li>)}</ul>
      </>}
    </details>
    <details className="te-disclosure">
      <summary>Support timeline · {plan.events.length}</summary>
      <ol className="tw-history">{plan.events.map(event => <li key={event.sequence}>
        <strong>{supportStatuses[event.status]}</strong>
        <small>{event.teacher} · <DateValue value={event.occurred_at} /></small>
        {event.follow_up_on && <small>Follow-up <DateValue value={event.follow_up_on} dateOnly /></small>}
        {event.note && <p>{event.note}</p>}
        {event.outcome && <p><strong>Outcome</strong> {event.outcome}</p>}
      </li>)}</ol>
    </details>
    {plan.next_statuses.length > 0 && <button type="button" className="ed-text-button"
      aria-expanded={editing} onClick={() => setEditing(value => !value)}>{editing ? 'Cancel update' : 'Record follow-up'}</button>}
    {editing && <ConfirmedForm path={`${base}${plan.id}/events/`} label="Save follow-up" onSaved={onSaved} reload={reload}
      payload={form => ({
        status: value(form, 'status'), follow_up_on: value(form, 'follow_up_on') || null,
        note: value(form, 'note'), outcome: value(form, 'outcome'), expected_sequence: latest.sequence,
      })}>
      <legend>Follow-up and outcome</legend>
      <label>Support status<select name="status">{plan.next_statuses.map(status =>
        <option value={status} key={status}>{supportStatuses[status]}</option>)}</select></label>
      <label>Next follow-up<input type="date" name="follow_up_on" defaultValue={latest.follow_up_on ?? ''} /></label>
      <label>Teacher note<textarea name="note" maxLength={1000} rows={2} /></label>
      <label>Outcome <small>Required to complete or close a plan</small><textarea name="outcome" maxLength={1000} rows={2} /></label>
    </ConfirmedForm>}
  </article>
}

export default function TeacherSupport({ base, profilePath, attention, enabled, onChange }) {
  const [params] = useSearchParams()
  const requested = params.get('signal')
  const selectedPlan = params.get('plan')
  const signal = attention?.signals?.find(item => item.digest === requested)
  const [state, setState] = useState({ loading: true })
  const [page, setPage] = useState(1)
  const [revision, setRevision] = useState(0)
  const [creating, setCreating] = useState(Boolean(requested))
  const [message, setMessage] = useState('')
  const reload = useCallback(() => setRevision(value => value + 1), [])
  useEffect(() => { if (requested) setCreating(true) }, [requested])
  useEffect(() => {
    if (!enabled) return undefined
    const controller = new AbortController()
    api.get(base, { params: { page, plan: selectedPlan }, signal: controller.signal }).then(({ data }) => {
      if (!controller.signal.aborted) setState({ data })
    }).catch(() => {
      if (!controller.signal.aborted) setState({ error: true })
    })
    return () => controller.abort()
  }, [base, enabled, page, revision, selectedPlan])
  if (!enabled || state.data?.available === false) return <p className="tc-empty">Support plans are unavailable in this read-only showcase.</p>
  if (state.loading) return <InstitutionState title="Loading support plans" loading />
  if (state.error) return <InstitutionState title="Support plans unavailable" onRetry={reload} />

  const saved = () => {
    setMessage('Saved to the support timeline.')
    setCreating(false)
    setPage(1)
    reload()
    onChange?.()
  }
  return <div className="tw-workflow">
    {selectedPlan && <Link className="ed-text-button" to={`${profilePath}?view=support`}>View all support plans</Link>}
    {message && <p role="status">{message}</p>}
    {requested && !signal ? <p className="tw-notice">The selected advisory signal is no longer available. <Link to={`${profilePath}?view=attention`}>Review current signals</Link></p>
      : <>
        {signal && <p className="tw-notice">Starting from {ruleLabels[signal.category]}. The server verifies the evidence again when you confirm.</p>}
        <button type="button" className="ed-button tw-start" aria-expanded={creating}
          onClick={() => setCreating(value => !value)}>{creating ? 'Cancel new plan' : 'Start support plan'}</button>
        {creating && <NewPlan key={revision} base={base} signal={signal} onSaved={saved} reload={reload} />}
      </>}
    <p className="tw-notice">A new plan starts as Planned. Record an Active status when support begins.
      The performance comparison uses that recorded start time and needs at least two eligible released
      assessments from the same verified series on each side of it.</p>
    {state.data.results.length === 0 && <p className="tc-empty">No support plans have been recorded for this enrollment.</p>}
    {state.data.results.map(plan => <SupportPlan key={`${plan.id}:${plan.events.at(-1).sequence}:${revision}`}
      plan={plan} base={base} profilePath={profilePath} onSaved={saved} reload={reload} />)}
    {(state.data.previous || state.data.next) && <nav className="tw-toolbar" aria-label="Support plan pages">
      <button type="button" className="ed-button" disabled={!state.data.previous} onClick={() => setPage(value => value - 1)}>Previous</button>
      <span>Page {page}</span>
      <button type="button" className="ed-button" disabled={!state.data.next} onClick={() => setPage(value => value + 1)}>Next</button>
    </nav>}
  </div>
}
