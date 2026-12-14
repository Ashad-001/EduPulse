import { useEffect, useRef, useState } from 'react'
import api from '../../services/api'
import './award-support.css'

export function AwardSupport({ path, checkpoint, active, learner, course }) {
  const [summary, setSummary] = useState(null)
  const [generating, setGenerating] = useState(false)
  const [error, setError] = useState(false)
  const [draft, setDraft] = useState(null)
  const dialog = useRef(null)
  const trigger = useRef(null)
  const sendLock = useRef(false)
  const request = useRef(null)

  useEffect(() => () => request.current?.abort(), [])
  useEffect(() => {
    const element = dialog.current
    if (draft && !element.open) element.showModal()
    if (draft?.stage === 'sent' || draft?.error) element.querySelector('[data-delivery-focus]')?.focus()
  }, [draft])

  async function generate() {
    if (request.current) return
    const controller = new AbortController()
    request.current = controller
    setGenerating(true)
    setSummary(null)
    setError(false)
    try {
      const { data } = await api.post(path + 'explanation/', {}, {
        params: { checkpoint }, signal: controller.signal,
      })
      if (!controller.signal.aborted) setSummary(data)
    } catch {
      if (!controller.signal.aborted) setError(true)
    } finally {
      request.current = null
      if (!controller.signal.aborted) setGenerating(false)
    }
  }

  function close() {
    if (sendLock.current) return
    dialog.current.close()
  }

  function clearDraft() {
    setDraft(null)
    trigger.current?.focus()
  }

  async function send() {
    if (sendLock.current || draft.stage !== 'preview') return
    sendLock.current = true
    setDraft({ ...draft, stage: 'sending' })
    try {
      await api.post(path + 'support/', {
        request_id: draft.id, checkpoint, body: draft.body.trim(), confirmed: true,
        ...(draft.factSet ? { fact_set: draft.factSet } : {}),
      }, { timeout: 15000 })
      setDraft({ ...draft, stage: 'sent' })
    } catch (failure) {
      setDraft({ ...draft, stage: 'preview', error: failure.response?.status === 409 ? 'conflict' : 'retry' })
    } finally {
      sendLock.current = false
    }
  }

  return <section className="at-panel aw-support" id="academic-summary" aria-labelledby="aw-summary">
    <div className="aw-support-heading">
      <div><h2 id="aw-summary">Academic summary</h2>
        {!summary && <p>Explain the evidence at this checkpoint or draft a private message.</p>}</div>
      <div className="aw-support-actions">
        <button type="button" className="ed-button" disabled={generating} onClick={generate}>
          {generating ? 'Generating…' : summary ? 'Regenerate explanation' : 'Generate explanation'}
        </button>
        {checkpoint === active && <button type="button" ref={trigger} className="ed-button aw-support-primary" onClick={() => setDraft({
          stage: 'edit', body: summary?.draft ?? '', source: summary?.source,
          factSet: summary?.fact_set, id: crypto.randomUUID(),
        })}>Write support message</button>}
      </div>
    </div>
    {checkpoint !== active && <p>Sending is available from the active checkpoint.</p>}
    {generating && <p role="status">Preparing an explanation from verified academic evidence.</p>}
    {error && <p role="alert">The explanation could not load. The evidence below remains available.</p>}
    {summary && <div aria-live="polite" className="aw-summary-results">
      <span className="aw-support-tag">{summary.source === 'local_model' ? 'Local AI · Evidence checked' : 'Deterministic fallback'}</span>
      <p>{summary.lead}</p>
      <ul>{summary.evidence.map(fact => <li key={fact.id}>{fact.claim}</li>)}</ul>
      {summary.limitations.map(limit => <p className="aw-support-muted" key={limit}>{limit}</p>)}
      <details><summary>Supporting evidence</summary>
        <ul>{summary.evidence.map(fact => <li key={fact.id}><strong>{fact.claim}</strong>
          {fact.details.length > 0 && <ul>{fact.details.map((detail, index) => <li key={index}>{detail}</li>)}</ul>}</li>)}</ul>
        {summary.student_summary.length > 0 && <><h3>Student-safe explanation</h3>
          <ul>{summary.student_summary.map(claim => <li key={claim}>{claim}</li>)}</ul></>}
      </details>
    </div>}
    <dialog ref={dialog} className="aw-support-dialog" aria-labelledby="aw-compose-title"
      onClose={clearDraft} onCancel={event => { event.preventDefault(); close() }}>
      {draft && <>
        <header><div><h2 id="aw-compose-title">{draft.stage === 'sent' ? 'Message delivered' : 'Support message'}</h2>
          <p>{learner} · {course}</p></div>
          <button type="button" aria-label="Close support message" data-delivery-focus={draft.error ? "" : undefined} disabled={draft.stage === 'sending'} onClick={close}>×</button></header>
        {draft.stage === 'edit' ? <>
          {draft.source && <p className="aw-support-muted">{draft.source === 'local_model' ? 'AI-selected draft' : 'Template draft'} · Edit before sending</p>}
          <label htmlFor="aw-draft">Message to {learner}</label>
          <textarea id="aw-draft" value={draft.body} autoFocus maxLength={1000} rows={6}
            onChange={event => setDraft({ ...draft, body: event.target.value })} />
          <footer><button type="button" className="ed-button aw-support-primary" disabled={!draft.body.trim()}
            onClick={() => setDraft({ ...draft, stage: 'preview' })}>Preview message</button></footer>
        </> : draft.stage === 'sent' ? <>
          <p role="status">The message is available in {learner}’s EduPulse inbox.</p>
          <footer><button type="button" className="ed-button aw-support-primary" data-delivery-focus onClick={close}>Done</button></footer>
        </> : <>
          <h3>Message preview</h3><p className="aw-message-body">{draft.body.trim()}</p>
          <p className="aw-support-muted">Sending delivers this exact text to {learner}.</p>
          {draft.error && <p role="alert">{draft.error === 'conflict'
            ? 'The evidence or request changed. Close this preview and review the evidence before sending.'
            : 'Delivery was not confirmed. You can retry this exact message.'}</p>}
          <footer><button type="button" className="ed-button" disabled={draft.stage === 'sending' || Boolean(draft.error)}
            onClick={() => setDraft({ ...draft, stage: 'edit' })}>Back to edit</button>
            <button type="button" className="ed-button aw-support-primary" disabled={draft.stage === 'sending' || draft.error === 'conflict'}
              onClick={send}>{draft.stage === 'sending' ? 'Sending…' : 'Send message'}</button></footer>
        </>}
      </>}
    </dialog>
  </section>
}

export function AwardInbox({ institution, offering }) {
  const path = '/institutions/' + institution + '/award-messages/'
  const [state, setState] = useState(null)
  const [error, setError] = useState(false)
  const [opened, setOpened] = useState(null)
  const [opening, setOpening] = useState(false)
  const [revision, setRevision] = useState(0)
  const [unavailable, setUnavailable] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    api.get(path, { signal: controller.signal, params: offering ? { offering } : {} }).then(({ data }) => {
      if (!controller.signal.aborted) { setState(data); setError(false) }
    }).catch(failure => {
      if (controller.signal.aborted) return
      if (failure.response?.status === 404) setUnavailable(true)
      else setError(true)
    })
    return () => controller.abort()
  }, [path, offering, revision])

  async function open(id) {
    setOpening(true)
    setError(false)
    try {
      const { data } = await api.post(path + id + '/open/')
      setOpened(data)
      setRevision(value => value + 1)
    } catch { setError(true) }
    finally { setOpening(false) }
  }

  if (unavailable) return null
  return <section id="teacher-messages" className="sw-panel aw-inbox" aria-labelledby="aw-inbox">
    <div className="aw-support-heading"><h2 id="aw-inbox">Teacher messages</h2>
      {state && <span className="aw-support-tag">{state.unread} unread</span>}</div>
    {error ? <p role="alert">The inbox could not load. <button type="button" onClick={() => setRevision(value => value + 1)}>Try again</button></p>
      : !state && <p role="status">Loading messages…</p>}
    {state?.items.length === 0 && <p>Messages your teachers send you will appear here.</p>}
    {state?.items.length > 0 && <ul className="aw-inbox-list">
      {state.items.map(item => <li key={item.id}>
        <button type="button" disabled={opening} aria-expanded={opened?.id === item.id} onClick={() => open(item.id)}>
          <strong>{item.teacher}</strong><span>{item.course}</span><span>{item.read ? 'Read' : 'Unread'}</span>
        </button>
        {opened?.id === item.id && <div className="aw-inbox-open" role="region" aria-label="Opened teacher message">
          <time dateTime={opened.sent_at}>{new Date(opened.sent_at).toLocaleString()}</time>
          <p className="aw-message-body">{opened.body}</p>
          <button type="button" className="ed-button" onClick={() => setOpened(null)}>Close message</button>
        </div>}
      </li>)}
    </ul>}
  </section>
}
