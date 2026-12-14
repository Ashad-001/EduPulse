import { useEffect, useRef, useState } from 'react'
import api from '../../services/api'
import { checkpointName } from './awardCheckpoint.mjs'
import './award-sync.css'

const timestamp = date => new Date(date).toLocaleString('en-GB', { timeZone: 'UTC', timeZoneName: 'short' })
const academicDate = date => new Date(date).toLocaleDateString('en-GB', { timeZone: 'UTC', dateStyle: 'medium' })

export function SyncAudit({ sync }) {
  if (!sync) return null
  return <dl className="aw-sync-audit">
    <dt>Synthetic source</dt><dd>{sync.source}</dd>
    <dt>Academic cutoff</dt><dd>{checkpointName(sync.checkpoint)} · {timestamp(sync.academic_cutoff)}</dd>
    <dt>Recorded sync</dt><dd>{timestamp(sync.synchronized_at)}</dd>
    <dt>Evidence batch</dt><dd>{sync.fixture_digest}</dd>
  </dl>
}

export function AwardSyncControl({ institution }) {
  const url = '/institutions/' + institution + '/award-sync/'
  const [state, setState] = useState(null)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const [result, setResult] = useState(null)
  const [reload, setReload] = useState(0)
  const dialog = useRef(null)
  const busy = useRef(false)
  const trigger = useRef(null)
  const authorization = state?.next?.publication_authorization
  const canSynchronize = authorization === 'current'

  useEffect(() => {
    const controller = new AbortController()
    api.get(url, { signal: controller.signal }).then(({ data }) => {
      setState(data)
      setError('')
    }).catch(failure => {
      if (!controller.signal.aborted) setError(failure.response?.status === 404
        ? 'Synchronization is unavailable in this workspace.' : 'Could not load the synthetic checkpoint.')
    })
    return () => controller.abort()
  }, [url, reload])

  function close() {
    if (busy.current) return
    dialog.current.close()
    trigger.current?.focus()
  }

  async function synchronize() {
    if (busy.current || !canSynchronize) return
    busy.current = true
    setPending(true)
    setError('')
    try {
      const { data } = await api.post(url, { current: state.checkpoint, target: state.next.checkpoint, confirmed: true })
      setResult(data)
      busy.current = false
      close()
      setState({ ...state, checkpoint: data.checkpoint, next: null, last_sync: data })
      setReload(value => value + 1)
    } catch (failure) {
      const status = failure.response?.status
      setError(status === 409 ? 'The checkpoint or evidence changed. Close and reload the plan.'
        : status === 403 ? 'Current publication authority is required for the batch.'
          : 'The operation was not confirmed. Retry the same checkpoint request.')
    } finally {
      busy.current = false
      setPending(false)
    }
  }

  return <section className="at-panel aw-sync" aria-labelledby="aw-sync-title">
    <header><div><h2 id="aw-sync-title">Synthetic academic synchronization</h2>
      <p>Advance the fictional semester for teacher and student workspaces.</p></div>
      {state?.next && <button type="button" className="ed-button aw-support-primary" ref={trigger} disabled={!canSynchronize}
        onClick={() => dialog.current.showModal()}>Simulate sync</button>}</header>
    {state ? <dl className="aw-sync-steps"><div><dt>Active checkpoint</dt><dd>{checkpointName(state.checkpoint)}</dd></div>
      <div><dt>Next checkpoint</dt><dd>{state.next ? checkpointName(state.next.checkpoint) : 'None available'}</dd></div></dl>
      : !error && <p role="status">Loading checkpoint…</p>}
    {state && <p>Source {state.source}</p>}
    {state?.next && !canSynchronize && <div role="status" className="aw-sync-blocked">
      <strong>Synchronization is blocked</strong>
      <p>{authorization === 'expired' ? 'Required publication authorization has expired.'
        : 'Required publication authorization is unavailable.'} No academic changes have been made by this check.</p>
    </div>}
    {error && <p role="alert">{error} <button type="button" className="ed-button"
      onClick={() => { setError(''); setReload(value => value + 1) }}>Reload</button></p>}
    {(result ?? state?.last_sync) && <div role="status" className="aw-sync-result">
      <strong>{checkpointName((result ?? state.last_sync).checkpoint)} synchronization complete</strong>
      <p>{(result ?? state.last_sync).observations} observations made available · {(result ?? state.last_sync).released} new release events · {(result ?? state.last_sync).notifications} grade updates</p>
      <p>Recorded {timestamp((result ?? state.last_sync).synchronized_at)}</p><details><summary>Source and audit</summary><SyncAudit sync={result ?? state.last_sync} /></details></div>}
    <dialog ref={dialog} className="aw-support-dialog" aria-labelledby="aw-sync-confirm"
      onCancel={event => { event.preventDefault(); close() }}>
      <h2 id="aw-sync-confirm">Advance the fictional semester?</h2>
      {state?.next && <><p>{checkpointName(state.checkpoint)} → {checkpointName(state.next.checkpoint)}</p>
        <p>{state.next.observations} eligible observations · {state.next.releases} new release events</p>
        <p>Source {state.source}. This updates the active academic checkpoint. Historical preview remains read-only.</p></>}
      {error && <p role="alert">{error}</p>}
      <footer><button type="button" className="ed-button" autoFocus disabled={pending} onClick={close}>Cancel</button>
        <button type="button" className="ed-button aw-support-primary" disabled={pending || !canSynchronize}
          onClick={synchronize}>{pending ? 'Synchronizing…' : 'Confirm synchronization'}</button></footer>
    </dialog>
  </section>
}

const outcomes = {
  improved: 'Subsequent improvement observed', deteriorated: 'Subsequent deterioration observed',
  no_meaningful_change: 'No meaningful change observed', insufficient: 'Not enough comparable evidence yet',
}

function FollowUpItem({ item }) {
  const points = [...item.before, ...item.after]
  const boundary = new Date(item.boundary).getTime()
  const times = [...points.map(point => new Date(point.submitted_at).getTime()), boundary]
  const earliest = Math.min(...times)
  const span = Math.max(1, Math.max(...times) - earliest)
  const position = date => 34 + 332 * (new Date(date).getTime() - earliest) / span
  const height = percent => 133 - percent * 1.05
  return <article className="aw-follow-item">
    <strong>{outcomes[item.status]}</strong>
    <p className="aw-follow-action">{item.action}</p>
    <p className="aw-follow-meta">Support at {checkpointName(item.checkpoint)} · Sent {timestamp(item.sent_at)}</p><div className="aw-follow-layout">
    <dl className="aw-sync-steps">
      <div><dt>Before · {item.before.length} {item.before.length === 1 ? 'result' : 'results'}</dt>
        <dd>{item.before_mean == null ? '—' : Number(item.before_mean).toFixed(1) + '%'}</dd></div>
      <div><dt>After · {item.after.length} {item.after.length === 1 ? 'result' : 'results'}</dt>
        <dd>{item.after_mean == null ? '—' : Number(item.after_mean).toFixed(1) + '%'}</dd></div>
      {item.change != null && <div><dt>Change</dt><dd>{Number(item.change) > 0 ? '+' : ''}{Number(item.change).toFixed(1)} pp</dd></div>}
    </dl>
    {points.length > 0 && <figure className="aw-follow-chart">
      <svg viewBox="0 0 392 158" role="img" aria-label="Chronological marks as percentages, with an academic support checkpoint marker">
        {[0, 50, 100].map(percent => <g key={percent}><line x1="28" x2="374" y1={height(percent)} y2={height(percent)} stroke="var(--ed-border, #d9ded8)" />
          <text x="0" y={height(percent) + 3}>{percent}%</text></g>)}
        <line className="aw-follow-marker" x1={position(item.boundary)} x2={position(item.boundary)} y1="16" y2="138" />
        <text x={Math.min(360, Math.max(35, position(item.boundary)))} y="11" textAnchor="middle">Support</text>
        {points.map(point => <circle key={point.revision_id} className={'aw-follow-' + point.phase}
          cx={position(point.submitted_at)} cy={height(point.percent)} r="5">
          <title>{point.assessment} · {point.score}/{point.maximum} · {academicDate(point.submitted_at)}</title></circle>)}
        <text x="34" y="154">{academicDate(earliest)}</text>
        <text x="366" y="154" textAnchor="end">{academicDate(earliest + span)}</text>
      </svg>
    </figure>}</div>
    <p>{item.causal_limit}</p>
    <details><summary>Compared evidence and limitations</summary>
      {!item.baseline_verified && <p>The original baseline could not be verified.</p>}
      <p>{item.category && <strong>{item.category === "quiz" ? "Quiz comparison. " : "Assignment comparison. "}</strong>}The comparison uses the same assessment category and maximum, with at least {item.minimum} eligible results per window and a {item.threshold}-percentage-point threshold. Work submitted before support is excluded from the after window.</p>
      {points.length > 0 && <ul>{points.map(point => <li key={point.revision_id}>
        {point.phase === 'before' ? 'Before' : 'After'} · {academicDate(point.submitted_at)} · {point.assessment} · {point.score}/{point.maximum}
      </li>)}</ul>}
    </details>
  </article>
}

export function AwardFollowUp({ items }) {
  return <section className="at-panel aw-follow" id="follow-up" aria-labelledby="aw-follow-title">
    <h2 id="aw-follow-title">Did it help?</h2>
    {items.length ? items.map(item => <FollowUpItem item={item} key={item.id} />)
      : <p>Teacher support actions for this learner will appear here.</p>}
  </section>
}

export function AwardGradeUpdates({ institution, offering }) {
  const root = '/institutions/' + institution
  const url = root + (offering ? '/offerings/' + offering : '') + '/award-grade-updates/'
  const [data, setData] = useState(null)
  const [error, setError] = useState(false)
  const [available, setAvailable] = useState(true)
  const [reading, setReading] = useState(null)

  useEffect(() => {
    const controller = new AbortController()
    api.get(url, { signal: controller.signal }).then(({ data: payload }) => {
      if (!controller.signal.aborted) { setData(payload); setError(false) }
    }).catch(failure => {
      if (controller.signal.aborted) return
      if (failure.response?.status === 404) setAvailable(false)
      else setError(true)
    })
    return () => controller.abort()
  }, [url])

  async function markRead(item) {
    if (reading != null) return
    setReading(item.id)
    try {
      await api.post(root + '/award-grade-updates/' + item.id + '/read/')
      setData(previous => ({ unread: previous.unread - 1, items: previous.items.map(row =>
        row.id === item.id ? { ...row, read: true } : row) }))
      setError(false)
    } catch { setError(true) }
    finally { setReading(null) }
  }

  if (!available) return null
  return <section className="as-panel aw-grade-updates" aria-labelledby="aw-grade-updates">
    <header><h2 id="aw-grade-updates">Grade updates</h2>{data && <span className="aw-support-tag">{data.unread} unread</span>}</header>
    {error && <p role="alert">Grade updates could not be refreshed.</p>}
    {!data && !error && <p role="status">Loading grade updates…</p>}
    {data?.items.length === 0 && <p>Newly available grades will appear here.</p>}
    {data?.items.length > 0 && <ul>{data.items.map(item => <li key={item.id}>
      <div><strong>{item.assessment}</strong><small>{item.course} · {timestamp(item.time)}</small></div>
      {item.read ? <span>Read</span> : <button type="button" className="ed-button" disabled={reading != null}
        onClick={() => markRead(item)}>{reading === item.id ? 'Saving…' : 'Mark as read'}</button>}
    </li>)}</ul>}
  </section>
}
