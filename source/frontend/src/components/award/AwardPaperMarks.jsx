import { useEffect, useRef, useState } from 'react'
import api from '../../services/api'
import { errorMessage } from './awardAdmin.mjs'
import './award-paper.css'

const visualFreeze = import.meta.env.VITE_EDUPULSE_AWARD_VISUAL_FREEZE === '1'
const states = {
  pending: 'No marks recorded', protected: 'Existing evidence protected',
  awaiting_publication: 'Awaiting publication', released: 'Released',
  excused: 'Excused', not_submitted: 'Confirmed no submission',
}
const availability = {
  ownership_unavailable: 'Local ownership for attempts and results must be configured before importing.',
  protected: 'Existing marks or participation evidence require a separate correction workflow.',
  recorded: 'The import has been recorded. Its canonical revisions are protected.',
}
const mark = (value, maximum) => value == null ? '—' : value + ' / ' + maximum
const utc = date => date && new Intl.DateTimeFormat('en-GB', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC',
}).format(new Date(date)) + ' UTC'

function PaperTable({ columns, rows }) {
  return <table className="at-table ap-table" role="table"><thead role="rowgroup"><tr role="row">
    {columns.map(label => <th scope="col" role="columnheader" key={label}>{label}</th>)}
  </tr></thead><tbody role="rowgroup">
    {rows.map(([key, ...values]) => <tr role="row" key={key}>
      {values.map((value, index) => <td key={columns[index]} role="cell" data-label={columns[index]}><div>{value}</div></td>)}
    </tr>)}
  </tbody></table>
}

export function PaperProvenance({ paper }) {
  return <dl className="ap-provenance">
    <dt>Source</dt><dd>{paper.source}</dd>
    <dt>Teacher</dt><dd>{paper.teacher}</dd>
    <dt>Paper examination</dt><dd>{utc(paper.assessment_date)}</dd>
    <dt>Import and teacher confirmation</dt><dd>{utc(paper.imported_at)}</dd>
    <dt>Publication recorded</dt><dd>{utc(paper.publication_recorded) || (paper.publication_expected ? 'Awaiting publication' : 'No numeric mark to release')}</dd>
    <dt>Question-level evidence</dt><dd>Unavailable · totals only</dd>
  </dl>
}

export default function AwardPaperMarks({ institution, offering, revision, checkpoint, title, close, updated }) {
  const dialog = useRef(null)
  const trigger = useRef(null)
  const [workspace, setWorkspace] = useState(null)
  const [contents, setContents] = useState('')
  const [preview, setPreview] = useState(null)
  const [confirming, setConfirming] = useState(false)
  const [recipient, setRecipient] = useState(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [reload, setReload] = useState(0)
  const root = '/institutions/' + institution + '/offerings/' + offering + '/award-paper/' + revision + '/'
  const config = { params: { checkpoint } }

  useEffect(() => {
    const element = dialog.current
    if (visualFreeze) trigger.current = document.activeElement
    element.showModal()
    return () => element.close()
  }, [])

  function dismiss() {
    if (visualFreeze) {
      dialog.current.close()
      trigger.current?.focus({ preventScroll: true })
    }
    close()
  }
  useEffect(() => {
    const controller = new AbortController()
    api.get(root, { params: { checkpoint }, signal: controller.signal }).then(({ data }) => setWorkspace(data))
      .catch(failure => { if (!controller.signal.aborted) setError(errorMessage(failure)) })
    return () => controller.abort()
  }, [root, checkpoint, reload])

  async function run(action) {
    if (busy) return
    setError('')
    setBusy(true)
    try { await action() } catch (failure) { setError(errorMessage(failure)) } finally { setBusy(false) }
  }

  function download() {
    return run(async () => {
      const { data } = await api.get(root + 'template/', { ...config, responseType: 'blob' })
      const url = URL.createObjectURL(data)
      const link = document.createElement('a')
      link.href = url
      link.download = 'edupulse-paper-marks.csv'
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      setNotice('Roster-prefilled CSV template downloaded.')
    })
  }

  function choose(event) {
    const file = event.currentTarget.files[0]
    setPreview(null)
    setContents('')
    setConfirming(false)
    setNotice('')
    if (!file) return
    return run(async () => {
      if (file.size > 131072) { setError('Choose a CSV no larger than 128 KiB.'); return }
      try { setContents(new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())) }
      catch { setError('Choose a readable CSV saved as UTF-8.') }
    })
  }

  function validate() {
    return run(async () => {
      const { data } = await api.post(root + 'preview/', { csv: contents }, config)
      setPreview(data)
      setConfirming(false)
      setNotice('')
    })
  }

  function confirm() {
    return run(async () => {
      const { data } = await api.post(root + 'confirm/', { csv: contents, confirmation: preview.confirmation }, config)
      setWorkspace(data)
      setPreview(null)
      setContents('')
      setConfirming(false)
      setNotice('Import recorded. Numeric marks await separate publication.')
      updated()
    })
  }

  function release() {
    return run(async () => {
      const { data } = await api.post(root + 'release/', { revision: recipient.revision }, config)
      setWorkspace(data.workspace)
      setNotice('Released to ' + recipient.name + '.')
      setRecipient(null)
      updated()
    })
  }

  return <dialog ref={dialog} className="ap-dialog" aria-labelledby="ap-title" onCancel={event => { event.preventDefault(); if (!busy) dismiss() }}>
    <header className="ap-heading"><div><p>Fictional paper-based assessment</p><h2 id="ap-title">{title}</h2></div>
      <button type="button" className="ed-button" disabled={busy} onClick={dismiss}>Close</button></header>
    {error && <p className="ap-error" role="alert">{error}</p>}
    {notice && <p className="ap-notice" role="status">{notice}</p>}
    {!workspace ? error ? <button className="ed-button" onClick={() => { setError(''); setReload(n => n + 1) }}>Retry</button>
      : <p role="status">Verifying paper assessment access…</p> : <>
      <dl className="ap-facts">
        <div><dt>Course</dt><dd>{workspace.course}</dd></div>
        <div><dt>Maximum</dt><dd>{workspace.maximum}</dd></div>
        <div><dt>Eligible learners</dt><dd>{workspace.eligible}</dd></div>
        <div><dt>Assessment date</dt><dd>{utc(workspace.assessment_date)}</dd></div>
      </dl>
      <p>Totals only. Question-level evidence is unavailable for this import.</p>
      {availability[workspace.import_status] && <p className="ap-notice">{availability[workspace.import_status]}</p>}
      {workspace.can_import && <section aria-label="Prepare paper marks" className="ap-prepare">
        <button type="button" className="ed-button" disabled={busy} onClick={download}>Download roster CSV</button>
        <label>Upload marks CSV<input type="file" accept=".csv,text/csv" disabled={busy} onChange={choose} /></label>
        <button type="button" className="ed-button ap-primary" disabled={!contents || busy} onClick={validate}>Validate marks</button>
        <p>Keep the metadata and every learner row. Use <strong>marked</strong> with a total, or <strong>excused</strong> or <strong>not_submitted</strong> with no mark.
          {workspace.mark_step && ' Mark increment ' + workspace.mark_step + '.'}</p>
      </section>}
      {preview && <section className="ap-preview" aria-label="Validation preview">
        <h3>Validation preview</h3>
        <p role="status">{preview.expected} expected · {preview.valid} valid · {preview.invalid} invalid · {preview.missing} missing</p>
        <PaperTable columns={['Student ID', 'Mark', 'Validation']}
          rows={preview.rows.map((row, index) => [index, <>{row.identifier || 'Unresolved'}{row.name && <small>{row.name}</small>}</>,
            mark(row.score, preview.maximum), row.errors.length ? <ul>{row.errors.map(message => <li key={message}>{message}</li>)}</ul> : row.status.replaceAll('_', ' ')])} />
        {preview.confirmation && !confirming && <button type="button" className="ed-button ap-primary" onClick={() => setConfirming(true)}>Review confirmation</button>}
        {confirming && <div className="ap-confirm"><p>Confirm these are the already-marked paper results for {workspace.title}. This records canonical evidence for {preview.valid} learners. Numeric marks remain private until released.</p>
          <button type="button" className="ed-button ap-primary" disabled={busy} onClick={confirm}>Confirm import</button>
          <button type="button" className="ed-button" disabled={busy} onClick={() => setConfirming(false)}>Back to preview</button></div>}
      </section>}
      {!workspace.batch && import.meta.env.VITE_EDUPULSE_AWARD_LOCAL_PAPER === '1' &&
        workspace.publication_authority !== 'current' &&
        <p className="ap-notice">Publication blocked. A current offering grant is required.</p>}
      {workspace.batch && <section aria-label="Publication">
        <h3>Publication</h3>
        <p>{workspace.publication_authority === 'expired' ? 'Publication blocked. The offering grant has expired.'
          : workspace.publication_authority === 'current' ? 'Current offering publication grant. Release each exact mark separately.' : 'Publication blocked. A current offering grant is required.'}</p>
        {recipient && <div className="ap-confirm" role="group" aria-label="Confirm release">
          <p>Release {mark(recipient.score, workspace.maximum)} for {recipient.name} ({recipient.identifier}) · {workspace.title}?</p>
          <button type="button" className="ed-button ap-primary" disabled={busy} onClick={release}>Confirm release</button>
          <button type="button" className="ed-button" disabled={busy} onClick={() => setRecipient(null)}>Cancel</button></div>}
      </section>}
      <section aria-label="Current assessment roster"><h3>Assessment roster</h3>
        <PaperTable columns={['Learner', 'Mark', 'State', 'Action']} rows={workspace.roster.map(row => [row.identifier,
          <>{row.name}<small>{row.identifier}</small></>, mark(row.score, workspace.maximum), states[row.state],
          row.state === 'awaiting_publication' && workspace.publication_authority === 'current'
            ? <button type="button" className="ed-button" disabled={busy || Boolean(recipient)} onClick={() => setRecipient(row)}>Release mark for {row.identifier}</button> : '—',
        ])} /></section>
    </>}
  </dialog>
}
