import { useEffect, useState } from 'react'
import api from '../../services/api'
import { auditTime, errorMessage, moodleStatus } from './awardAdmin.mjs'
import ManagedMoodleAcademic from './ManagedMoodleAcademic'
import { MoodleSyncHistory } from './ManagedMoodleSync'

export default function ManagedMoodle({ institution, onboarding = false }) {
  const path = '/institutions/' + institution + '/integrations/moodle/connection/'
  const [connection, setConnection] = useState(null)
  const [courses, setCourses] = useState(null)
  const [selection, setSelection] = useState(null)
  const [historyRevision, setHistoryRevision] = useState(0)
  const importEnabled = import.meta.env.VITE_EDUPULSE_MANAGED_MOODLE_IMPORT === '1'
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [reload, setReload] = useState(0)
  const [confirm, setConfirm] = useState(false)
  const [history, setHistory] = useState(null)
  const [historyError, setHistoryError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    api.get(path, { signal: controller.signal }).then(({ data }) => setConnection(data)).catch(failure => {
      if (!controller.signal.aborted) setError(errorMessage(failure))
    })
    return () => controller.abort()
  }, [path, reload])
  useEffect(() => {
    if (!importEnabled) return
    const controller = new AbortController()
    api.get(path + 'sync/', { signal: controller.signal }).then(({ data }) => {
      setHistory(data)
      setHistoryError('')
    }).catch(failure => {
      if (!controller.signal.aborted) setHistoryError(errorMessage(failure))
    })
    return () => controller.abort()
  }, [path, historyRevision, importEnabled])
  async function run(action, payload) {
    setBusy(true)
    setError('')
    setNotice('')
    setCourses(null)
    setSelection(null)
    try {
      if (action === 'courses') {
        setCourses((await api.get(path + 'courses/')).data.courses)
      } else {
        const request = action === 'save' ? api.put(path, payload)
          : api.post(path + action + '/', { version: connection.version })
        setConnection((await request).data)
        setNotice({ save: 'Connection settings saved.', test: 'Connection test finished.', disconnect: 'Moodle disconnected.' }[action])
        setConfirm(false)
      }
    } catch (failure) {
      if (failure.response?.data?.connection) setConnection(failure.response.data.connection)
      setError(errorMessage(failure))
      if (failure.response?.status === 409) setReload(n => n + 1)
    } finally { setBusy(false) }
  }
  function save(event) {
    event.preventDefault()
    const form = event.currentTarget
    const fields = new FormData(form)
    form.elements.namedItem('moodle-token').value = ''
    const installationId = fields.get('moodle-installation')?.trim()
    run('save', { url: fields.get('moodle-url'), token: fields.get('moodle-token'), version: connection.version,
      ...(installationId ? { installation_id: installationId } : {}) })
  }
  const connected = connection && !['unconfigured', 'disconnected'].includes(connection.status)
  return <section className="aa-panel aa-stack" aria-busy={busy} aria-labelledby="managed-moodle-title">
    <div className="aa-panel-head"><div><h2 id="managed-moodle-title">Managed Moodle connection</h2>
      <p>Discover courses, review academic evidence and confirm eligible imports.</p></div>
      {connection?.status && <span className={'aa-badge' + (connection.status === 'test_failed' ? ' aa-source-alert' : '')}>{moodleStatus[connection.status]}</span>}
    </div>
    {error && <p className="aa-error" role="alert">{error}</p>}
    {notice && <p className="aa-notice" role="status">{notice}</p>}
    {busy && <p role="status">Working with Moodle…</p>}
    {!connection && (error
      ? <button className="ed-button" onClick={() => { setError(''); setReload(n => n + 1) }}>Retry connection status</button>
      : <p role="status">Loading connection settings…</p>)}
    {connection && <>
      <dl className="aa-source-facts">
        <div><dt>Last successful connection test</dt><dd>{auditTime(connection.last_successful_test)}</dd></div>
        <div><dt>Evidence profile</dt><dd>{connection.evidence_profile === 'metadata_v2'
          ? 'Scoped academic metadata' : 'Bounded gradebook evidence'}</dd></div>
        <div><dt>Last completed synchronization</dt><dd>{!importEnabled ? 'Disabled in this environment' :
          historyError ? 'History unavailable' : !history ? 'Loading…' : auditTime(history.last_completed_at)}</dd></div>
      </dl>
      {courses?.length > 0 && <p className="aa-source-capabilities"><strong>Discovered evidence</strong> {Array.from(new Set(courses.flatMap(course => course.categories))).join(' · ')}</p>}
      {connection.status === 'authorized' && <button className="ed-button ed-primary aa-source-action" disabled={busy}
        onClick={() => run('courses')}>Discover courses</button>}
      {connection.status === 'authenticated' && <p>Verify the Moodle service function allowlist and course scope, then test again.</p>}
      <details className="aa-source-disclosure" onToggle={event => {
        if (!event.currentTarget.open) {
          event.currentTarget.querySelector('input[name="moodle-token"]').value = ''
          setConfirm(false)
        }
      }}>
      <summary>Manage connection</summary>
      <p>Use an approved Moodle address and a dedicated read-only service token.</p>
      <form className="aa-form" onSubmit={save} key={connection.version} autoComplete="off">
        <label>Moodle instance URL<input name="moodle-url" type="url" required maxLength={400} defaultValue={connection.url} readOnly={Boolean(connected || connection.source_id)} /></label>
        {connection.rich_evidence_available && <label>Verified installation ID
          <input name="moodle-installation" maxLength={36} defaultValue={connection.installation_id ?? ''}
            readOnly={Boolean(connection.installation_id || connection.source_id)} spellCheck={false} />
          <small>Enter the installation ID verified by Moodle ICT when configuring the scoped metadata service.</small>
        </label>}
        <label>{connected ? 'Replacement web service token' : 'Web service token'}
          <input name="moodle-token" type="password" autoComplete="new-password" required minLength={32} maxLength={32} spellCheck={false} />
        </label>
        <button className="ed-button ed-primary" disabled={busy}>{connected ? 'Rotate token' : 'Save connection'}</button>
      </form>
      {connected && <div className="aa-actions">
        <button className="ed-button" disabled={busy} onClick={() => run('test')}>Test connection</button>
        <button className="ed-button" disabled={busy} onClick={() => setConfirm(true)}>Disconnect</button>
      </div>}
      {confirm && <div className="aa-notice">
        <p>Disconnecting removes the token from EduPulse. Revoke the token in Moodle to disable it there.</p>
        <button className="ed-button" disabled={busy} onClick={() => run('disconnect')}>Confirm disconnection</button>{' '}
        <button className="ed-button" disabled={busy} onClick={() => setConfirm(false)}>Cancel</button>
      </div>}
      </details>
    </>}
    {importEnabled && <details className="aa-source-disclosure">
      <summary>Synchronization history</summary>
      <MoodleSyncHistory data={history?.runs} error={historyError} retry={() => setHistoryRevision(value => value + 1)} />
    </details>}
    {courses && <section aria-label="Discovered courses">
      <h3>Accessible courses</h3>
      {!courses.length ? <p className="aa-empty">The service account has no accessible courses.</p>
        : <ul className="aa-managed-courses">{courses.map(course => <li key={course.source_id}>
          <strong>{course.title}</strong><span>Moodle ID {course.source_id} · {course.categories.join(', ')}</span>
          {course.academic_preview && <button className="ed-button" aria-pressed={selection?.source_id === course.source_id}
            onClick={() => setSelection(course)}>Preview {course.title}</button>}
        </li>)}</ul>}
    </section>}
    {selection && <ManagedMoodleAcademic key={selection.source_id} path={path} course={selection} institution={institution} onboarding={onboarding}
      onSyncActivity={importEnabled ? () => setHistoryRevision(version => version + 1) : null} />}
  </section>
}
