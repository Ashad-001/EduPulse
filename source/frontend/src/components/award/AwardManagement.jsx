import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import api from '../../services/api'
import { errorMessage } from './awardAdmin.mjs'
import { checkpointName } from './awardCheckpoint.mjs'
import './award-management.css'

const visualFreeze = import.meta.env.VITE_EDUPULSE_AWARD_VISUAL_FREEZE === '1'
const operationalTime = value => new Date(value).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC' }) + ' UTC'
const progress = { unreviewed: 'Awaiting teacher review', reviewed: 'Current evidence reviewed', changed: 'Academic evidence changed. Review again.' }

function useManagement(url, params) {
  const [state, setState] = useState(null)
  const [error, setError] = useState('')
  const [version, setVersion] = useState(0)
  useEffect(() => {
    const request = new AbortController()
    api.get(url, { params: params ? { checkpoint: params } : undefined, signal: request.signal }).then(({ data }) => {
      if (!request.signal.aborted) { setState(data); setError('') }
    }).catch(failure => {
      if (!request.signal.aborted) setError(errorMessage(failure))
    })
    return () => request.abort()
  }, [url, params, version])
  return { state, error, reload: () => setVersion(value => value + 1) }
}

function History({ history }) {
  const gpa = value => visualFreeze && value != null && Number.isFinite(Number(value))
    ? Number(value).toFixed(2) : value
  if (!history) return null
  return <section className="at-panel am-history" aria-labelledby="am-history-title">
    <div><h2 id="am-history-title">Related academic history</h2>
      <p>Prior-course context stays separate from current academic attention.</p></div>
    {history.state === 'available' ? <>
      <dl><div><dt>Subject</dt><dd>{history.subject}</dd></div>
        <div><dt>Related courses</dt><dd>{history.count}</dd></div>
        <div><dt>Related grade-point average</dt><dd>{gpa(history.average)}</dd></div>
        <div><dt>Overall historical GPA</dt><dd>{gpa(history.overall)}</dd></div>
        <div><dt>Most recent related term</dt><dd>Prior term {history.last_term}</dd></div></dl>
      <p>{history.basis}</p>
    </> : <p>At least two verified related prior courses are required.</p>}
  </section>
}

const prompts = {
  note: ['Private support note', 'Add private note', 'Only you can read this note in the assigned report.'],
  follow_up: ['Plan a follow-up', 'Schedule follow-up', 'The date uses the operational calendar. No message is sent.'],
  feedback: ['Assessment feedback', 'Save private draft', 'The learner can see the feedback only after explicit release.'],
}
const primary = 'ed-button aw-support-primary'

function Editor({ mode, state, close, submit, busy, error }) {
  const dialog = useRef(null)
  const [preview, setPreview] = useState(null)
  const [title, actionLabel, help] = prompts[mode]
  useEffect(() => {
    const target = dialog.current
    target.showModal()
    return () => target.close()
  }, [])
  function prepare(event) {
    event.preventDefault()
    const data = Object.fromEntries(new FormData(event.currentTarget))
    const target = mode === 'feedback' ? { grade: Number(data.grade) } : { support: Number(data.support) }
    setPreview({ ...target, body: data.body.trim(), ...(mode === 'follow_up' ? { review_on: data.review_on } : {}) })
  }
  return <dialog ref={dialog} className="aw-support-dialog am-dialog" aria-labelledby="am-form-title"
    onCancel={event => { event.preventDefault(); if (!busy) close() }}>
    <header><div><h2 id="am-form-title">{title}</h2><p>{help}</p></div>
      <button className="ed-button" type="button" disabled={busy} onClick={close}>Close</button></header>
    {error && <p role="alert" className="am-error">{error}</p>}
    <form className="am-fields" onSubmit={prepare} hidden={Boolean(preview)}>
      <label>{mode === 'feedback' ? 'Released assessment' : 'Support record'}
        {mode === 'feedback' ? <select required name="grade" defaultValue="" aria-label="Released assessment">
          <option value="">Choose a result</option>{state.grades.map(grade => <option key={grade.id} value={grade.id}>
            {grade.assessment} · {Number(grade.score)}/{Number(grade.maximum)}</option>)}
        </select> : <select required name="support" defaultValue={state.supports.length === 1 ? state.supports[0].id : ''} aria-label="Support record">
          <option value="">Choose a support record</option>{state.supports.map(plan => <option key={plan.id} value={plan.id}>
            {plan.label} · {operationalTime(plan.time)}</option>)}
        </select>}
      </label>
      {mode === 'follow_up' && <label>Planned review date<input name="review_on" type="date" required /></label>}
      <label>{mode === 'note' ? 'Private note' : mode === 'feedback' ? 'Teacher feedback' : 'Follow-up purpose'}
        <textarea name="body" rows={4} maxLength={1000} required />
      </label>
      <button className={primary} type="submit">Review action</button>
    </form>
    {preview && <div className="am-confirm">
      <p>{preview.body}</p>{preview.review_on && <p>Operational review date {preview.review_on}</p>}
      <button type="button" className={primary} disabled={!preview.body || busy}
        onClick={() => submit(mode, preview)}>{actionLabel}</button>
      <button type="button" className="ed-button" disabled={busy} onClick={() => setPreview(null)}>Edit</button>
    </div>}
  </dialog>
}

export function AwardManagement({ path, checkpoint }) {
  const { state, error: loadError, reload } = useManagement(path + 'management/', checkpoint)
  const [mode, setMode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [release, setRelease] = useState(null)
  const retry = useRef(null)
  const lock = useRef(false)
  const editorTrigger = useRef(null)
  const actions = state?.actions ?? []
  function close() {
    setMode('')
    requestAnimationFrame(() => editorTrigger.current?.focus())
  }

  async function submit(action, values = {}) {
    if (lock.current) return
    const payload = { action, checkpoint, ...values }
    const signature = JSON.stringify(payload)
    if (retry.current?.signature !== signature) retry.current = { signature, key: crypto.randomUUID() }
    lock.current = true
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await api.post(path + 'management/', { ...payload, request_id: retry.current.key }, { timeout: 15000 })
      retry.current = null
      if (mode) close()
      setRelease(null)
      setNotice(action === 'review' ? 'Current evidence marked as reviewed.' : 'Support activity recorded.')
      reload()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      lock.current = false
      setBusy(false)
    }
  }

  function edit(event, value) {
    editorTrigger.current = event.currentTarget
    setError('')
    setMode(value)
  }

  return <>
    <History history={state?.history} />
    <section className="at-panel am-management" id="support-management">
      <header><div><h2>Teacher support</h2>
        {state && <p>{state.active ? progress[state.review] : 'Historical checkpoint · read-only'}</p>}</div>
      {state?.active && <button className={primary} type="button" disabled={busy || state.review === 'reviewed'}
        onClick={() => submit('review', { evidence: state.evidence })}>Mark as reviewed</button>}</header>
      {!state && !loadError && <p role="status">Loading support activities…</p>}
      {loadError && <p role="alert">{loadError} <button className="ed-button" onClick={reload}>Retry</button></p>}
      {error && !mode && <p role="alert" className="am-error">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {state?.active && <>
        <div className="am-actions">
          {state.supports.length ? <>
            <button className="ed-button" type="button" onClick={event => edit(event, 'note')}>Private note</button>
            <button className="ed-button" type="button" onClick={event => edit(event, 'follow_up')}>Plan follow-up</button>
          </> : <button className="ed-button" type="button" disabled={busy} onClick={() => submit('start_support')}>Open private support record</button>}
          <button className="ed-button" type="button" disabled={!state.feedback_authorized || !state.grades.length}
            onClick={event => edit(event, 'feedback')}>Assessment feedback</button>
        </div>
        {!state.feedback_authorized && <p>Assessment feedback requires a current offering publication grant.</p>}
        <h3>Support activity</h3>
        {actions.length ? <ol className="am-timeline">
          {actions.map(row => <li key={row.id}><div className="am-entry"><strong>{row.label}</strong>
            <small>{row.author} · {operationalTime(row.time)} · {checkpointName(row.checkpoint)}</small></div>
                        {row.assessment && <p>{row.assessment}{row.action === 'feedback' && ' · ' + ({private:'Private draft', released:'Released', withdrawn:'Withdrawn'}[row.status])}</p>}
            {row.body && <p>{row.body}</p>}
            {row.review_on && <p>Operational review date {row.review_on} · {{ open: 'Pending', complete: 'Completed', cancel: 'Cancelled' }[row.status]}</p>}
            {row.action === 'complete' && <small>Completion records the follow-up action only. See Did it help? for academic evidence.</small>}
            {row.status === 'open' && <div className="am-actions">
              <button className="ed-button" disabled={busy} onClick={() => submit('complete', { target: row.id })}>Complete follow-up</button>
              <button className="ed-button" disabled={busy} onClick={() => submit('cancel', { target: row.id })}>Cancel follow-up</button>
            </div>}
            {row.status === 'private' && state.feedback_authorized && <button className="ed-button" disabled={busy}
              onClick={() => setRelease(row)}>Review feedback release</button>}
          </li>)}
        </ol> : <p>No support activity recorded for this report.</p>}
      </>}
      {release && <div className="am-confirm" role="group" aria-label="Confirm feedback release">
        <strong>Release feedback for this learner’s {release.assessment}?</strong><p>{release.body}</p>
        <button className={primary} disabled={busy} onClick={() => submit('release', { target: release.id })}>Release feedback</button>
        <button className="ed-button" disabled={busy} onClick={() => setRelease(null)}>Cancel</button>
      </div>}
      {mode && <Editor mode={mode} state={state} close={close} submit={submit} busy={busy} error={error} />}
    </section>
  </>
}

export function AwardPending({ institution }) {
  const { state, error } = useManagement('/institutions/' + institution + '/award-pending-follow-ups/')
  if (!state?.items.length && !error) return null
  return <section className="at-panel am-pending"><h2>Pending follow-ups</h2>
    {error ? <p role="alert">{error}</p> : <ul className="at-list">{state.items.map(row => <li key={row.id}>
      <Link to={'/institutions/' + institution + '/offerings/' + row.offering + '/students/' + row.code + '#support-management'}>
        {row.learner} · {row.course}</Link><small>Operational review date {row.review_on}</small>
    </li>)}</ul>}
  </section>
}
